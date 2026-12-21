"""Rules for the seeds 8-14 bracket. Pure functions, no network or file I/O.

Format (three weeks, seven teams, one team sits each week):

  Week 1  Round 1         8 has a bye. 9 v 14, 10 v 13, 11 v 12.
                          Winners move up; losers drop into the Toilet Bowl.

  Week 2  Semifinals      Reseeded: 8 plays the lowest-seeded Round 1 winner,
                          the other two winners play each other.
          Toilet semi     The two best-seeded Round 1 losers play.
                          The worst-seeded Round 1 loser waits in the final.

  Week 3  8th place       Semifinal winners.
          10th place      Semifinal losers.
          12th place      Toilet semi winner is safe in 12th.
          Toilet final    Toilet semi loser v the worst-seeded Round 1 loser.
                          Loser finishes 14th.

The waiting team in the Toilet Bowl is the mirror image of the championship
bye: the best seed skips a round on the way up, the worst seed skips a round
on the way down. Every Round 1 loser gets at least one chance to escape.

Ties go to the higher seed (the league's playoff tiebreaker).

A game is decided as soon as every starter on both teams has finished playing
(each team's "done" flag), even before the fantasy week ends. A team moves into
a later game as soon as it would land there whatever happens in the games that
are still open: every possible result is tried, and only a team that ends up in
the same spot every time is placed.

Seeds here are the league seeds 8-14. The page shows them as bracket seeds
1-7 (league seed minus 7), which each slot carries as "bseed".
"""

from __future__ import annotations

from itertools import product
from typing import Any

FINAL = "final"
LIVE = "live"
UPCOMING = "upcoming"
FIRST_SEED = 8


def bracket_seed(seed: int) -> int:
    """League seed 8-14 -> the 1-7 seed shown on the page."""
    return seed - FIRST_SEED + 1


def has_real_scores(a: float | None, b: float | None) -> bool:
    """True if a finished game's points can be trusted to pick a winner.

    Missing points for either team, or 0.00 for both, means Yahoo didn't
    return weekly totals for these teams. A real 0.00 v 0.00 game isn't
    going to happen with full lineups.
    """
    if a is None or b is None:
        return False
    return not (a == 0 and b == 0)


def week_status(
    week: int,
    *,
    current_week: int,
    finished: bool,
    end_week: int | None = None,
    end_date: str | None = None,
    today: str | None = None,
    has_points: bool = False,
) -> str:
    """final / live / upcoming for one fantasy week."""
    if finished or week < current_week:
        return FINAL
    if end_week is not None and week == end_week and end_date and today and today > end_date:
        return FINAL
    if week == current_week:
        return LIVE if has_points else UPCOMING
    return UPCOMING


def _fixed(scenarios: list[dict[str, tuple[str | None, ...]]],
           seed_of: dict[str, int]) -> dict[str, list[str | None]]:
    """For each game (or note), the teams that are in it in every scenario.

    A team that's always in the same slot stays in that slot. One that's always
    in the game but in different slots fills the first free one (the game lists
    the higher seed first anyway once both teams are known).
    """
    out: dict[str, list[str | None]] = {}
    for key in scenarios[0]:
        options = [sc[key] for sc in scenarios]
        slots = [options[0][i] if all(o[i] == options[0][i] for o in options) else None
                 for i in range(len(options[0]))]
        always = set(options[0]).intersection(*map(set, options)) - set(slots) - {None}
        for team in sorted(always, key=seed_of.__getitem__):
            slots[slots.index(None)] = team
        out[key] = slots
    return out


