#!/usr/bin/env python3
"""Pull Yahoo scores for the seeds 8-14 bracket and write site/data.json.

Standard library only, so the GitHub Action needs no installs.

Credentials come from environment variables (GitHub Actions secrets):
  YAHOO_CLIENT_ID, YAHOO_CLIENT_SECRET, YAHOO_REFRESH_TOKEN
  YAHOO_REDIRECT_URI   optional, defaults to "oob"
  YAHOO_LEAGUE_KEY     optional, overrides bracket.json

  python3 scripts/update.py                      # live, writes site/data.json
  python3 scripts/update.py --fixtures tests/fixtures --today 2026-12-20
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bracket  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOKEN_URL = "https://api.login.yahoo.com/oauth2/get_token"
API_BASE = "https://fantasysports.yahooapis.com/fantasy/v2"
USER_AGENT = "microdose-consolation/1.0"


class YahooError(RuntimeError):
    pass


# --------------------------------------------------------------------- clients


class Yahoo:
    """Read-only Yahoo Fantasy client. Trades the refresh token for a fresh
    access token once per run; nothing is written back anywhere."""

    def __init__(self) -> None:
        env = {k: (os.environ.get(k) or "").strip() for k in
               ("YAHOO_CLIENT_ID", "YAHOO_CLIENT_SECRET", "YAHOO_REFRESH_TOKEN", "YAHOO_REDIRECT_URI")}
        missing = [k for k, v in env.items() if not v and k != "YAHOO_REDIRECT_URI"]
        if missing:
            raise YahooError(f"missing environment variables: {', '.join(missing)}")
        self._env = env
        self._access = self._refresh()

    def _refresh(self) -> str:
        env = self._env
        raw = f"{env['YAHOO_CLIENT_ID']}:{env['YAHOO_CLIENT_SECRET']}".encode()
        body = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "redirect_uri": env["YAHOO_REDIRECT_URI"] or "oob",
            "refresh_token": env["YAHOO_REFRESH_TOKEN"],
        }).encode()
        req = urllib.request.Request(TOKEN_URL, data=body, method="POST", headers={
            "Authorization": "Basic " + base64.b64encode(raw).decode(),
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": USER_AGENT,
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)["access_token"]
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:300]
            raise YahooError(
                f"token refresh failed ({err.code}): {detail}\n"
                "If this says invalid_grant, the refresh token was revoked or replaced:\n"
                "re-run `./setup.sh --secrets-only` on your Mac to upload the current one."
            ) from None

    def get(self, kind: str, path: str) -> dict[str, Any]:
        url = f"{API_BASE}/{path}?format=json"
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self._access}",
            "User-Agent": USER_AGENT,
        })
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:300]
            raise YahooError(f"{err.code} on {path}: {detail}") from None


class Fixtures:
    """Serves saved API responses from a folder, for tests and offline runs.
    File names: settings.json, teams.json, standings.json, week_15.json, ..."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def get(self, kind: str, path: str) -> dict[str, Any]:
        file = self.folder / f"{kind}.json"
        if not file.exists():
            raise YahooError(f"no fixture {file.name} for {path}")
        return json.loads(file.read_text())


# ------------------------------------------------------------ response shaping
#
# Yahoo's JSON is XML in disguise: collections arrive as {"0": {...}, "count": n},
# and a team arrives as a list of one-key dicts and nested lists. These helpers
# flatten that so the parsing below reads like the data model.


def items(node: Any) -> list[Any]:
    """{"0": a, "1": b, "count": 2} or [a, b] -> [a, b]."""
    if isinstance(node, list):
        return node
    if isinstance(node, dict):
        numbered = [(int(k), v) for k, v in node.items() if k.isdigit()]
        return [v for _, v in sorted(numbered, key=lambda kv: kv[0])]
    return []


def absorb(node: Any) -> dict[str, Any]:
    """Merge every dict found in a list-of-dicts-and-lists into one dict.
    Does not descend into dict values, so nested objects stay intact."""
    out: dict[str, Any] = {}

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            out.update(x)
        elif isinstance(x, list):
            for y in x:
                walk(y)

    walk(node)
    return out


def find(node: Any, key: str) -> Any:
    """First value stored under `key` anywhere in the tree (depth-first)."""
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for v in node.values():
            hit = find(v, key)
            if hit is not None:
                return hit
    elif isinstance(node, list):
        for v in node:
            hit = find(v, key)
            if hit is not None:
                return hit
    return None


def to_float(value: Any) -> float | None:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def parse_league(payload: dict[str, Any]) -> dict[str, Any]:
    league = items(find(payload, "league"))
    meta = absorb(league[0]) if league else {}
    settings = absorb(find(payload, "settings") or {})
    return {
        "name": meta.get("name"),
        "current_week": int(meta.get("current_week") or 0),
        "end_week": int(meta.get("end_week") or 0) or None,
        "end_date": meta.get("end_date"),
        "finished": str(meta.get("is_finished") or "0") == "1",
        "playoff_start_week": int(settings.get("playoff_start_week") or 0) or None,
    }


