"""
One-time Strava OAuth flow. Manual: we print an authorization URL, you
paste back the `code` query param from the redirect, we exchange it for
a refresh token.

Usage:
    STRAVA_CLIENT_ID=... STRAVA_CLIENT_SECRET=... python scripts/oauth_strava.py
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlencode

import httpx


def main() -> int:
    client_id = os.environ.get("STRAVA_CLIENT_ID")
    client_secret = os.environ.get("STRAVA_CLIENT_SECRET")
    if not client_id or not client_secret:
        print(
            "Set STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET in env first.",
            file=sys.stderr,
        )
        return 1

    params = {
        "client_id": client_id,
        "redirect_uri": "http://localhost",
        "response_type": "code",
        "scope": "activity:read,activity:read_all",
        "approval_prompt": "force",
    }
    url = "https://www.strava.com/oauth/authorize?" + urlencode(params)
    print("1) Open this URL in a browser and authorize:")
    print()
    print(url)
    print()
    print("2) Browser will redirect to http://localhost/?code=XXX&... — the")
    print("   page won't load (that's fine), just copy the `code` query param.")
    print()
    code = input("Paste code: ").strip()

    r = httpx.post(
        "https://www.strava.com/api/v3/oauth/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
        },
        timeout=15.0,
    )
    if r.status_code != 200:
        print(f"Token exchange failed: {r.status_code} {r.text}", file=sys.stderr)
        return 2
    data = r.json()
    print()
    print("=" * 60)
    print("Refresh token (paste into .env as STRAVA_REFRESH_TOKEN):")
    print()
    print(data["refresh_token"])
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
