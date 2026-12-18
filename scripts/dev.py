#!/usr/bin/env python3
"""Local preview: build site/data.json from fake Yahoo responses and serve the page.

No Yahoo account, secrets or network needed. Uses the same fixture shapes the
tests use, so it exercises update.build() and the page exactly as the Action would.

  python3 scripts/dev.py                 # Week 16 in progress, http://localhost:8000
  python3 scripts/dev.py --week 15       # Round 1 in progress
  python3 scripts/dev.py --week 17 --port 9000
  python3 scripts/dev.py --no-serve      # just write site/data.json and exit
  python3 scripts/dev.py --demo          # rewrite site/demo.json (what ?demo shows) and exit

Scenario: round 1 has three upsets (14, 10 and 12 win), so reseeding and the
toilet-bowl ordering all get used.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import socketserver
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import update  # noqa: E402
from test_bracket import SEED_TEAM_IDS, write_fixtures  # noqa: E402

# seed -> points, per week. Weeks after --week are left out; the current week is partial.
SCENARIO = {
    15: {9: 104.2, 14: 118.6, 10: 98.1, 13: 87.4, 11: 92.0, 12: 101.3},
    16: {8: 110.4, 14: 95.0, 10: 88.2, 12: 121.7, 9: 77.3, 11: 83.9},
    17: {8: 60.2, 12: 71.5, 14: 40.0, 10: 55.3, 9: 30.0, 13: 45.5},
}
# seed -> projection before kickoff, then by the time of the snapshot.
PROJ_BEFORE = {8: 108.5, 9: 104.0, 10: 101.2, 11: 99.4, 12: 97.0, 13: 95.3, 14: 92.1}
PROJ_NOW = {8: 112.6, 9: 96.4, 10: 101.2, 11: 104.8, 12: 118.9, 13: 88.0, 14: 99.7}
# Pretend today is mid-week so the "ended" date logic stays out of the way.
TODAY = {15: "2026-12-18", 16: "2026-12-25", 17: "2026-12-31"}
KICKOFF_EVE = {15: "2026-12-16", 16: "2026-12-23", 17: "2026-12-30"}
# NFL games during the snapshot, so the matchup page shows not-started, live and
# final players side by side. Teams not listed are on a bye. Kickoffs are UTC.
_GAMES = [  # (away, home, state, away score, home score, clock, kickoff)
    ("HOU", "SF", "post", 24, 17, None, "2026-12-25T18:00Z"),
    ("KC", "CAR", "post", 31, 10, None, "2026-12-25T21:30Z"),
    ("TEN", "JAX", "in", 14, 13, "Q3 8:12", "2026-12-27T18:00Z"),
    ("BUF", "ATL", "in", 7, 21, "Q2 1:45", "2026-12-27T18:00Z"),
    ("DET", "MIN", "pre", None, None, None, "2026-12-27T21:25Z"),
    ("PHI", "CHI", "pre", None, None, None, "2026-12-28T01:20Z"),
    ("SEA", "LAR", "post", 20, 23, None, "2026-12-26T21:30Z"),
]


def fake_games(phase: str) -> dict:
    out = {}
    for away, home, state, a_pts, h_pts, clock, kickoff in _GAMES:
        if phase != "during":
            state, a_pts, h_pts, clock = "pre", None, None, None
        for me, them, mine, theirs, is_home in ((away, home, a_pts, h_pts, False), (home, away, h_pts, a_pts, True)):
            g = {"state": state, "opp": them, "home": is_home, "kickoff": kickoff}
            if state != "pre":
                g.update(score=mine, opp_score=theirs)
            if state == "in":
                g["clock"] = clock
            out[me] = g
    return out


def build_data(week: int) -> dict:
    """Runs the updater the way the Action would over the weeks: for each week,
    a run before kickoff (which sets the original projections), then one during
    the week, each reading the last one's published file."""
    config = json.loads((ROOT / "bracket.json").read_text())
    by_tid = lambda seeds: {SEED_TEAM_IDS[s]: v for s, v in seeds.items()}
    previous = None
    data: dict = {}
    for w in range(15, week + 1):
        played = {x: by_tid(SCENARIO[x]) for x in SCENARIO if x < w}
        proj = {x: by_tid(PROJ_NOW) for x in SCENARIO if x < w}
        for phase in ("before", "during"):
            scores = {**played, w: by_tid(SCENARIO[w])} if phase == "during" else played
            proj_w = {**proj, w: by_tid(PROJ_NOW if phase == "during" else PROJ_BEFORE)}
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                write_fixtures(folder, current_week=w, scores=scores, proj=proj_w)
                games = fake_games(phase)
                data = update.build(update.Fixtures(folder), config,
                                    today=TODAY[w] if phase == "during" else KICKOFF_EVE[w], previous=previous,
                                    games=lambda season, week, g=games: g)
            previous = update.rename_keys(data, {k: f"seed{v['seed']}" for k, v in data["teams"].items()})
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--week", type=int, choices=(15, 16, 17), default=16)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-serve", action="store_true")
    parser.add_argument("--demo", action="store_true", help="write site/demo.json instead, then exit")
    args = parser.parse_args()

    data = build_data(args.week)
    data = update.rename_keys(data, {k: f"seed{v['seed']}" for k, v in data["teams"].items()})  # same as a real run
    out = ROOT / "site" / ("demo.json" if args.demo else "data.json")
    if args.demo:
        args.no_serve = True
        for team in data["teams"].values():
            team["logo"] = None      # the fixtures' logo urls don't exist
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {out.relative_to(ROOT)} (week {args.week} in progress)")
    if args.no_serve:
        return 0

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT / "site"))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"Open http://localhost:{args.port}  (Ctrl-C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
