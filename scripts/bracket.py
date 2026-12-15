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
"""

from __future__ import annotations

from typing import Any

FINAL = "final"
LIVE = "live"
UPCOMING = "upcoming"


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
            return {"team": None, "seed": None, "placeholder": placeholder, "pts": None, "proj": None}
        week_pts = self.points.get(week, {}).get(team, {})
        return {
            "team": team,
            "seed": self.seed_of[team],
            "placeholder": None,
            "pts": week_pts.get("pts"),
            "proj": week_pts.get("proj"),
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
        stakes: str,
    ) -> dict[str, Any]:
        """Build one game. a and b are (team or None, placeholder text)."""
        status = self.status.get(week, UPCOMING)
        team_a, team_b = a[0], b[0]
        # Higher seed is always listed first once both teams are known.
        if team_a and team_b and self.seed_of[team_b] < self.seed_of[team_a]:
            a, b = b, a
            team_a, team_b = team_b, team_a
        slots = [self.slot(week, team_a, a[1]), self.slot(week, team_b, b[1])]

        winner = loser = leader = None
        unresolved = False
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
            elif status == LIVE and pa != pb:
                leader = team_a if pa > pb else team_b

        return {
            "type": "game",
            "id": gid,
            "week": week,
            "title": title,
            "status": status,
            "stakes": stakes,
            "slots": slots,
            "winner": winner,
            "loser": loser,
            "leader": leader,
            "unresolved": unresolved,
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
        r1 = [
            self.game("r1a", w1, "9 v 14", (s[9], ""), (s[14], ""), "Winner moves up. Loser drops into the Toilet Bowl."),
            self.game("r1b", w1, "10 v 13", (s[10], ""), (s[13], ""), "Winner moves up. Loser drops into the Toilet Bowl."),
            self.game("r1c", w1, "11 v 12", (s[11], ""), (s[12], ""), "Winner moves up. Loser drops into the Toilet Bowl."),
        ]
        bye = self.note("bye8", w1, "Bye", s[8], "", "The 8 seed sits out Round 1 and waits in the semifinals.")

        r1_done = all(g["winner"] for g in r1)
        winners = self.by_seed([g["winner"] for g in r1]) if r1_done else []
        losers = self.by_seed([g["loser"] for g in r1]) if r1_done else []

        # Week 2 ----------------------------------------------------------
        lowest_winner = winners[-1] if winners else None
        other_winners = winners[:-1] if winners else [None, None]
        semi_a = self.game(
            "semi_a", w2, "Semifinal A",
            (s[8], ""), (lowest_winner, "Lowest-seeded Round 1 winner"),
            "Winner plays for 8th. Loser plays for 10th.",
        )
        semi_b = self.game(
            "semi_b", w2, "Semifinal B",
            (other_winners[0], "Round 1 winner"), (other_winners[1], "Round 1 winner"),
            "Winner plays for 8th. Loser plays for 10th.",
        )
        toilet_semi = self.game(
            "toilet_semi", w2, "Toilet Bowl semifinal",
            (losers[0] if losers else None, "Best-seeded Round 1 loser"),
            (losers[1] if losers else None, "Next-best Round 1 loser"),
            "Winner is safe in 12th. Loser goes to the Toilet Bowl final.",
        )
        waiting = self.note(
            "toilet_wait", w2, "Waiting in the final",
            losers[2] if losers else None, "Worst-seeded Round 1 loser",
            "Sits out Week {} and plays in the Toilet Bowl final.".format(w2),
        )

        # Week 3 ----------------------------------------------------------
        def w(g: dict[str, Any]) -> str | None:
            return g["winner"]

        def l(g: dict[str, Any]) -> str | None:
            return g["loser"]

        eighth = self.game(
            "eighth", w3, "8th place game",
            (w(semi_a), "Winner of Semifinal A"), (w(semi_b), "Winner of Semifinal B"),
            "Winner finishes 8th, loser 9th.",
        )
        tenth = self.game(
            "tenth", w3, "10th place game",
            (l(semi_a), "Loser of Semifinal A"), (l(semi_b), "Loser of Semifinal B"),
            "Winner finishes 10th, loser 11th.",
        )
        toilet_final = self.game(
            "toilet_final", w3, "Toilet Bowl final",
            (l(toilet_semi), "Loser of the Toilet Bowl semifinal"),
            (losers[2] if losers else None, "Worst-seeded Round 1 loser"),
            "Winner finishes 13th. Loser finishes 14th.",
        )
        safe = self.note(
            "safe12", w3, "Safe",
            w(toilet_semi), "Winner of the Toilet Bowl semifinal",
            "Finishes 12th. Nothing left to play for.",
        )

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
                    {"id": "toilet", "title": "Toilet Bowl", "cards": [toilet_final, safe]},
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
    points: week -> team key -> {"pts": float | None, "proj": float | None}
    status: week -> "final" | "live" | "upcoming"
    weeks:  the three fantasy weeks, in order
    """
    missing = sorted(set(range(8, 15)) - set(seeds))
    if missing:
        raise ValueError(f"seeds 8-14 required; missing {missing}")
    if len(weeks) != 3:
        raise ValueError("the bracket runs exactly three weeks")
    return _Bracket(seeds, points, status, weeks).resolve()
