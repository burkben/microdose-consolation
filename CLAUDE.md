# Project notes for Claude

A small static site that builds the "other" bracket (seeds 8-14) for a 14-team Yahoo Fantasy Football
league whose 7-team playoff gives those teams no games. Yahoo is read-only here: the app reads scores
and works out the bracket itself. This repo is public, so keep personal details, league and team IDs,
and anything from `.env` out of commits, docs and logs.

## Layout
- `scripts/bracket.py`: pure bracket logic (no I/O). Round 1 is 9v14, 10v13, 11v12 with 8 on a bye.
  Week 16 reseeds: 8 plays the lowest-seeded Round 1 winner. Ties go to the higher seed.
- `scripts/update.py`: Yahoo client plus `build()`; writes `site/data.json`. Supports `--record DIR`,
  `--fixtures DIR` (replay), `--previous`, `--refresh-all`.
- `scripts/dev.py`: local preview from fake fixtures (`python3 scripts/dev.py --week 16`).
- `scripts/yahoo_auth.py`: gets a Yahoo refresh token and writes `.env` (mode 600, git-ignored).
- `site/index.html`: one file with inline CSS and JS; reads `data.json`. 1970s look, on purpose.
- `bracket.json`: the config: seeds 8-14 (fixed on purpose), week dates, `show_logos`, `link_teams`.
- `workflow/update.yml` and `.github/workflows/update.yml`: must stay identical (a test checks).

## Commands
- Tests: `python3 tests/test_bracket.py` (all should pass; no network needed).
- Load credentials: `set -a; source .env; set +a`, then `python3 scripts/update.py`.
- Capture real responses for tests and replay: `python3 scripts/update.py --record tests/recorded`
  (`tests/recorded/` is git-ignored).
- Serve the site: `python3 -m http.server -d site 8000`.

## Rules worth keeping
- **Finished weeks are frozen.** A week that is final, with every game on real scores, is reused from the
  published `data.json` and never re-read from Yahoo. Only the current week (Tue to Mon) is fetched.
  `--refresh-all` overrides. Future weeks are never requested.
- A finished game with missing scores, or 0.00 for both, is "unresolved" and does not advance anyone.
- Weekly points come from starters only (Yahoo's matchup score). Bench and IR do not count.
- The published `data.json` renames Yahoo team keys to `seedN`, so it holds no Yahoo IDs.
- Privacy: `noindex` meta tags, no `robots.txt` (blocking a page can hide its `noindex`), managers hidden,
  warnings scrubbed of IDs. Team links go to Yahoo pages that only league members can open, so
  `link_teams` is off by default.
- GitHub Actions can't poll faster than every 5 minutes. Cron is UTC: 5-minute polling Thursday evening
  to Monday night Pacific, hourly otherwise.

## Status
- Yahoo API access was applied for and may still be pending. The fallback weekly-points URLs and parsing
  have only been tested against hand-written fixtures. Once approved: record real responses, check one
  team's weekly total against Yahoo's matchup page, and confirm team logos load.
- Not handled on purpose: Yahoo stat corrections, and any bracket other than these exact 7 teams.