def parse_teams(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """team_key -> {name, manager, logo, pts, proj, rank, wins, losses, ties, points_for}"""
    teams: dict[str, dict[str, Any]] = {}
    for entry in items(find(payload, "teams")):
        team = absorb(entry.get("team") if isinstance(entry, dict) else entry)
        key = team.get("team_key")
        if not key:
            continue

        logo = None
        for logo_entry in items(team.get("team_logos")):
            url = (logo_entry or {}).get("team_logo", {}).get("url")
            if url:
                logo = url
                break

        manager = None
        for m in items(team.get("managers")):
            nickname = (m or {}).get("manager", {}).get("nickname")
            if nickname and nickname != "--hidden--":
                manager = nickname
                break

        standings = team.get("team_standings") or {}
        totals = standings.get("outcome_totals") or {}
        teams[key] = {
            "team_id": str(team.get("team_id")) if team.get("team_id") is not None else None,
            "name": team.get("name"),
            "manager": manager,
            "logo": logo,
            "pts": to_float((team.get("team_points") or {}).get("total")),
            "proj": to_float((team.get("team_projected_points") or {}).get("total")),
            "rank": int(standings["rank"]) if str(standings.get("rank", "")).isdigit() else None,
            "wins": totals.get("wins"),
            "losses": totals.get("losses"),
            "ties": totals.get("ties"),
            "points_for": to_float(standings.get("points_for")),
        }
    return teams


# ----------------------------------------------------------------------- build


def build(client: Any, config: dict[str, Any], today: str) -> dict[str, Any]:
    league_key = os.environ.get("YAHOO_LEAGUE_KEY") or config["league_key"]
    weeks = [int(w) for w in config["weeks"]]

    league = parse_league(client.get("settings", f"league/{league_key}/settings"))
    teams = parse_teams(client.get("teams", f"league/{league_key}/teams"))

    try:
        standings = parse_teams(client.get("standings", f"league/{league_key}/standings"))
    except YahooError as err:
        print(f"warning: standings unavailable, records will be blank ({err})", file=sys.stderr)
        standings = {}

    # Seeds: bracket.json is the source of truth so a stat correction can't
    # reshuffle the bracket mid-playoffs. Fall back to standings ranks 8-14.
    seeds: dict[int, str] = {}
    for row in config.get("seeds", []):
        seeds[int(row["seed"])] = f"{league_key}.t.{row['team_id']}"
    if not seeds:
        for key, info in standings.items():
            if info["rank"] and 8 <= info["rank"] <= 14:
                seeds[info["rank"]] = key

    points: dict[int, dict[str, dict[str, float | None]]] = {}
    status: dict[int, str] = {}
    for week in weeks:
        if week <= league["current_week"]:
            weekly = parse_teams(client.get(f"week_{week}", f"league/{league_key}/teams/stats;type=week;week={week}"))
            points[week] = {
                key: {"pts": weekly.get(key, {}).get("pts"), "proj": weekly.get(key, {}).get("proj")}
                for key in seeds.values()
            }
        has_points = any((p.get("pts") or 0) != 0 for p in points.get(week, {}).values())
        status[week] = bracket.week_status(
            week,
            current_week=league["current_week"],
            finished=league["finished"],
            end_week=league["end_week"],
            end_date=league["end_date"],
            today=today,
            has_points=has_points,
        )

    layout = bracket.resolve(seeds, points, status, weeks)

    fallback = {f"{league_key}.t.{r['team_id']}": r for r in config.get("seeds", [])}
    team_info: dict[str, Any] = {}
    for seed, key in sorted(seeds.items()):
        live = teams.get(key, {})
        rec = standings.get(key, {})
        cfg = fallback.get(key, {})
        team_info[key] = {
            "seed": seed,
            "name": live.get("name") or cfg.get("name") or key,
            "manager": (live.get("manager") or cfg.get("manager")) if config.get("show_managers", True) else None,
            "logo": live.get("logo"),
            "record": (
                f"{rec['wins']}-{rec['losses']}" + (f"-{rec['ties']}" if str(rec.get("ties") or "0") != "0" else "")
                if rec.get("wins") is not None else None
            ),
            "points_for": rec.get("points_for"),
        }

    current = next((w for w in weeks if status[w] != bracket.FINAL), None)
    return {
        "league": {
            "name": config.get("league_name") or league["name"],
            "subtitle": config.get("subtitle"),
            "stakes": config.get("stakes"),
            "current_week": league["current_week"],
            "focus_week": current,
            "finished": all(status[w] == bracket.FINAL for w in weeks),
            "week_dates": config.get("week_dates", {}),
        },
        "teams": team_info,
        **layout,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=ROOT / "bracket.json")
    parser.add_argument("--out", type=Path, default=ROOT / "site" / "data.json")
    parser.add_argument("--fixtures", type=Path, help="read saved API responses from this folder instead of Yahoo")
    parser.add_argument("--today", help="YYYY-MM-DD, defaults to today in US Eastern-ish (UTC-5)")
    args = parser.parse_args()

    config = json.loads(args.config.read_text())
    today = args.today or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date().isoformat()

    try:
        client = Fixtures(args.fixtures) if args.fixtures else Yahoo()
        data = build(client, config, today)
    except YahooError as err:
        print(f"error: {err}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS"):
            # Shows up as an annotation on the run, readable without opening the log.
            message = str(err).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title=Yahoo update failed::{message}")
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    for week in data["weeks"]:
        print(f"Week {week['week']}: {week['status']}")
    known = sum(1 for p in data["placements"] if p["team"])
    print(f"placements decided: {known}/7 -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