class _Bracket:
    def __init__(
        self,
        seeds: dict[int, str],
        points: dict[int, dict[str, dict[str, float | None]]],
        status: dict[int, str],
        weeks: list[int],
    ) -> None:
        self.seeds = seeds
        self.seed_of = {team: seed for seed, team in seeds.items()}
        self.points = points
        self.status = status
        self.weeks = weeks

    # ----------------------------------------------------------------- helpers

    def slot(self, week: int, team: str | None, placeholder: str) -> dict[str, Any]:
        if team is None:
            return {"team": None, "seed": None, "bseed": None, "placeholder": placeholder,
                    "pts": None, "proj": None, "orig_proj": None}
        week_pts = self.points.get(week, {}).get(team, {})
        return {
            "team": team,
            "seed": self.seed_of[team],
            "bseed": bracket_seed(self.seed_of[team]),
            "placeholder": None,
            "pts": week_pts.get("pts"),
            "proj": week_pts.get("proj"),
            "orig_proj": week_pts.get("orig_proj"),
            # Every starter has finished playing (see update.add_done).
            "done": bool(week_pts.get("done")),
        }

    def by_seed(self, teams: list[str]) -> list[str]:
        return sorted(teams, key=lambda t: self.seed_of[t])

    def game(
        self,
        gid: str,
        week: int,
        title: str,
        a: tuple[str | None, str],
        b: tuple[str | None, str],
        places: str,
    ) -> dict[str, Any]:
        """Build one game. a and b are (team or None, placeholder text).
        places is the short "what's at stake" tag shown on the card."""
        status = self.status.get(week, UPCOMING)
        team_a, team_b = a[0], b[0]
        # Higher seed is always listed first once both teams are known.
        if team_a and team_b and self.seed_of[team_b] < self.seed_of[team_a]:
            a, b = b, a
            team_a, team_b = team_b, team_a
        slots = [self.slot(week, team_a, a[1]), self.slot(week, team_b, b[1])]

        winner = loser = leader = None
        unresolved = False
        decided_early = False
        if team_a and team_b:
            raw_a, raw_b = slots[0]["pts"], slots[1]["pts"]
            pa = raw_a or 0.0
            pb = raw_b or 0.0
            if status == FINAL and not has_real_scores(raw_a, raw_b):
                # The week is over but Yahoo gave us nothing usable. Deciding
                # this on zeros would hand every game to the higher seed and
                # reseed the next round on bad data, so leave it open.
                unresolved = True
            elif status == FINAL:
                # Ties go to the higher seed, who is slot 0.
                winner, loser = (team_a, team_b) if pa >= pb else (team_b, team_a)
            elif status == LIVE and slots[0]["done"] and slots[1]["done"] and has_real_scores(raw_a, raw_b):
                # Every starter on both teams has played: nothing left to change
                # the result, so it's decided now rather than when the week ends.
                winner, loser = (team_a, team_b) if pa >= pb else (team_b, team_a)
                decided_early = True
            elif status == LIVE and pa != pb:
                leader = team_a if pa > pb else team_b

        return {
            "type": "game",
            "id": gid,
            "week": week,
            "title": title,
            "status": status,
            "places": places,
            "slots": slots,
            "winner": winner,
            "loser": loser,
            "leader": leader,
            "unresolved": unresolved,
            # Decided before the fantasy week ended (every starter has played).
            "decided": winner is not None,
            "decided_early": decided_early,
        }

    def note(self, nid: str, week: int, title: str, team: str | None, placeholder: str, text: str) -> dict[str, Any]:
        return {
            "type": "note",
            "id": nid,
            "week": week,
            "title": title,
            "status": self.status.get(week, UPCOMING),
            "slot": self.slot(week, team, placeholder),
            "text": text,
        }

    # ------------------------------------------------------------------- rules

    def resolve(self) -> dict[str, Any]:
        w1, w2, w3 = self.weeks
        s = self.seeds

        # Week 1 ----------------------------------------------------------
        def vs(hi: int, lo: int) -> str:
            return f"{bracket_seed(hi)} v {bracket_seed(lo)}"

        r1_places = "Winner 8th–11th · loser 12th–14th"
        r1 = [
            self.game("r1a", w1, vs(9, 14), (s[9], ""), (s[14], ""), r1_places),
            self.game("r1b", w1, vs(10, 13), (s[10], ""), (s[13], ""), r1_places),
            self.game("r1c", w1, vs(11, 12), (s[11], ""), (s[12], ""), r1_places),
        ]
        bye = self.note("bye8", w1, "Bye", s[8], "", "The 1 seed sits out Round 1 and goes straight to the semifinals.")

        # Week 2 ----------------------------------------------------------
        # Every way the open Round 1 games could go (a decided game has one way).
        def ways(g: dict[str, Any], pair: tuple[str | None, ...]) -> list[tuple[str, str]]:
            if g["winner"]:
                return [(g["winner"], g["loser"])]
            a, b = pair
            return [(a, b), (b, a)]

        r1_scenarios = []
        for results in product(*(ways(g, tuple(sl["team"] for sl in g["slots"])) for g in r1)):
            winners = self.by_seed([wl[0] for wl in results])
            losers = self.by_seed([wl[1] for wl in results])
            r1_scenarios.append({
                "semi_a": (s[8], winners[-1]),
                "semi_b": (winners[0], winners[1]),
                "toilet_semi": (losers[0], losers[1]),
                "toilet_wait": (losers[2],),
            })
        two = _fixed(r1_scenarios, self.seed_of)

        semi_a = self.game(
            "semi_a", w2, "Semifinal A",
            (two["semi_a"][0], ""), (two["semi_a"][1], "Lowest-seeded Round 1 winner"),
            "Winner 8th–9th · loser 10th–11th",
        )
        semi_b = self.game(
            "semi_b", w2, "Semifinal B",
            (two["semi_b"][0], "Round 1 winner"), (two["semi_b"][1], "Round 1 winner"),
            "Winner 8th–9th · loser 10th–11th",
        )
        toilet_semi = self.game(
            "toilet_semi", w2, "Toilet Bowl semifinal",
            (two["toilet_semi"][0], "Best-seeded Round 1 loser"),
            (two["toilet_semi"][1], "Next-best Round 1 loser"),
            "Winner 12th · loser 13th–14th",
        )
        waiting = self.note(
            "toilet_wait", w2, "Toilet Bowl bye",
            two["toilet_wait"][0], "Worst-seeded Round 1 loser",
            "Sits out Week {} and plays in the 13th place game.".format(w2),
        )

        # Week 3 ----------------------------------------------------------
        # Same again one round on: every Round 1 scenario, then every way its
        # Week 2 games could go. A decided Week 2 game has both teams fixed, so
        # its one result holds in every scenario.
        w2_games = {"semi_a": semi_a, "semi_b": semi_b, "toilet_semi": toilet_semi}
        w3_scenarios = []
        for sc in r1_scenarios:
            for results in product(*(ways(w2_games[k], sc[k]) for k in w2_games)):
                (wa, la), (wb, lb), (wt, lt) = results
                w3_scenarios.append({
                    "eighth": (wa, wb),
                    "tenth": (la, lb),
                    "toilet_final": (lt, sc["toilet_wait"][0]),
                    "safe12": (wt,),
                })
        three = _fixed(w3_scenarios, self.seed_of)

        eighth = self.game(
            "eighth", w3, "8th place game",
            (three["eighth"][0], "Winner of Semifinal A"), (three["eighth"][1], "Winner of Semifinal B"),
            "8th or 9th",
        )
        tenth = self.game(
            "tenth", w3, "10th place game",
            (three["tenth"][0], "Loser of Semifinal A"), (three["tenth"][1], "Loser of Semifinal B"),
            "10th or 11th",
        )
        toilet_final = self.game(
            "toilet_final", w3, "13th place game",
            (three["toilet_final"][0], "Loser of the Toilet Bowl semifinal"),
            (three["toilet_final"][1], "Worst-seeded Round 1 loser"),
            "13th or 14th (Toilet Bowl final)",
        )
        safe = self.note(
            "safe12", w3, "12th place",
            three["safe12"][0], "Winner of the Toilet Bowl semifinal",
            "Won the Toilet Bowl semifinal. Safe in 12th, nothing left to play for.",
        )

        def w(g: dict[str, Any]) -> str | None:
            return g["winner"]

        def l(g: dict[str, Any]) -> str | None:
            return g["loser"]

        placements = {
            8: w(eighth), 9: l(eighth),
            10: w(tenth), 11: l(tenth),
            12: w(toilet_semi),
            13: w(toilet_final), 14: l(toilet_final),
        }

        return {
            "weeks": [
                {"week": w1, "status": self.status.get(w1, UPCOMING), "lanes": [
                    {"id": "round1", "title": "Round 1", "cards": [bye, *r1]},
                ]},
                {"week": w2, "status": self.status.get(w2, UPCOMING), "lanes": [
                    {"id": "up", "title": "Climbing", "cards": [semi_a, semi_b]},
                    {"id": "toilet", "title": "Toilet Bowl", "cards": [toilet_semi, waiting]},
                ]},
                {"week": w3, "status": self.status.get(w3, UPCOMING), "lanes": [
                    {"id": "up", "title": "Climbing", "cards": [eighth, tenth]},
                    {"id": "toilet", "title": "Toilet Bowl", "cards": [safe, toilet_final]},
                ]},
            ],
            "placements": [{"place": p, "team": t} for p, t in placements.items()],
        }


def resolve(
    seeds: dict[int, str],
    points: dict[int, dict[str, dict[str, float | None]]],
    status: dict[int, str],
    weeks: list[int],
) -> dict[str, Any]:
    """Lay out every game for the three weeks.

    seeds:  seed number (8-14) -> team key
    points: week -> team key -> {"pts", "proj", "orig_proj"} (floats or None)
    status: week -> "final" | "live" | "upcoming"
    weeks:  the three fantasy weeks, in order
    """
    missing = sorted(set(range(8, 15)) - set(seeds))
    if missing:
        raise ValueError(f"seeds 8-14 required; missing {missing}")
    if len(weeks) != 3:
        raise ValueError("the bracket runs exactly three weeks")
    return _Bracket(seeds, points, status, weeks).resolve()
