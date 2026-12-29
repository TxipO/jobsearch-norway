"""Gmail access via IMAP + an app password — not OAuth.

Google forces an OAuth refresh token to expire every 7 days for an
unverified app ("Testing" publishing status) requesting a restricted scope
like gmail.readonly, and full verification requires a paid third-party
security audit — not viable for a personal project. Confirmed live
2026-08-26: the token expired exactly 7 days after being reissued, for the
third time. An app password (myaccount.google.com/apppasswords, requires
2-Step Verification) doesn't expire on its own — only on password change or
manual revocation — and Gmail's IMAP server accepts the same search syntax
as the Gmail search box via the X-GM-RAW extension, so every existing
"from:X" query keeps working unchanged. See jobsearch-norway-sources
memory for the full OAuth-vs-IMAP investigation.
"""

import email
import imaplib
import json
import logging
import re
from datetime import datetime, timezone
from email.policy import default as email_policy
from pathlib import Path

CREDENTIALS_PATH = Path(__file__).parent / "credentials" / "gmail_app_password.json"
IMAP_HOST = "imap.gmail.com"
# Socket timeout (seconds) for the IMAP connection. imaplib's default is no
# timeout at all, so a stalled connection hung the whole sync (and with it the
# web /sync request) forever — 2026-10-05 audit.
IMAP_TIMEOUT = 60

# How far back digest queries look (finn/LinkedIn pass it via digest_query).
# fetch_plain_texts used to re-download every matching message in All Mail on
# every sync — unbounded growth, and the whole history was re-parsed each time
# (2026-10-05). Invariant, enforced by tests/test_digest_retirement.py: this
# must be <= db.DIGEST_ROW_MAX_AGE_DAYS. A row's first_seen_at is never
# earlier than its mail's date, so by the time retire_stale_digest_rows() can
# retire it its mail is already outside this window and is not re-read — the
# retired row cannot be re-created even without its tombstone (the tombstone
# covers the day-boundary slop between Gmail's newer_than and SQLite's clock).
# The opposite direction (lookback > max age) would make resurrection depend
# on the tombstone alone. Tune both together; keep this the smaller one.
GMAIL_LOOKBACK_DAYS = 60

logger = logging.getLogger(__name__)


def digest_query(base: str, days: int = GMAIL_LOOKBACK_DAYS) -> str:
    """`base` ("from:finn.no") limited to the last `days` days (default
    GMAIL_LOOKBACK_DAYS; a source may pass a shorter window, never a longer
    one). fetch_plain_texts wraps the whole string in double quotes for
    X-GM-RAW, so the operators just go space-separated inside — no extra
    quoting."""
    return f"{base} newer_than:{days}d"


class GmailMailboxError(Exception):
    """Raised when "[Gmail]/All Mail" can't be selected — most often because
    the account's Gmail UI language renames the folder (e.g. "[Gmail]/All
    Mail" is localized on some accounts) or IMAP access for it is hidden in
    Gmail settings (Labels -> "Show in IMAP")."""


class GmailAuthError(Exception):
    """Raised when credentials/gmail_app_password.json is missing, or the
    IMAP login itself fails (wrong password, 2-Step Verification not
    enabled, app password revoked). Fix: generate a fresh app password at
    myaccount.google.com/apppasswords and write it to that file (see
    _load_credentials()'s error message for the exact JSON shape) —
    credentials/ is entirely gitignored, same as the old client_secret.json,
    so there's no tracked .example to copy from."""


def _load_credentials() -> tuple[str, str]:
    if not CREDENTIALS_PATH.exists():
        raise GmailAuthError(
            f'No Gmail app-password file at credentials/{CREDENTIALS_PATH.name}. Create it with:\n'
            f'{{"email": "you@gmail.com", "app_password": "xxxx xxxx xxxx xxxx"}}\n'
            f"(app_password from myaccount.google.com/apppasswords, requires "
            f"2-Step Verification enabled on that account)."
        )
    data = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))
    return data["email"], data["app_password"]


# UIDs per FETCH round trip. One request per message cost ~0.4 s each (finn: 60
# messages = 24.6 s, LinkedIn: 75 = ~30 s of a 185 s sync, 2026-10-20) - nearly
# all of it latency, not bytes.
FETCH_BATCH_SIZE = 50
_UID_IN_FETCH_RE = re.compile(rb"\bUID (\d+)")


