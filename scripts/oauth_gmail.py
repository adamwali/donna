"""
One-time Gmail OAuth flow. Run this LOCALLY (not on Fly) — it needs to
open a browser. Prints the refresh token; paste it into .env as
GMAIL_REFRESH_TOKEN.

Usage:
    GMAIL_CLIENT_ID=... GMAIL_CLIENT_SECRET=... python scripts/oauth_gmail.py
"""

from __future__ import annotations

import os
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def main() -> int:
    client_id = os.environ.get("GMAIL_CLIENT_ID")
    client_secret = os.environ.get("GMAIL_CLIENT_SECRET")
    if not client_id or not client_secret:
        print("Set GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET in env first.", file=sys.stderr)
        return 1

    config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    flow = InstalledAppFlow.from_client_config(config, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

    if not creds.refresh_token:
        print(
            "No refresh_token returned. Revoke the app at "
            "https://myaccount.google.com/permissions and retry.",
            file=sys.stderr,
        )
        return 2

    print()
    print("=" * 60)
    print("Refresh token (paste into .env as GMAIL_REFRESH_TOKEN):")
    print()
    print(creds.refresh_token)
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
