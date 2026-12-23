#!/usr/bin/env python3
"""Pull Yahoo scores for the seeds 8-14 bracket and write site/data.json.

Standard library only, so the GitHub Action needs no installs.

Credentials come from environment variables (GitHub Actions secrets):
  YAHOO_CLIENT_ID, YAHOO_CLIENT_SECRET, YAHOO_REFRESH_TOKEN
  YAHOO_REDIRECT_URI   optional, defaults to "oob"
  YAHOO_LEAGUE_KEY     optional, overrides bracket.json

  python3 scripts/update.py                      # live, writes site/data.json
  python3 scripts/update.py --record tests/recorded   # live, and save every Yahoo response
  python3 scripts/update.py --fixtures tests/recorded --today 2026-12-20   # replay offline
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bracket  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOKEN_URL = "https://api.login.yahoo.com/oauth2/get_token"
API_BASE = "https://fantasysports.yahooapis.com/fantasy/v2"
USER_AGENT = "microdose-consolation/1.0"
# ESPN's public NFL scoreboard: only used for whether each NFL game hasn't started,
# is on, or is over. Nothing about the league goes out with the request.
NFL_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
# Yahoo's NFL team abbreviations where ESPN's differ (after upper-casing).
NFL_ABBR = {"WAS": "WSH"}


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
                payload = json.load(resp)
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:300]
            raise YahooError(
                f"token refresh failed ({err.code}): {detail}\n"
                "If this says invalid_grant, the refresh token was revoked or replaced:\n"
                "re-run `./setup.sh --secrets-only` on your Mac to upload the current one."
            ) from None
        new_refresh = payload.get("refresh_token")
        if new_refresh and new_refresh != env["YAHOO_REFRESH_TOKEN"]:
            # Yahoo normally hands back the same one. If it ever rotates, the
            # stored secret keeps working until Yahoo retires it; this is the
            # early notice. The token itself is never printed.
            warn("Yahoo issued a new refresh token. If runs start failing with invalid_grant, "
                 "run ./setup.sh --secrets-only.")
        return payload["access_token"]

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


class Recorder:
    """Wraps a live client and saves every response it gets, named the way
    Fixtures reads them. Point --fixtures at the folder later to replay."""

    def __init__(self, inner: Any, folder: Path) -> None:
        self.inner = inner
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def get(self, kind: str, path: str) -> dict[str, Any]:
        payload = self.inner.get(kind, path)
        (self.folder / f"{kind}.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")
        return payload


WARNINGS: list[str] = []


def warn(message: str) -> None:
    """Collect a warning: printed to the log, flagged in the Actions UI, and
    written into data.json."""
    message = re.sub(r"\b\d+\.l\.\d+(\.t\.(\d+))?", lambda m: f"team {m.group(2)}" if m.group(2) else "league", message)
    WARNINGS.append(message)
    print(f"warning: {message}", file=sys.stderr)
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning title=Consolation bracket::{message}")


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
        "season": int(meta.get("season") or 0) or None,
        "current_week": int(meta.get("current_week") or 0),
        "end_week": int(meta.get("end_week") or 0) or None,
        "end_date": meta.get("end_date"),
        "finished": str(meta.get("is_finished") or "0") == "1",
        "playoff_start_week": int(settings.get("playoff_start_week") or 0) or None,
        "lock_eliminated_teams": str(settings.get("uses_lock_eliminated_teams") or "0") == "1",
    }


def parse_teams(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """team_key -> {name, manager, logo, pts, proj, rank, wins, losses, ties, points_for}"""
    teams: dict[str, dict[str, Any]] = {}
    for entry in items(find(payload, "teams")):
        team = parse_team(entry.get("team") if isinstance(entry, dict) else entry)
        if team:
            teams[team.pop("key")] = team
    return teams


def parse_team(node: Any) -> dict[str, Any] | None:
    """One Yahoo team node (list of dicts and lists) -> flat dict, or None."""
    team = absorb(node)
    key = team.get("team_key")
    if not key:
        return None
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
    team_points = team.get("team_points") or {}
    return {
        "key": key,
        "team_id": str(team.get("team_id")) if team.get("team_id") is not None else None,
        "name": team.get("name"),
        "manager": manager,
        "logo": logo,
        "url": team.get("url"),
        "pts": to_float(team_points.get("total")),
        "pts_coverage": team_points.get("coverage_type"),
        "pts_week": str(team_points.get("week")) if team_points.get("week") is not None else None,
        "proj": to_float((team.get("team_projected_points") or {}).get("total")),
        "rank": int(standings["rank"]) if str(standings.get("rank", "")).isdigit() else None,
        "wins": totals.get("wins"),
        "losses": totals.get("losses"),
        "ties": totals.get("ties"),
        "points_for": to_float(standings.get("points_for")),
    }


# -------------------------------------------------------------- weekly points


def _week_points_from(
    teams: dict[str, dict[str, Any]], team_keys: list[str], week: int,
) -> tuple[dict[str, dict[str, float | None]] | None, str]:
    """Check one response. Returns (points, "") if it's usable, else (None, why)."""
    out: dict[str, dict[str, float | None]] = {}
    for key in team_keys:
        t = teams.get(key)
        if t is None:
            return None, f"{key} missing from the response"
        # If Yahoo ignored the week and sent season totals, the numbers look
        # fine but are wrong. Reject anything that doesn't say it's this week.
        if t.get("pts_coverage") and t["pts_coverage"] != "week":
            return None, f"got {t['pts_coverage']} totals, not weekly"
        if t.get("pts_week") and t["pts_week"] != str(week):
            return None, f"got week {t['pts_week']} instead of {week}"
        if t.get("pts") is None:
            return None, f"no points for {key}"
        out[key] = {"pts": t["pts"], "proj": t.get("proj")}
    return out, ""


