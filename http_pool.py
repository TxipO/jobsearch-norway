"""requests.get() that reuses open connections.

A bare requests.get() opens a new TLS connection and reloads the CA bundle on
every call: ~0.5 s of CPU each on this machine, which made up most of an
11-minute NAV catch-up of ~5 500 ads (2026-12-28).
"""

import requests
from requests.adapters import HTTPAdapter

# Only the adapter is shared: its urllib3 pool is thread-safe and holds 10
# connections per host, enough for the clients' 8 workers. Each call gets its
# own Session, so cookies never leak between requests, same as requests.get().
_adapter = HTTPAdapter()


def get(url: str, **kwargs) -> requests.Response:
    session = requests.Session()
    session.mount("https://", _adapter)
    try:
        return session.get(url, **kwargs)
    except requests.ConnectTimeout:
        raise
    except requests.ConnectionError:
        # The server may close a kept-alive connection just as we reuse it.
        # GETs are idempotent, so ask once more on a brand-new connection.
        return requests.get(url, **kwargs)


def close_idle() -> None:
    """Drop connections left from an earlier sync: after hours idle (or a
    laptop sleep) one can be dead without the OS knowing, and reusing it would
    hang until the read timeout."""
    _adapter.close()