def _fetch_raw_bodies(imap, uids: list[bytes]) -> list[tuple[bytes, bytes]]:
    """[(uid, raw RFC822 bytes)] for `uids`, in the order given; a UID the
    server returned nothing for is simply absent (same as the old per-message
    `continue`). BODY.PEEK[] keeps the fetch read-only. A multi-message FETCH
    answers with a flat list mixing (header, literal) tuples and bare b")"
    (or b" UID 123)") entries, so each literal is matched back to its message
    by the UID in its header - or in the bytes right after it, where a server
    may put it - never by position. If the batch request itself fails, fall
    back to one request per UID so a single bad message can't cost the rest."""
    status, resp = imap.uid("fetch", b",".join(uids), "(UID BODY.PEEK[])")
    raw_by_uid: dict[bytes, bytes] = {}
    if status == "OK" and resp:
        for i, item in enumerate(resp):
            if not isinstance(item, tuple) or len(item) < 2 or not isinstance(item[1], bytes):
                continue
            tail = resp[i + 1] if i + 1 < len(resp) and isinstance(resp[i + 1], bytes) else b""
            m = _UID_IN_FETCH_RE.search(item[0]) or _UID_IN_FETCH_RE.search(tail)
            if m:
                raw_by_uid[m.group(1)] = item[1]
    elif len(uids) > 1:
        logger.warning(f"Batch FETCH of {len(uids)} messages failed ({status}); retrying one by one")
        return [pair for uid in uids for pair in _fetch_raw_bodies(imap, [uid])]
    return [(uid, raw_by_uid[uid]) for uid in uids if uid in raw_by_uid]


class DigestTexts(list):
    """list[str] of message bodies plus how many messages the search matched.
    `complete` is False when any message was dropped (no body in the FETCH
    reply, unparseable, no plain part) — callers that infer "closed" from
    absence (linkedin retirement) must not trust such a read. `dates` is
    parallel to the bodies: each message's Date header in UTC, or None."""

    expected: int = 0

    def __init__(self, texts=()):
        super().__init__(texts)
        self.dates: list[datetime | None] = [None] * len(self)

    @property
    def complete(self) -> bool:
        return len(self) == self.expected


def _message_date(msg) -> datetime | None:
    """The Date header as an aware UTC datetime; None when it is missing or
    unparseable. Never raises: a bad date must not cost us the message."""
    try:
        date = msg["Date"].datetime
        if date.tzinfo is None:  # "-0000": UTC with unknown local zone
            date = date.replace(tzinfo=timezone.utc)
        return date.astimezone(timezone.utc)
    except Exception:
        return None


def fetch_plain_texts(query: str) -> DigestTexts:
    """Runs a Gmail-syntax search (the IMAP X-GM-RAW extension — accepts the
    exact same query language as the Gmail search box, e.g. "from:finn.no")
    against the whole mailbox and returns the plain-text body of every
    match, most recent last. Selects "[Gmail]/All Mail", not INBOX: a
    message that's been archived or moved under a label (e.g. the user's
    own "WorkSpam" label on finn.no/LinkedIn digests) leaves INBOX entirely
    — IMAP SEARCH only searches within the currently selected mailbox, so
    selecting INBOX silently missed every archived digest even though the
    equivalent OAuth-based Gmail API search (which searches all mail by
    default) found them (live bug, 2026-08-26: 0 results from a mailbox
    that actually had 13/49 matching messages). Read-only: the mailbox's
    own read/unread state is never touched (Gmail's IMAP server marks
    messages read on FETCH by default; fetching BODY.PEEK[] instead of
    RFC822 avoids that side effect)."""
    address, password = _load_credentials()
    texts = DigestTexts()
    with imaplib.IMAP4_SSL(IMAP_HOST, timeout=IMAP_TIMEOUT) as imap:
        try:
            imap.login(address, password)
        except imaplib.IMAP4.error as e:
            raise GmailAuthError(f"IMAP login failed: {e}") from e
        status, data = imap.select('"[Gmail]/All Mail"', readonly=True)
        if status != "OK":
            # Without this check a failed select fell through to SEARCH in the
            # wrong state and surfaced as an unrelated imaplib error (or a
            # silent empty result) — 2026-10-05 audit.
            raise GmailMailboxError(
                f'Could not select "[Gmail]/All Mail" (status {status}: {data}). '
                f"Check the folder name / IMAP visibility in Gmail settings."
            )
        status, data = imap.uid("search", "X-GM-RAW", f'"{query}"')
        if status != "OK" or not data or not data[0]:
            return texts
        uids = data[0].split()
        texts.expected = len(uids)
        for start in range(0, len(uids), FETCH_BATCH_SIZE):
            for uid, raw in _fetch_raw_bodies(imap, uids[start:start + FETCH_BATCH_SIZE]):
                # One malformed message (bogus charset -> LookupError from
                # get_content, bad MIME structure, ...) used to abort the whole
                # batch and lose every other digest with it - skip just that
                # message (2026-10-05 audit).
                try:
                    msg = email.message_from_bytes(raw, policy=email_policy)
                    body = msg.get_body(preferencelist=("plain",))
                    if body is not None:
                        texts.append(body.get_content())
                        texts.dates.append(_message_date(msg))
                except (LookupError, ValueError, UnicodeError, IndexError, TypeError) as e:
                    logger.warning(f"Skipping unparseable message UID {uid!r}: {e!r}")
                    continue
    return texts
