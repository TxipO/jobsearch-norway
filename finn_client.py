"""Parses finn.no "saved search" digest emails via Gmail — the only legal
path to finn.no data (see jobsearch-norway-sources memory: finn.no's
robots.txt explicitly forbids crawling; this never touches finn.no's own
servers, only the user's own mailbox).

Real digest structure (verified 2026-07-17, first live email): the
plain-text MIME part lists entries separated by a line of 20+ dashes. Each
entry's last two non-empty lines before "Flere detaljer: {url}" are
employer+location and title, in that order. No full description is
available in the digest — only title/employer/location/link, same shape as
a bare NAV feed entry before its detail fetch. There's no finn.no detail
endpoint we're allowed to hit (unlike Jobbnorge's undocumented-but-permitted
one — finn.no's robots.txt draws a hard line), so description stays empty
and scoring runs on title alone for this source.

County resolution reuses jobbnorge_client's municipality→county map (found
2026-07-18: this file hardcoded county=None instead, so scoring.py's
Vestland fylke bonus (+7) never applied here even when the location clearly
was in Vestland — 50 of 51 active finn.no rows had no county at all). The
map itself is general-purpose (place name -> fylke), not Jobbnorge-specific,
so building it twice per sync (once here, once there) is the only real cost
— cheap, a handful of small HTTP calls, not worth threading through sync.py
just to share one dict across two independent source syncs.
"""

import re
import sqlite3
from datetime import datetime, timedelta, timezone

from db import upsert_vacancy_row
from gmail_client import digest_query, fetch_plain_texts
from jobbnorge_client import _build_municipality_county_map

DASH_SPLIT_RE = re.compile(r"-{20,}")
URL_RE = re.compile(r"(https://www\.finn\.no/\d+)")
# "Du har 12 192 nye treff i søket ..." - what finn says matched; a digest lists
# at most ~30 of them (60 days: 12192 reported vs 1533 cards, 2026-12-01).
REPORTED_RE = re.compile(r"Du har\s+(\d[\d  .]*?)\s+ny(?:e|tt)\s+treff(?:[ \t]+i[ \t]+søket)?([^\r\n]*)", re.I)
# The truncation warning only looks at digests this recent: after a saved search
# is split into narrower ones, the old search's mails stay in the Gmail lookback
# for weeks and would keep the warning up. Import still reads all of them.
TRUNCATION_WINDOW_DAYS = 3


def fetch_digest_texts() -> list[str]:
    """One text body per finn.no digest email currently in the mailbox."""
    return fetch_plain_texts(digest_query("from:finn.no"))


def parse_digest(text: str) -> list[dict]:
    """Splits on the dashed divider between entries; within each block, the
    two non-empty lines immediately before the "Flere detaljer:" line are
    (title, employer_location) — everything before that in the block is
    greeting/preamble or the stray "," left over from the previous divider,
    and is ignored."""
    entries = []
    for block in DASH_SPLIT_RE.split(text):
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        url_idx = next((i for i, l in enumerate(lines) if l.startswith("Flere detaljer:")), None)
        if url_idx is None or url_idx < 2:
            continue
        url_match = URL_RE.search(lines[url_idx])
        if not url_match:
            continue

        employer_loc = lines[url_idx - 1]
        title = lines[url_idx - 2]
        if title == ",":  # leftover separator from the previous entry's divider
            if url_idx < 3:
                continue
            title = lines[url_idx - 3]
        title = title.lstrip(",").strip()

        # No comma -> the line is the employer only. rpartition() puts the
        # whole string in the LAST slot, which made the employer name the
        # location ("Kiwi" -> municipal "Kiwi") — 2026-10-05 audit.
        if "," in employer_loc:
            employer, _, location = employer_loc.rpartition(",")
        else:
            employer, location = employer_loc, ""
        entries.append({
            "title": title,
            "employer": employer.strip() or employer_loc.strip(),
            "location": location.strip() or None,
            "url": url_match.group(1),
        })
    return entries


def to_vacancy_row(entry: dict, municipality_county: dict[str, str]) -> dict:
    job_id = entry["url"].rsplit("/", 1)[-1]
    county = municipality_county.get((entry["location"] or "").strip().upper())
    return {
        "uuid": f"finn-{job_id}",
        "status": "ACTIVE",
        "title": entry["title"],
        "business_name": entry["employer"],
        "employer_name": entry["employer"],
        "municipal": entry["location"],
        "county": county,
        "description": None,
        "application_url": entry["url"],
        "application_due": None,
        "link": entry["url"],
        "engagement_type": None,
        "extent": None,
        "sector": None,
    }


def sync(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    entries = []
    texts = fetch_digest_texts()
    for text in texts:
        entries.extend(parse_digest(text))

    municipality_county = _build_municipality_county_map()

    seen = set()
    upserted = 0
    for entry in entries:
        row = to_vacancy_row(entry, municipality_county)
        if row["uuid"] in seen:
            continue
        seen.add(row["uuid"])
        # upsert_vacancy_row returns False for a tombstoned (trashed +
        # deleted) uuid — nothing written, so it must not count (review
        # 2026-10-05).
        if upsert_vacancy_row(conn, row, source="finn"):
            upserted += 1

    # Cards are counted straight from the "Flere detaljer:" lines, independent
    # of the parser, so a card it cannot read is a visible gap and not just a
    # smaller "parsed" number. Digest drift used to be silent (fullreview Stage
    # 2 item 12, 2026-10-05) and "0 entries parsed" alone missed a PARTIAL drift:
    # LinkedIn's parser lost 78% of its mails for weeks (2026-10-08) because a few
    # old-format mails kept the total above 0. finn is 1456/1456 today.
    cards = sum(len(re.findall(r"^\s*Flere detaljer:", t, re.M)) for t in texts)
    stats = {"messages": len(texts), "cards": cards, "parsed": len(entries), "upserted": upserted}
    # Per saved search (name from the header line): the user has several narrow
    # searches, and a global sum can't say which one finn is truncating.
    per_search: dict[str, list[int]] = {}
    reported = 0
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=TRUNCATION_WINDOW_DAYS)
    dates = getattr(texts, "dates", [None] * len(texts))  # no date = treated as recent
    for t, date in zip(texts, dates):
        for num, name in REPORTED_RE.findall(t):
            hits = int(re.sub(r"\D", "", num))
            reported += hits
            if date is not None and date < cutoff:
                continue
            acc = per_search.setdefault(name.strip(" :\"'«»") or "?", [0, 0])
            acc[0] += hits
            acc[1] += len(re.findall(r"^\s*Flere detaljer:", t, re.M))
    if reported:
        stats["reported"] = reported
        # Set even when empty: health.py reads a missing key as an old summary.
        stats["truncated"] = [{"search": n, "cards": c, "reported": r} for n, (r, c) in per_search.items() if r > c]
    if texts and not cards:
        stats["warning"] = (
            f"{len(texts)} finn.no digest message(s) fetched but no job cards found in them — "
            f"the digest format may have changed; check parse_digest()."
        )
    elif len(entries) < cards:
        stats["warning"] = (
            f"{cards - len(entries)} of {cards} finn.no job card(s) could not be parsed — "
            f"the digest format may have changed; check parse_digest()."
        )
    return stats