def fetch_week_points(
    client: Any, league_key: str, week: int, team_keys: list[str],
) -> dict[str, dict[str, float | None]]:
    """Weekly points for the seven bracket teams.

    Yahoo has served this a few ways over the years and teams outside the
    playoffs have no matchup, so the scoreboard is no help. Try, in order:
      1. league teams/stats;type=week;week=N   (one call)
      2. league teams/stats;week=N             (some reports say type=week now breaks it)
      3. team/{key}/stats;type=week;week=N     (one call per team)
    Take the first response that covers all seven teams for this week and
    has at least one non-zero score. If none has a non-zero score (a week
    that hasn't kicked off), use the first well-formed one.
    """
    league_calls = [
        (f"week_{week}", f"league/{league_key}/teams/stats;type=week;week={week}"),
        (f"week_{week}_alt", f"league/{league_key}/teams/stats;week={week}"),
    ]
    fallback: dict[str, dict[str, float | None]] | None = None
    problems: list[str] = []

    def consider(label: str, pts: dict[str, dict[str, float | None]] | None, why: str):
        nonlocal fallback
        if pts is None:
            problems.append(f"{label}: {why}")
            return None
        if any((p["pts"] or 0) != 0 for p in pts.values()):
            return pts
        problems.append(f"{label}: every score was 0.00")
        fallback = fallback or pts
        return None

    for kind, path in league_calls:
        try:
            teams = parse_teams(client.get(kind, path))
        except YahooError as err:
            problems.append(f"{kind}: {err}")
            continue
        hit = consider(kind, *_week_points_from(teams, team_keys, week))
        if hit:
            return hit

    # One request per team.
    per_team: dict[str, dict[str, Any]] = {}
    try:
        for key in team_keys:
            tid = key.rsplit(".", 1)[-1]
            team = parse_team(find(client.get(f"week_{week}_team_{tid}", f"team/{key}/stats;type=week;week={week}"), "team"))
            if team:
                per_team[team.pop("key")] = team
        hit = consider("per-team", *_week_points_from(per_team, team_keys, week))
        if hit:
            return hit
    except YahooError as err:
        problems.append(f"per-team: {err}")

    if fallback is not None:
        return fallback
    warn(f"Week {week}: couldn't get weekly points from Yahoo ({'; '.join(problems)})")
    return {key: {"pts": None, "proj": None} for key in team_keys}


# --------------------------------------------------------------------- rosters

BENCH_SLOTS = {"BN", "IR"}


