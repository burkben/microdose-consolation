# Monday Night Microdose: consolation bracket

Yahoo only gives a 7-team playoff consolation games among the playoff teams, so seeds 8 to 14
would sit out Weeks 15–17. This site runs a bracket for them using each team's Yahoo weekly points.

- `site/index.html` is the page. It reads `site/data.json`.
- `scripts/update.py` pulls scores from the Yahoo Fantasy API (read-only) and writes `data.json`.
- `scripts/bracket.py` holds the bracket rules.
- `workflow/update.yml` runs the update every 15 minutes and publishes to GitHub Pages. `setup.sh` copies it
  into `.github/workflows/`, which is where GitHub reads it from.

## Format

| Week | Climbing | Toilet Bowl |
| --- | --- | --- |
| 15 | 8 has a bye. 9 v 14, 10 v 13, 11 v 12. Winners climb. | Round 1 losers drop here. |
| 16 | 8 v lowest-seeded winner; the other two winners play. | Two best-seeded losers play. The worst-seeded loser waits in the final. |
| 17 | 8th place game (semi winners), 10th place game (semi losers). | Semi winner is 12th. Final: semi loser v the waiting team. Loser is 14th. |

Ties go to the higher seed.

## Setup (once, on your Mac)

```bash
cd ~/Football/consolation-tracker
./setup.sh
```

It needs the GitHub CLI (`brew install gh`, then `gh auth login`). It creates a public repo,
uploads the Yahoo client ID, client secret and refresh token from `~/Football/.env` and
`~/Football/data/yahoo_token.json` as encrypted Actions secrets, turns on Pages and runs the first update.

## Changing things

- **Seeds, names, the stakes line, week dates:** edit `bracket.json` and push. The page updates on the next run.
- **Showing manager names:** set `"show_managers": true` in `bracket.json`.
- **Sample data:** add `?demo` to the site URL.

## If something breaks

- **The Action fails with `invalid_grant`:** Yahoo no longer accepts the refresh token. This can happen if you
  re-run `warroom yahoo auth`. Run `./setup.sh --secrets-only`.
- **Scores stay at 0.00 during a live week:** Yahoo isn't returning weekly points for teams outside the
  playoffs. Check the Action log for the Week line.
- **After Week 17:** turn it off with `gh workflow disable update.yml`. The last published page stays up.

## Local test

```bash
python3 tests/test_bracket.py
```
