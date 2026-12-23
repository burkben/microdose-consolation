# Project notes for Claude

A small static site that builds the "other" bracket (seeds 8-14) for a 14-team Yahoo Fantasy Football
league whose 7-team playoff gives those teams no games. Yahoo is read-only here: the app reads scores
and works out the bracket itself. This repo is public, so keep personal details, league and team IDs,
and anything from `.env` out of commits, docs and logs.

## Layout
- `scripts/bracket.py`: pure bracket logic (no I/O). Round 1 is 9v14, 10v13, 11v12 with 8 on a bye.
  Week 16 reseeds: 8 plays the lowest-seeded Round 1 winner. Ties go to the higher seed.
  Internally seeds stay 8-14 (as do the `seedN` ids in `data.json`); the page shows them as 1-7
  (`bseed`, league seed minus 7). Each game has a short `places` tag instead of a sentence.
- `scripts/update.py`: Yahoo client plus `build()`; writes `site/data.json`. Supports `--record DIR`,
  `--fixtures DIR` (replay), `--previous`, `--refresh-all`.
- `scripts/dev.py`: local preview from fake fixtures (`python3 scripts/dev.py --week 16`).
- `scripts/yahoo_auth.py`: gets a Yahoo refresh token and writes `.env` (mode 600, git-ignored).
- `site/index.html`: the bracket; inline CSS and JS; reads `data.json`. 1970s look, on purpose.
  Game cards link to `matchup.html?g=<card id>`.
- `site/matchup.html`: one game, Yahoo-style: both lineups slot by slot, bench in its own section
  (always shown). Self-contained like index.html, so shared helpers and colours are duplicated.
- Animations (all inline, no libraries, all off under `prefers-reduced-motion`; state kept in the browser under `mnm:` keys):
  every matchup page has rolling score digits and a tug-of-war bar (left team orange, right team avocado; the ball
  moves toward the trailing team's side) and flashes "Lead change!" when the leader differs from the last one this
  device saw. The two Week 17 finals (`eighth`, `toilet_final`) open with a VS title card, once per visit, until
  decided. On the bracket, once place 8 is known a champion takeover plays once per device and leaves a card with
  "Play it again"; place 14 gets the license plate card. `?fx=finale`, `&fx=intro` and `&fx=lead` preview them.
- `site/demo.json`: what `?demo` shows; regenerate with `python3 scripts/dev.py --week 16 --demo`.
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
- **Results come in early.** A team is `done` once every starter's NFL game is final or a bye (bench
  ignored). When both teams in a game are done, it's decided while the week is still live. A team moves
  into a later round as soon as every possible result of the open games puts it in the same spot
  (`bracket._fixed` tries them all). Done teams show only their original projection.
- The "Live" badge only shows while an NFL game is on (`nfl` in `data.json`); otherwise it shows the next kickoff.
- A finished game with missing scores, or 0.00 for both, is "unresolved" and does not advance anyone.
- Weekly points come from starters only (Yahoo's matchup score). Bench and IR do not count.
- Seen live (Week 15 → 16): once a week ends, all three team-stats calls can return 0.00 for every team
  while the roster call still has every player's points. `fill_from_rosters` then uses the starters' sum.
- Lineups come from `team/{key}/roster;week=N/players/stats;type=week;week=N`, one call per team per
  unfrozen week, saved as `rosters` in `data.json` (no Yahoo player keys). Frozen weeks reuse them.
- Each player's NFL game (`game`: state pre/in/post/bye, opponent, home, kickoff, clock, scores) comes from
  ESPN's public scoreboard, one call per unfrozen week, nothing about the league sent (`nfl_games`). Yahoo
  has no such field. The matchup page shows a Yahoo-style game line under each player, fades players whose
  game hasn't started, bolds live ones, marks finished ones "Final". No per-player
  projections: Yahoo's API doesn't provide them, so the page shows only the team projection.
- Original projections (`orig_proj`, team and player) follow the live projection until the week has
  any points, then stay as last published. Team projection falls back to the starters' sum.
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
- Player projections: confirmed absent. Live Week 15 rosters had `player_projected_points` on no player,
  so `proj` is always null and the matchup page no longer shows a player Proj column. Getting them from
  outside sources (e.g. Sleeper) was considered and skipped.
- Not handled on purpose: Yahoo stat corrections, and any bracket other than these exact 7 teams.