def parse_roster(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """A team's roster for one week -> players in Yahoo's lineup order.

    Keeps only what the matchup page shows. No Yahoo player keys: the page
    has no use for them. Projected points are read if Yahoo includes them
    (player_projected_points); the API doesn't document that, so it may be None.
    """
    players: list[dict[str, Any]] = []
    for entry in items(find(payload, "players")):
        p = absorb(entry.get("player") if isinstance(entry, dict) else entry)
        if not p:
            continue
        name = p.get("name") or {}
        slot = absorb(p.get("selected_position") or {}).get("position")
        status = p.get("status")
        players.append({
            "name": name.get("full") if isinstance(name, dict) else str(name),
            "pos": p.get("display_position"),
            "nfl": p.get("editorial_team_abbr"),
            "slot": slot,
            # Yahoo's short injury tag: Q, D, O, IR, PUP-R, SUSP, NA...
            "status": status if isinstance(status, str) and status else None,
            "pts": to_float((p.get("player_points") or {}).get("total")),
            "proj": to_float((p.get("player_projected_points") or {}).get("total")),
        })
    return players


def fetch_rosters(
    client: Any, league_key: str, week: int, team_keys: list[str],
) -> dict[str, list[dict[str, Any]]]:
    """Each bracket team's lineup and player points for one week (one call per team).
    A team Yahoo won't serve is left out; the matchup page says so."""
    out: dict[str, list[dict[str, Any]]] = {}
    failed: list[str] = []
    for key in team_keys:
        tid = key.rsplit(".", 1)[-1]
        path = f"team/{key}/roster;week={week}/players/stats;type=week;week={week}"
        try:
            out[key] = parse_roster(client.get(f"roster_{week}_team_{tid}", path))
        except YahooError as err:
            failed.append(f"{key}: {err}")
    if failed:
        warn(f"Week {week}: couldn't get lineups for {len(failed)} of {len(team_keys)} teams (first: {failed[0]})")
    return out


def _clock(status: dict[str, Any]) -> str | None:
    """A live game's clock, Yahoo style: "Q2 4:55", "Half", "OT 3:10"."""
    detail = ((status.get("type") or {}).get("shortDetail") or "")
    if "half" in detail.lower():
        return "Half"
    period = int(status.get("period") or 0)
    clock = status.get("displayClock") or ""
    if not period:
        return None
    return f"{'OT' if period > 4 else f'Q{period}'} {clock}".strip()


def nfl_games(season: int, week: int) -> dict[str, dict[str, Any]] | None:
    """NFL team -> its game that week: state ("pre", "in" or "post", ESPN's terms),
    opponent, home or away, kickoff (UTC), and once it starts the clock and score.
    A team with no game is on a bye. None if the schedule can't be read."""
    url = f"{NFL_SCOREBOARD}?seasontype=2&week={week}&dates={season}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.load(resp)
    except (urllib.error.URLError, TimeoutError, ValueError) as err:
        print(f"warning: NFL schedule for week {week} unavailable, player game states left out ({err})",
              file=sys.stderr)
        return None
    out: dict[str, dict[str, Any]] = {}
    for event in payload.get("events") or []:
        status = event.get("status") or {}
        state = (status.get("type") or {}).get("state")
        if state not in ("pre", "in", "post"):
            continue
        for comp in event.get("competitions") or []:
            sides = [{"abbr": ((c.get("team") or {}).get("abbreviation") or "").upper(),
                      "home": c.get("homeAway") == "home",
                      "score": None if to_float(c.get("score")) is None else int(to_float(c.get("score")))}
                     for c in comp.get("competitors") or []]
            if len(sides) != 2 or not all(x["abbr"] for x in sides):
                continue
            for me, them in (sides, sides[::-1]):
                game: dict[str, Any] = {"state": state, "opp": them["abbr"], "home": me["home"],
                                        "kickoff": event.get("date")}
                if state != "pre":
                    game.update(score=me["score"], opp_score=them["score"])
                if state == "in":
                    game["clock"] = _clock(status)
                out[me["abbr"]] = game
    return out or None


def add_game_states(week_rosters: dict[str, list[dict[str, Any]]],
                    games: dict[str, dict[str, Any]] | None) -> None:
    """Give each player their NFL game (see nfl_games), or {"state": "bye"}. In place."""
    if not games:
        return
    for players in week_rosters.values():
        for p in players:
            nfl = (p.get("nfl") or "").upper()
            if nfl:
                p["game"] = dict(games.get(NFL_ABBR.get(nfl, nfl)) or {"state": "bye"})


def fill_from_rosters(week_points: dict[str, dict[str, Any]],
                      week_rosters: dict[str, list[dict[str, Any]]]) -> bool:
    """When Yahoo's team totals for a week are missing or all 0.00, use each team's
    starters' points from the lineups instead (a team's score is its starters' total).

    Seen live: once a week ends, the team stats calls can return 0.00 for every
    team while the roster call still has every player's points. Returns True if
    it filled anything in. In place.
    """
    if any((row.get("pts") or 0) != 0 for row in week_points.values()):
        return False
    if not any((p.get("pts") or 0) != 0 for team in week_rosters.values() for p in team
               if p.get("slot") not in BENCH_SLOTS):
        return False      # nobody has scored yet either: nothing to fill in
    filled = False
    for key, row in week_points.items():
        starters = [p for p in week_rosters.get(key, []) if p.get("slot") not in BENCH_SLOTS]
        scored = [p["pts"] for p in starters if p.get("pts") is not None]
        if scored:
            row["pts"] = round(sum(scored), 2)
            filled = True
    return filled


def add_done(week_points: dict[str, dict[str, Any]], week_rosters: dict[str, list[dict[str, Any]]]) -> None:
    """Mark a team done once every starter has finished playing: their NFL game is
    final or they're on a bye (an empty slot counts as done too). Bench and IR don't
    count. Unknown game states mean not done. In place."""
    for key, row in week_points.items():
        starters = [p for p in week_rosters.get(key, []) if p.get("slot") not in BENCH_SLOTS]
        played = [p for p in starters if p.get("nfl")]
        row["done"] = bool(played) and all(
            isinstance(p.get("game"), dict) and p["game"].get("state") in ("post", "bye") for p in played)


def nfl_summary(games: dict[str, dict[str, Any]] | None) -> dict[str, Any] | None:
    """Whether any NFL game is on right now, and when the next one starts."""
    if not games:
        return None
    kickoffs = sorted(g["kickoff"] for g in games.values() if g.get("state") == "pre" and g.get("kickoff"))
    return {
        "in_progress": any(g.get("state") == "in" for g in games.values()),
        "next_kickoff": kickoffs[0] if kickoffs else None,
        "all_done": all(g.get("state") == "post" for g in games.values()),
    }


def starters_total(players: list[dict[str, Any]], field: str) -> float | None:
    """Sum of a field over the starting lineup, or None if any starter lacks it."""
    starters = [p for p in players if p.get("slot") not in BENCH_SLOTS]
    if not starters or any(p.get(field) is None for p in starters):
        return None
    return round(sum(p[field] for p in starters), 2)


def player_id(p: dict[str, Any]) -> str:
    """How a player is matched between runs (no Yahoo ids in the published file)."""
    return f"{p.get('name')}|{p.get('nfl')}|{p.get('pos')}"


def keep_orig(proj: float | None, before: float | None, started: bool) -> float | None:
    """The original projection: it follows the live projection until the week's
    first game starts (lineup changes before kickoff count), then stays put.
    Something first seen after kickoff starts from its projection at that point."""
    if not started:
        return proj
    return before if before is not None else proj


# ----------------------------------------------------------------------- build


def load_previous(source: str | None) -> dict[str, Any] | None:
    """The last published data.json, from a URL or a local path. None if unavailable."""
    if not source:
        return None
    try:
        if source.startswith(("http://", "https://")):
            req = urllib.request.Request(source, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.load(resp)
        return json.loads(Path(source).read_text())
    except (OSError, ValueError, urllib.error.URLError) as err:
        print(f"note: no previous data.json to freeze from ({err}); reading every week from Yahoo", file=sys.stderr)
        return None


def setting_allows(setting: Any, seed: int) -> bool:
    """True/False, or a list of seeds the setting applies to."""
    if isinstance(setting, list):
        return seed in setting
    return setting is True


YAHOO_TEAM_URL = "https://football.fantasysports.yahoo.com/f1/"


def team_url(api_url: str | None, league_key: str, team_key: str) -> str | None:
    """Yahoo's page for a team. Uses the API's url if it's a Yahoo one, else builds it."""
    if isinstance(api_url, str) and api_url.startswith(YAHOO_TEAM_URL):
        return api_url
    try:
        league_num = league_key.split(".l.")[1]
        return f"{YAHOO_TEAM_URL}{league_num}/{team_key.rsplit('.', 1)[-1]}"
    except IndexError:
        return None


def public_ids(seeds: dict[int, str]) -> dict[str, str]:
    """Yahoo team key -> the neutral id used in the published file ("seed9")."""
    return {key: f"seed{seed}" for seed, key in seeds.items()}


def rename_keys(node: Any, ids: dict[str, str]) -> Any:
    """Swap every Yahoo team key, as a value or a dict key, for its public id."""
    if isinstance(node, dict):
        return {ids.get(k, k): rename_keys(v, ids) for k, v in node.items()}
    if isinstance(node, list):
        return [rename_keys(v, ids) for v in node]
    if isinstance(node, str):
        return ids.get(node, node)
    return node


def frozen_weeks(
    previous: dict[str, Any] | None, weeks: list[int], team_keys: list[str], ids: dict[str, str] | None = None,
) -> dict[int, dict[str, Any]]:
    """Weeks the last published run already settled, with the points it used.

    A week is frozen once a run has published it as final with every game
    decided on real scores. After that it is never read from Yahoo again, so
    nothing that happens later (a Week 17 roster move, a stat correction)
    can change a finished week or the bracket built on it.
    """
    out: dict[int, dict[str, Any]] = {}
    if not previous:
        return out
    by_week = {w.get("week"): w for w in previous.get("weeks", [])}
    saved = previous.get("points") or {}
    for week in weeks:
        wk, pts = by_week.get(week), saved.get(str(week))
        if not wk or wk.get("status") != bracket.FINAL or not pts:
            continue
        cards = [c for lane in wk.get("lanes", []) for c in lane.get("cards", [])]
        if any(c.get("unresolved") for c in cards):
            continue
        # The published file uses public ids; older or unrenamed files use Yahoo keys.
        row = {k: pts.get(k) if k in pts else pts.get((ids or {}).get(k, "")) for k in team_keys}
        if not all(r and r.get("pts") is not None for r in row.values()):
            continue
        out[week] = {k: {"pts": r["pts"], "proj": r.get("proj"), "orig_proj": r.get("orig_proj")}
                     for k, r in row.items()}
    return out


def _previous_row(previous: dict[str, Any] | None, section: str, week: int, key: str,
                  ids: dict[str, str]) -> Any:
    """previous[section][week][team], found by public id or (older files) Yahoo key."""
    saved = ((previous or {}).get(section) or {}).get(str(week)) or {}
    return saved.get(ids.get(key, "")) if ids.get(key, "") in saved else saved.get(key)


def previous_rosters(previous: dict[str, Any] | None, week: int, team_keys: list[str],
                     ids: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """A frozen week's lineups, as last published. Never re-read from Yahoo."""
    out = {}
    for key in team_keys:
        row = _previous_row(previous, "rosters", week, key, ids)
        if isinstance(row, list):
            out[key] = row
    return out


def add_projections(
    week_points: dict[str, dict[str, float | None]],
    week_rosters: dict[str, list[dict[str, Any]]],
    previous: dict[str, Any] | None,
    week: int,
    ids: dict[str, str],
    started: bool,
) -> None:
    """Fill in each team's and player's projection and original projection, in place."""
    for key, row in week_points.items():
        players = week_rosters.get(key, [])
        if row.get("proj") is None:
            # Yahoo didn't send a team projection: add up the starters'.
            row["proj"] = starters_total(players, "proj")
        before = _previous_row(previous, "points", week, key, ids) or {}
        row["orig_proj"] = keep_orig(row.get("proj"), before.get("orig_proj"), started)

        before_players = {player_id(p): p for p in (_previous_row(previous, "rosters", week, key, ids) or [])
                          if isinstance(p, dict)}
        for p in players:
            p["orig_proj"] = keep_orig(p.get("proj"), (before_players.get(player_id(p)) or {}).get("orig_proj"),
                                       started)


def build(
    client: Any,
    config: dict[str, Any],
    today: str,
    previous: dict[str, Any] | None = None,
    refresh_all: bool = False,
    games: Callable[[int, int], dict[str, dict[str, Any]] | None] | None = None,
) -> dict[str, Any]:
    """games(season, week) gives each NFL team's game state (see nfl_games); left
    out, players carry no game state and the page falls back to the week's status."""
    WARNINGS.clear()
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
    rosters: dict[int, dict[str, list[dict[str, Any]]]] = {}
    status: dict[int, str] = {}
    nfl: dict[int, dict[str, Any]] = {}
    team_keys = [seeds[s] for s in sorted(seeds)]
    ids = public_ids(seeds)
    frozen = {} if refresh_all else frozen_weeks(previous, weeks, team_keys, ids)
    for week in weeks:
        if week in frozen:
            points[week] = frozen[week]
            rosters[week] = previous_rosters(previous, week, team_keys, ids)
            print(f"Week {week}: frozen, using the published result")
        elif week <= league["current_week"]:
            # Only weeks that aren't settled yet are read from Yahoo. In
            # practice that's the week in play (Tuesday to Monday), plus the
            # week that just ended until one run publishes it as final.
            points[week] = fetch_week_points(client, league_key, week, team_keys)
            rosters[week] = fetch_rosters(client, league_key, week, team_keys)
            if fill_from_rosters(points[week], rosters[week]):
                print(f"Week {week}: Yahoo's team totals were empty, using the starters' points from the lineups",
                      file=sys.stderr)
            if games:
                season = league.get("season") or int(today[:4]) - (int(today[5:7]) < 8)
                week_games = games(season, week)
                add_game_states(rosters[week], week_games)
                add_done(points[week], rosters[week])
                summary = nfl_summary(week_games)
                if summary:
                    nfl[week] = summary
        # Weeks after the current one are never requested.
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
        if week not in frozen and week in points:
            add_projections(points[week], rosters.get(week, {}), previous, week, ids,
                            started=status[week] != bracket.UPCOMING)

    layout = bracket.resolve(seeds, points, status, weeks)
    for wk in layout["weeks"]:
        for lane in wk["lanes"]:
            for card in lane["cards"]:
                if card.get("unresolved"):
                    warn(f"Week {wk['week']} {card['title']}: the week is over but Yahoo has no "
                         "scores for it, so it's left undecided.")
    if league.get("lock_eliminated_teams"):
        warn("Yahoo's 'Lock Eliminated Teams' setting is on. Seeds 8-14 may not be able to change "
             "lineups or make moves, so their scores would come from frozen rosters.")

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
            # Logos can be personal photos. bracket.json: show_logos is true, false, or a list of seeds.
            "logo": live.get("logo") if setting_allows(config.get("show_logos", False), seed) else None,
            # Links go to Yahoo's team page, which only league members can open, and they carry the
            # league id, so they're off unless link_teams is true.
            "url": team_url(live.get("url"), league_key, key) if config.get("link_teams", False) else None,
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
        "warnings": list(WARNINGS),
        # Saved so the next run can freeze finished weeks without asking Yahoo.
        "points": {str(w): p for w, p in points.items()},
        # Lineups and player points for the matchup pages, per week and team.
        "rosters": {str(w): r for w, r in rosters.items()},
        "frozen_weeks": sorted(frozen),
        # Per unfinished week: is an NFL game on now, and when's the next kickoff.
        "nfl": {str(w): v for w, v in nfl.items()},
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=ROOT / "bracket.json")
    parser.add_argument("--out", type=Path, default=ROOT / "site" / "data.json")
    parser.add_argument("--fixtures", type=Path, help="read saved API responses from this folder instead of Yahoo")
    parser.add_argument("--record", type=Path, help="call Yahoo and also save every response to this folder")
    parser.add_argument("--previous", default=os.environ.get("PREVIOUS_DATA_URL"),
                        help="last published data.json (URL or path); its finished weeks are reused, not re-read")
    parser.add_argument("--refresh-all", action="store_true",
                        default=os.environ.get("REFRESH_ALL", "").lower() in ("1", "true", "yes"),
                        help="ignore frozen weeks and read every week from Yahoo again")
    parser.add_argument("--today", help="YYYY-MM-DD, defaults to today in US Eastern-ish (UTC-5)")
    args = parser.parse_args()

    config = json.loads(args.config.read_text())
    today = args.today or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date().isoformat()

    try:
        if args.fixtures and args.record:
            parser.error("use --fixtures or --record, not both")
        client = Fixtures(args.fixtures) if args.fixtures else Yahoo()
        if args.record:
            client = Recorder(client, args.record)
        data = build(client, config, today, previous=load_previous(args.previous), refresh_all=args.refresh_all,
                     games=None if args.fixtures else nfl_games)
    except YahooError as err:
        print(f"error: {err}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS"):
            # Shows up as an annotation on the run, readable without opening the log.
            message = str(err).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title=Yahoo update failed::{message}")
        return 1

    # The published file carries no Yahoo league or team ids.
    ids = {key: f"seed{info['seed']}" for key, info in data["teams"].items()}
    data = rename_keys(data, ids)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    for week in data["weeks"]:
        print(f"Week {week['week']}: {week['status']}")
    known = sum(1 for p in data["placements"] if p["team"])
    print(f"placements decided: {known}/7 -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
