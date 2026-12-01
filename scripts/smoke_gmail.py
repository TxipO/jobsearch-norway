"""Live smoke script (NOT a pytest test): fetches finn.no mail over IMAP.

    python scripts/smoke_gmail.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gmail_client import fetch_plain_texts

if __name__ == "__main__":
    texts = fetch_plain_texts("from:finn.no")
    print(f"Found {len(texts)} messages from finn.no")
