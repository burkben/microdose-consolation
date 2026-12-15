#!/usr/bin/env python3
"""Local preview: build site/data.json from fake Yahoo responses and serve the page.

No Yahoo account, secrets or network needed. Uses the same fixture shapes the
tests use, so it exercises update.build() and the page exactly as the Action would.

  python3 scripts/dev.py                 # Week 16 in progress, http://localhost:8000
  python3 scripts/dev.py --week 15       # Round 1 in progress
  python3 scripts/dev.py --week 17 --port 9000
  python3 scripts/dev.py --no-serve      # just write site/data.json and exit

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
# Pretend today is mid-week so the "ended" date logic stays out of the way.
TODAY = {15: "2026-12-18", 16: "2026-12-25", 17: "2026-12-31"}


def build_data(week: int) -> dict:
    scores = {
        w: {SEED_TEAM_IDS[seed]: pts for seed, pts in by_seed.items()}
        for w, by_seed in SCENARIO.items() if w <= week
    }
    config = json.loads((ROOT / "bracket.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=week, scores=scores)
        return update.build(update.Fixtures(folder), config, today=TODAY[week])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--week", type=int, choices=(15, 16, 17), default=16)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-serve", action="store_true")
    args = parser.parse_args()

    data = build_data(args.week)
    data = update.rename_keys(data, {k: f"seed{v['seed']}" for k, v in data["teams"].items()})  # same as a real run
    out = ROOT / "site" / "data.json"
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
