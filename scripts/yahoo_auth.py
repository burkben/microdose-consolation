#!/usr/bin/env python3
"""Get a Yahoo refresh token for local runs and save it to .env in this repo.

  python3 scripts/yahoo_auth.py

You need a Yahoo app first (developer.yahoo.com/apps/create, Fantasy Sports: Read).
It asks for the app's Client ID and Client Secret, opens Yahoo's approval page,
and you paste back the code Yahoo shows you. Nothing secret is printed.

Then, in each new terminal:
  set -a; source .env; set +a

.env is git-ignored. Standard library only.
"""

from __future__ import annotations

import base64
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
AUTH_URL = "https://api.login.yahoo.com/oauth2/request_auth"
TOKEN_URL = "https://api.login.yahoo.com/oauth2/get_token"


def ask(name: str, secret: bool = False, default: str = "") -> str:
    current = (os.environ.get(name) or "").strip()
    if current:
        return current
    prompt = f"{name}{f' [{default}]' if default else ''}: "
    value = (getpass.getpass(prompt) if secret else input(prompt)).strip()
    return value or default


def main() -> int:
    client_id = ask("YAHOO_CLIENT_ID")
    client_secret = ask("YAHOO_CLIENT_SECRET", secret=True)
    redirect = ask("YAHOO_REDIRECT_URI", default="oob")
    if not client_id or not client_secret:
        print("Client ID and secret are both needed.", file=sys.stderr)
        return 1

    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect,
        "response_type": "code", "language": "en-us",
    })
    print("\nOpening Yahoo to approve access. If it doesn't open, paste this into your browser:\n")
    print(url + "\n")
    webbrowser.open(url)
    if redirect == "oob":
        print("After you click Agree, Yahoo shows a code.")
    else:
        print("After you click Agree, the browser goes to your redirect URL (it may fail to load).")
        print("Copy the value after code= in the address bar.")
    code = input("Code: ").strip()
    if "code=" in code:  # they pasted the whole URL
        code = urllib.parse.parse_qs(urllib.parse.urlparse(code).query).get("code", [""])[0]
    if not code:
        print("No code entered.", file=sys.stderr)
        return 1

    body = urllib.parse.urlencode({
        "grant_type": "authorization_code", "redirect_uri": redirect, "code": code,
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, method="POST", headers={
        "Authorization": "Basic " + base64.b64encode(f"{client_id}:{client_secret}".encode()).decode(),
        "Content-Type": "application/x-www-form-urlencoded",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            refresh = json.load(resp).get("refresh_token")
    except urllib.error.HTTPError as err:
        print(f"Yahoo refused the code ({err.code}): {err.read().decode(errors='replace')[:300]}", file=sys.stderr)
        print("Codes expire within minutes and work once. Run this again for a new one.", file=sys.stderr)
        return 1
    if not refresh:
        print("Yahoo didn't return a refresh token.", file=sys.stderr)
        return 1

    def q(v: str) -> str:
        return "'" + v.replace("'", "'\\''") + "'"

    ENV_FILE.write_text(
        f"YAHOO_CLIENT_ID={q(client_id)}\n"
        f"YAHOO_CLIENT_SECRET={q(client_secret)}\n"
        f"YAHOO_REDIRECT_URI={q(redirect)}\n"
        f"YAHOO_REFRESH_TOKEN={q(refresh)}\n"
    )
    ENV_FILE.chmod(0o600)
    print(f"\nSaved to {ENV_FILE} (only you can read it; git ignores it).")
    print("Load it with:  set -a; source .env; set +a")
    return 0


if __name__ == "__main__":
    sys.exit(main())
