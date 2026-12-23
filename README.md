# Monday Night Microdose: consolation bracket

Yahoo only gives a 7-team playoff consolation games among the playoff teams, so seeds 8 to 14
would sit out Weeks 15–17. This site runs a bracket for them using each team's Yahoo weekly points.

- `site/index.html` is the bracket page and `site/matchup.html` shows one game's lineups. Both read `site/data.json`.
- `scripts/update.py` pulls scores from the Yahoo Fantasy API (read-only) and writes `data.json`.
- `scripts/bracket.py` holds the bracket rules.
- `workflow/update.yml` runs the update every 5 minutes during game days (Thu evening to Mon night, Pacific)
  and hourly otherwise, and publishes to GitHub Pages. `setup.sh` copies it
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
- **Try the animations:** add `?fx=finale` to the bracket URL for the champion takeover and the 14th place card
  (stand-in teams, marked "Preview", until the games are decided). On a matchup page, add `&fx=intro` for the
  title card or `&fx=lead` for the lead-change flash.
- **Team logos:** shown next to team names, with initials as the fallback. They're often personal photos, so
  `"show_logos"` in `bracket.json` can be `false`, or a list of seeds such as `[8, 9, 10]` to show only those.
- **Linking team names to Yahoo:** set `"link_teams": true`. The link opens the team's Yahoo page, which only
  signed-in league members can see, and it puts the league ID in the public `data.json`, so it's off by default.
- **League logo:** `site/league-logo.jpg` is the badge in the header and the tab icon. Replace the file to change it.

## What's public

The site is on GitHub Pages and has no login. To keep it low-profile:

- The page tells search engines not to index, cache or show snippets (`noindex` and related tags in `index.html`).
  It can't be hidden from anyone who has the link, and crawlers can ignore the tag. A `robots.txt` wouldn't help:
  Pages serves this site from a sub-path, where crawlers don't read it, and blocking a page can stop them from seeing `noindex`.
- `data.json` carries team names, seeds, records and scores. It has no Yahoo league or team IDs, no manager names
  (unless `show_managers` is true). Team logos are shown unless `show_logos` is false.
- Log lines and warnings have league and team IDs replaced before they're printed.
- Yahoo credentials are Actions secrets and never appear in the repo or the site.
- The repo is public, so `bracket.json` (league ID, team IDs, team names) is visible there.
  That doesn't give access to the league. If you want it tighter, ask for the league ID to move into an Actions secret.

## If something breaks

- **The Action fails with `invalid_grant`:** Yahoo no longer accepts the refresh token. This can happen if you
  re-run `warroom yahoo auth`. Run `./setup.sh --secrets-only`.
- **A finished game says "Yahoo hasn't sent scores":** after a week ends, a game is only decided on real
  points. If both teams show 0.00 or a score is missing, the game stays open and the Action posts a warning.
  `update.py` already tries three ways to get weekly points (see `fetch_week_points`). Run
  `python3 scripts/update.py --record tests/recorded` and look at the `week_N*.json` files to see what Yahoo sent.
- **Warning about "Lock Eliminated Teams":** with that Yahoo setting on, seeds 8 to 14 may not be able to set
  lineups, so their weekly scores would come from frozen rosters. The commissioner can turn it off in league settings.
- **After Week 17:** turn it off with `gh workflow disable update.yml`. The last published page stays up.

## Local test

```bash
python3 tests/test_bracket.py              # bracket rules and Yahoo parsing
python3 scripts/dev.py --week 16           # page with sample data at http://localhost:8000 (15, 16 or 17)
```

With real Yahoo data, once (needs the three `YAHOO_*` variables in your shell):

```bash
python3 scripts/update.py --record tests/recorded      # writes site/data.json and saves every response
python3 -m http.server -d site 8000                     # look at it
python3 scripts/update.py --fixtures tests/recorded     # replay later with no network
```

`tests/recorded/` is git-ignored because the raw responses include manager IDs.

## How Yahoo changes reach the page

Yahoo game weeks run Tuesday to Monday. Each run only reads the week in play from Yahoo, so lineup changes and
scores for that week show up on the next run (every 5 minutes on game days, hourly midweek, sometimes later because GitHub's scheduler
runs late). Future weeks are never requested.

Finished weeks are frozen. Once a run publishes a week as final with every game decided on real scores, later
runs reuse those points from the live site's `data.json` and never ask Yahoo about that week again. Nothing that
happens later, such as a Week 17 roster move or a stat correction, can change Week 15 or reshuffle the bracket.
A week whose games were left undecided isn't frozen and keeps being read until real scores arrive.

To re-read finished weeks anyway, run the workflow by hand from the Actions tab and tick
**Re-read finished weeks from Yahoo**. Locally: `python3 scripts/update.py --refresh-all`.

The site never writes to Yahoo. The Yahoo API has no way to create matchups for these teams.

## How often it updates

GitHub's scheduler can't run faster than every 5 minutes, so `*/3` isn't possible, and runs are sometimes
delayed by several minutes when GitHub is busy. Each run makes only a handful of Yahoo calls (finished
weeks are reused, not re-read), so 5-minute polling is far below any Yahoo limit. If you need a different
rhythm, edit the `cron:` lines in `.github/workflows/update.yml` (they're in UTC) and keep
`workflow/update.yml` identical. For something faster than 5 minutes you'd need an outside scheduler that
triggers the workflow.
