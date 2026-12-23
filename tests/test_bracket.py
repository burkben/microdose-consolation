"""Run with:  python3 -m pytest tests   (or: python3 tests/test_bracket.py)"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import bracket  # noqa: E402
import update  # noqa: E402

LK = "470.l.45533"
SEED_TEAM_IDS = {8: 10, 9: 5, 10: 11, 11: 2, 12: 3, 13: 13, 14: 4}
SEEDS = {s: f"{LK}.t.{tid}" for s, tid in SEED_TEAM_IDS.items()}
WEEKS = [15, 16, 17]


def pts(week_scores: dict[int, float]) -> dict[str, dict[str, float]]:
    """{seed: points} -> {team_key: {"pts": points}}"""
    return {SEEDS[s]: {"pts": p, "proj": None} for s, p in week_scores.items()}


def card(layout, week, cid):
    for wk in layout["weeks"]:
        if wk["week"] == week:
            for lane in wk["lanes"]:
                for c in lane["cards"]:
                    if c["id"] == cid:
                        return c
    raise KeyError(cid)


def seed_of(team):
    return {v: k for k, v in SEEDS.items()}[team]


# ------------------------------------------------------------------ bracket


def test_nothing_played_shows_placeholders():
    layout = bracket.resolve(SEEDS, {}, {15: "upcoming", 16: "upcoming", 17: "upcoming"}, WEEKS)
    r1 = card(layout, 15, "r1a")
    assert [s["seed"] for s in r1["slots"]] == [9, 14]
    semi_a = card(layout, 16, "semi_a")
    assert semi_a["slots"][0]["seed"] == 8
    assert semi_a["slots"][1]["placeholder"] == "Lowest-seeded Round 1 winner"
    assert all(p["team"] is None for p in layout["placements"])


def test_favorites_win_everything():
    points = {
        15: pts({9: 120, 14: 80, 10: 110, 13: 90, 11: 100, 12: 95, 8: 0}),
        16: pts({8: 130, 11: 100, 9: 120, 10: 110, 12: 105, 13: 90, 14: 0}),
        17: pts({8: 125, 9: 115, 11: 100, 10: 90, 13: 95, 14: 70, 12: 0}),
    }
    status = {15: "final", 16: "final", 17: "final"}
    layout = bracket.resolve(SEEDS, points, status, WEEKS)

    # Reseeding: 8 plays the lowest-seeded winner (11); 9 plays 10.
    assert [s["seed"] for s in card(layout, 16, "semi_a")["slots"]] == [8, 11]
    assert [s["seed"] for s in card(layout, 16, "semi_b")["slots"]] == [9, 10]
    # Toilet: two best-seeded losers (12, 13) play; 14 waits.
    assert [s["seed"] for s in card(layout, 16, "toilet_semi")["slots"]] == [12, 13]
    assert card(layout, 16, "toilet_wait")["slot"]["seed"] == 14

    places = {p["place"]: seed_of(p["team"]) for p in layout["placements"]}
    assert places == {8: 8, 9: 9, 10: 11, 11: 10, 12: 12, 13: 13, 14: 14}


def test_upsets_reseed_and_toilet_order():
    # 14 beats 9, 13 beats 10, 11 beats 12.
    points = {15: pts({9: 80, 14: 120, 10: 90, 13: 110, 11: 100, 12: 95})}
    status = {15: "final", 16: "upcoming", 17: "upcoming"}
    layout = bracket.resolve(SEEDS, points, status, WEEKS)

    # Winners 11, 13, 14 -> 8 plays 14; 11 plays 13.
    assert [s["seed"] for s in card(layout, 16, "semi_a")["slots"]] == [8, 14]
    assert [s["seed"] for s in card(layout, 16, "semi_b")["slots"]] == [11, 13]
    # Losers 9, 10, 12 -> 9 v 10 in the toilet semi; 12 waits in the final.
    assert [s["seed"] for s in card(layout, 16, "toilet_semi")["slots"]] == [9, 10]
    assert card(layout, 16, "toilet_wait")["slot"]["seed"] == 12
    assert card(layout, 17, "toilet_final")["slots"][1]["seed"] == 12


def test_tie_goes_to_higher_seed():
    points = {15: pts({9: 100, 14: 100, 10: 1, 13: 0, 11: 1, 12: 0})}
    layout = bracket.resolve(SEEDS, points, {15: "final", 16: "upcoming", 17: "upcoming"}, WEEKS)
    assert seed_of(card(layout, 15, "r1a")["winner"]) == 9


def test_live_week_has_leader_but_no_winner():
    points = {15: pts({9: 40.5, 14: 61.2, 10: 0, 13: 0, 11: 0, 12: 0})}
    layout = bracket.resolve(SEEDS, points, {15: "live", 16: "upcoming", 17: "upcoming"}, WEEKS)
    game = card(layout, 15, "r1a")
    assert game["winner"] is None
    assert seed_of(game["leader"]) == 14
    assert card(layout, 15, "r1b")["leader"] is None  # tied at zero


LIVE = {15: "live", 16: "upcoming", 17: "upcoming"}


def done_pts(scores: dict[int, float], done: set[int]) -> dict[str, dict]:
    return {SEEDS[s]: {"pts": p, "proj": 100.0, "orig_proj": 100.0, "done": s in done}
            for s, p in scores.items()}


def slot_seeds(c):
    sl = c["slots"] if c["type"] == "game" else [c["slot"]]
    return [seed_of(x["team"]) if x["team"] else None for x in sl]


def test_game_is_decided_once_every_starter_on_both_teams_has_played():
    points = {15: done_pts({9: 96.44, 14: 86.24, 10: 60.1, 13: 83.9, 11: 95.6, 12: 99.3}, done={9, 14, 10})}
    layout = bracket.resolve(SEEDS, points, LIVE, WEEKS)
    r1a, r1b = card(layout, 15, "r1a"), card(layout, 15, "r1b")
    assert seed_of(r1a["winner"]) == 9 and seed_of(r1a["loser"]) == 14
    assert r1a["decided"] and r1a["decided_early"] and r1a["leader"] is None
    assert r1b["winner"] is None and seed_of(r1b["leader"]) == 13   # 13 isn't done yet
    assert all(p["team"] is None for p in layout["placements"])


def test_a_decided_team_moves_on_once_its_next_spot_is_certain():
    # 2 v 7 is done (2 wins); the other two games are still open.
    points = {15: done_pts({9: 96.44, 14: 86.24, 10: 60.1, 13: 83.9, 11: 95.6, 12: 99.3}, done={9, 14})}
    layout = bracket.resolve(SEEDS, points, LIVE, WEEKS)
    # The 2 seed can never be the lowest-seeded winner, so it's in Semifinal B;
    # the 7 seed is always the worst-seeded loser, so it has the Toilet Bowl bye.
    assert slot_seeds(card(layout, 16, "semi_b")) == [9, None]
    assert slot_seeds(card(layout, 16, "semi_a")) == [8, None]
    assert slot_seeds(card(layout, 16, "toilet_wait")) == [14]
    assert slot_seeds(card(layout, 16, "toilet_semi")) == [None, None]
    assert slot_seeds(card(layout, 17, "toilet_final")) == [None, 14]


def test_an_upset_sends_the_7_seed_straight_to_the_1_seed():
    points = {15: done_pts({9: 70.0, 14: 90.0}, done={9, 14})}
    layout = bracket.resolve(SEEDS, points, LIVE, WEEKS)
    assert slot_seeds(card(layout, 16, "semi_a")) == [8, 14]     # 7 is always the lowest-seeded winner
    assert slot_seeds(card(layout, 16, "toilet_semi")) == [9, None]  # 2 is always the best-seeded loser


def test_nothing_moves_early_when_it_depends_on_other_games():
    points = {15: done_pts({10: 60.0, 13: 80.0}, done={10, 13})}    # 6 seed beats 3
    layout = bracket.resolve(SEEDS, points, LIVE, WEEKS)
    assert card(layout, 15, "r1b")["winner"] == SEEDS[13]
    # 6 might be the lowest-seeded winner (Semifinal A) or not (if 7 wins): no spot is certain.
    assert slot_seeds(card(layout, 16, "semi_a")) == [8, None]
    assert slot_seeds(card(layout, 16, "semi_b")) == [None, None]


def test_early_placement_matches_the_full_result_once_everything_is_in():
    scores = {9: 104.2, 14: 118.6, 10: 98.1, 13: 87.4, 11: 92.0, 12: 101.3}
    final = bracket.resolve(SEEDS, {15: pts(scores)}, {15: "final", 16: "upcoming", 17: "upcoming"}, WEEKS)
    early = bracket.resolve(SEEDS, {15: done_pts(scores, done=set(scores))}, LIVE, WEEKS)
    for cid in ("semi_a", "semi_b", "toilet_semi", "toilet_wait"):
        assert slot_seeds(card(early, 16, cid)) == slot_seeds(card(final, 16, cid)), cid


def test_teams_are_done_only_when_every_starter_has_played():
    post, live, bye = {"state": "post"}, {"state": "in"}, {"state": "bye"}
    rosters = {
        "a": [{"slot": "QB", "nfl": "Buf", "game": post}, {"slot": "WR", "nfl": "Ari", "game": bye},
              {"slot": "WR", "nfl": None}, {"slot": "BN", "nfl": "KC", "game": live}],
        "b": [{"slot": "QB", "nfl": "Buf", "game": post}, {"slot": "RB", "nfl": "KC", "game": live}],
        "c": [{"slot": "QB", "nfl": "Buf"}],     # no game info: can't say
    }
    points = {"a": {}, "b": {}, "c": {}, "d": {}}
    update.add_done(points, rosters)
    assert [points[k]["done"] for k in "abcd"] == [True, False, False, False]
    summary = update.nfl_summary({"BUF": {"state": "post"}, "KC": {"state": "pre", "kickoff": "2026-12-22T01:15Z"},
                                  "NE": {"state": "pre", "kickoff": "2026-12-22T01:15Z"}})
    assert summary == {"in_progress": False, "next_kickoff": "2026-12-22T01:15Z", "all_done": False}


def test_week_status():
    ws = bracket.week_status
    assert ws(15, current_week=16, finished=False) == "final"
    assert ws(16, current_week=16, finished=False, has_points=False) == "upcoming"
    assert ws(16, current_week=16, finished=False, has_points=True) == "live"
    assert ws(17, current_week=16, finished=False) == "upcoming"
    assert ws(17, current_week=17, finished=False, end_week=17, end_date="2027-01-04", today="2027-01-05", has_points=True) == "final"
    assert ws(17, current_week=17, finished=True) == "final"


# ------------------------------------------------------- Yahoo response shapes
#
# Built to match the Fantasy API's JSON format: collections as {"0": ..., "count": n},
# a team as [[meta dicts and empty lists], {points}, {standings}].

NAMES = {
    1: ("cleveland steamers", "Manager 1"), 2: ("Double Brown Still Down", "Manager 2"),
    3: ("Lookattheezfnguyz", "Manager 3"), 4: ("Allen Wrenches", "Manager 4"),
    5: ("Achane Smokin’", "Manager 5"), 10: ("THE FORSAKEN AERIALISTS", "Manager 10"),
    11: ("St. Brown Eye", "Manager 11"), 13: ("Jed York's Trailer Park", "Manager 13"),
}


def team_meta(tid):
    name, nick = NAMES.get(tid, (f"Team {tid}", f"M{tid}"))
    return [
        {"team_key": f"{LK}.t.{tid}"}, {"team_id": str(tid)}, {"name": name}, [],
        {"url": f"https://football.fantasysports.yahoo.com/f1/45533/{tid}"},
        {"team_logos": [{"team_logo": {"size": "large", "url": f"https://example.test/{tid}.png"}}]},
        [], {"waiver_priority": 1}, [],
        {"managers": [{"manager": {"manager_id": str(tid), "nickname": nick}}]},
    ]


def teams_payload(extra=lambda tid: []):
    tids = list(NAMES)
    teams = {str(i): {"team": [team_meta(tid), *extra(tid)]} for i, tid in enumerate(tids)}
    teams["count"] = len(tids)
    return {"fantasy_content": {"league": [{"league_key": LK, "name": "Monday Night Microdose"}, {"teams": teams}]}}


LINEUP = ["QB", "WR", "WR", "RB", "RB", "TE", "W/R/T", "K", "DEF", "BN", "BN", "BN", "BN", "BN", "IR"]
_FIRST = ["Ace", "Bo", "Cal", "Dex", "Eli", "Fitz", "Gus", "Hank", "Ike", "Jax", "Kip", "Lou", "Moe", "Ned", "Otis"]
_LAST = ["Sandoval", "Pruitt", "Okafor", "Lindqvist", "Hargrove", "Delacroix", "Abernathy", "Mbeki",
         "Castellano", "Whitlock", "Nakamura", "Brannigan", "Fairweather", "Quinto", "Ruckel"]
_NFL = ["Hou", "SF", "KC", "Car", "Ten", "Jax", "Buf", "Det", "Min", "Phi", "Sea", "Atl", "Chi", "LAR", "Cle"]


def _wiggle(*parts) -> float:
    """Deterministic 0.5-1.5 multiplier, so fake numbers vary without randomness."""
    h = 0
    for ch in repr(parts):
        h = (h * 31 + ord(ch)) % 1_000_003
    return 0.5 + (h % 1000) / 1000


def _split(total: float, weights: list[float]) -> list[float]:
    s = sum(weights)
    parts = [round(total * w / s, 2) for w in weights]
    parts[-1] = round(total - sum(parts[:-1]), 2)    # make them add up exactly
    return parts


def fake_roster(tid: int, week: int, total: float, proj: float | None) -> dict:
    """A Yahoo-shaped team/{key}/roster;week=N/players/stats response.
    Starters' points add up to `total` and their projections to `proj`."""
    starters = [i for i, slot in enumerate(LINEUP) if slot not in ("BN", "IR")]
    pts = dict(zip(starters, _split(total, [_wiggle(tid, week, i, "pts") for i in starters])))
    prj = dict(zip(starters, _split(proj, [_wiggle(tid, week, i, proj) for i in starters]))) if proj else {}
    players = {}
    for i, slot in enumerate(LINEUP):
        pos = {"W/R/T": "WR", "BN": ["RB", "WR", "QB", "TE", "WR"][i % 5], "IR": "RB"}.get(slot, slot)
        name = f"{_FIRST[(tid + i) % 15]} {_LAST[(tid * 3 + i) % 15]}" if pos != "DEF" else f"Team {tid} Defense"
        meta = [{"player_key": f"461.p.{tid * 100 + i}"}, {"player_id": str(tid * 100 + i)},
                {"name": {"full": name}}, {"editorial_team_abbr": _NFL[(tid + i) % 15]},
                {"display_position": pos}, {"position_type": "O"}]
        status = {3: "Q", 11: "O", 14: "IR"}.get(i)
        if status:
            meta.insert(3, {"status": status})
        bench_pts = round(_wiggle(tid, week, i) * 8, 2) if slot in ("BN", "IR") and slot != "IR" else 0.0
        player = [meta,
                  {"selected_position": [{"coverage_type": "week", "week": str(week)}, {"position": slot}, {"is_flex": 0}]},
                  {"player_stats": {"coverage_type": "week", "week": str(week), "stats": []},
                   "player_points": {"coverage_type": "week", "week": str(week), "total": str(pts.get(i, bench_pts))}}]
        if proj:
            player[2]["player_projected_points"] = {"coverage_type": "week", "week": str(week),
                                                    "total": str(prj.get(i, round(_wiggle(tid, i) * 7, 2)))}
        players[str(i)] = {"player": player}
    players["count"] = len(LINEUP)
    return {"fantasy_content": {"team": [team_meta(tid), {"roster": {
        "coverage_type": "week", "week": str(week), "is_editable": 0, "0": {"players": players}}}]}}


def write_fixtures(folder: Path, current_week: int, scores: dict[int, dict[int, float]], lock_eliminated: bool = False,
                   proj: dict[int, dict[int, float]] | None = None, rosters: bool = True):
    """Fake Yahoo responses. proj: week -> team id -> team projection. rosters: also write lineups."""
    settings = {"fantasy_content": {"league": [
        {"league_key": LK, "name": "Monday Night Microdose", "current_week": current_week,
         "start_week": "1", "end_week": "17", "end_date": "2027-01-04", "is_finished": 0},
        {"settings": [{"playoff_start_week": "15", "num_playoff_teams": "7",
                       "uses_lock_eliminated_teams": 1 if lock_eliminated else 0}]},
    ]}}
    (folder / "settings.json").write_text(json.dumps(settings))
    (folder / "teams.json").write_text(json.dumps(teams_payload()))
    records = {10: (6, 8), 5: (6, 8), 11: (6, 8), 2: (6, 8), 3: (4, 10), 13: (4, 10), 4: (3, 11), 1: (7, 7)}
    standings = teams_payload(lambda tid: [
        {"team_points": {"coverage_type": "season", "total": "1500.5"}},
        {"team_standings": {"rank": 0, "outcome_totals": {"wins": records[tid][0], "losses": records[tid][1], "ties": 0, "percentage": ".4"}, "points_for": "1500.50"}},
    ])
    (folder / "standings.json").write_text(json.dumps({"fantasy_content": {"league": [
        standings["fantasy_content"]["league"][0], {"standings": [standings["fantasy_content"]["league"][1]]},
    ]}}))
    for week in range(15, current_week + 1):
        by_tid = scores.get(week, {})
        proj_tid = (proj or {}).get(week, {})

        def week_extra(tid):
            extra = {
                "team_stats": {"coverage_type": "week", "week": str(week), "stats": []},
                "team_points": {"coverage_type": "week", "week": str(week), "total": str(by_tid.get(tid, 0))},
            }
            if tid in proj_tid:
                extra["team_projected_points"] = {"coverage_type": "week", "week": str(week), "total": str(proj_tid[tid])}
            return [extra]

        (folder / f"week_{week}.json").write_text(json.dumps(teams_payload(week_extra)))
        if rosters:
            for tid in SEED_TEAM_IDS.values():
                roster = fake_roster(tid, week, by_tid.get(tid, 0), proj_tid.get(tid))
                (folder / f"roster_{week}_team_{tid}.json").write_text(json.dumps(roster))


def test_end_to_end_from_yahoo_shapes():
    tid = SEED_TEAM_IDS
    scores = {
        15: {tid[9]: 120.4, tid[14]: 80.1, tid[10]: 110, tid[13]: 90, tid[11]: 100.25, tid[12]: 95},
        16: {tid[8]: 30.5, tid[11]: 44.0, tid[12]: 12.0, tid[13]: 20.0},
    }
    config = json.loads((ROOT / "bracket.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=16, scores=scores)
        data = update.build(update.Fixtures(folder), config, today="2026-12-27")
        shown = update.build(update.Fixtures(folder), {**config, "show_managers": True}, today="2026-12-27")

    assert shown["teams"][SEEDS[11]]["manager"] == "Manager 2"

    assert [w["status"] for w in data["weeks"]] == ["final", "live", "upcoming"]
    team = data["teams"][SEEDS[11]]
    assert team["name"] == "Double Brown Still Down"
    assert team["manager"] is None  # bracket.json hides manager names
    assert team["record"] == "6-8"
    assert team["logo"] == "https://example.test/2.png"  # bracket.json has show_logos on
    assert team["url"] is None                           # and team links off
    r1c = card(data, 15, "r1c")
    assert r1c["slots"][0]["pts"] == 100.25
    assert seed_of(r1c["winner"]) == 11
    semi_a = card(data, 16, "semi_a")
    assert [s["seed"] for s in semi_a["slots"]] == [8, 11]
    assert seed_of(semi_a["leader"]) == 11
    assert data["league"]["focus_week"] == 16


# ------------------------------------------------- missing or zero scores (item 1)


def test_finished_week_with_all_zeros_is_not_decided():
    points = {15: pts({9: 0, 14: 0, 10: 0, 13: 0, 11: 0, 12: 0})}
    layout = bracket.resolve(SEEDS, points, {15: "final", 16: "upcoming", 17: "upcoming"}, WEEKS)
    for gid in ("r1a", "r1b", "r1c"):
        g = card(layout, 15, gid)
        assert g["winner"] is None and g["unresolved"] is True
    # Nothing downstream gets filled in from bad data.
    assert card(layout, 16, "semi_a")["slots"][1]["team"] is None
    assert card(layout, 16, "toilet_semi")["slots"][0]["team"] is None


def test_finished_game_missing_one_score_is_not_decided():
    points = {15: pts({9: 100, 10: 90, 13: 80, 11: 70, 12: 60})}
    points[15][SEEDS[14]] = {"pts": None, "proj": None}
    layout = bracket.resolve(SEEDS, points, {15: "final", 16: "upcoming", 17: "upcoming"}, WEEKS)
    assert card(layout, 15, "r1a")["unresolved"] is True
    assert seed_of(card(layout, 15, "r1b")["winner"]) == 10  # other games still decided


def test_one_team_scoring_zero_is_still_a_result():
    points = {15: pts({9: 0, 14: 45.5, 10: 1, 13: 0, 11: 1, 12: 0})}
    layout = bracket.resolve(SEEDS, points, {15: "final", 16: "upcoming", 17: "upcoming"}, WEEKS)
    assert seed_of(card(layout, 15, "r1a")["winner"]) == 14


# ------------------------------------------------- weekly-points fallbacks (item 2)


def _config():
    return json.loads((ROOT / "bracket.json").read_text())


def _week_file(folder, week, by_tid, coverage="week", week_label=None):
    payload = teams_payload(lambda tid: [{
        "team_points": {"coverage_type": coverage, "week": str(week_label or week), "total": str(by_tid.get(tid, 0))},
    }])
    return payload


R1 = {SEED_TEAM_IDS[9]: 120.4, SEED_TEAM_IDS[14]: 80.1, SEED_TEAM_IDS[10]: 110,
      SEED_TEAM_IDS[13]: 90, SEED_TEAM_IDS[11]: 100.25, SEED_TEAM_IDS[12]: 95}


def test_finished_week_with_empty_team_totals_uses_the_starters_points():
    # Seen live: the week after, Yahoo's team stats said 0.00 for everyone but
    # the lineups still had every player's points.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=16, scores={15: R1}, proj={15: {t: 100.0 for t in SEED_TEAM_IDS.values()}})
        (folder / "week_15.json").write_text(json.dumps(_week_file(folder, 15, {})))
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-22")
    got = {seed_of(k): v["pts"] for k, v in data["points"]["15"].items()}
    assert got == {s: R1[SEED_TEAM_IDS[s]] for s in range(9, 15)} | {8: 0.0}
    assert seed_of(card(data, 15, "r1a")["winner"]) == 9
    assert not data["warnings"]


def test_falls_back_to_alt_url_when_first_is_all_zeros():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=16, scores={15: {}})          # week_15.json = zeros
        (folder / "week_15_alt.json").write_text(json.dumps(_week_file(folder, 15, R1)))
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-23")
    assert card(data, 15, "r1a")["slots"][0]["pts"] == 120.4
    assert seed_of(card(data, 15, "r1a")["winner"]) == 9


def test_rejects_season_totals_and_uses_per_team_calls():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=16, scores={})
        season = _week_file(folder, 15, {tid: 1500 for tid in NAMES}, coverage="season")
        (folder / "week_15.json").write_text(json.dumps(season))
        for seed, tid in SEED_TEAM_IDS.items():
            one = {"fantasy_content": {"team": [team_meta(tid), {
                "team_points": {"coverage_type": "week", "week": "15", "total": str(R1.get(tid, 0))}}]}}
            (folder / f"week_15_team_{tid}.json").write_text(json.dumps(one))
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-23")
    assert card(data, 15, "r1c")["slots"][0]["pts"] == 100.25
    assert seed_of(card(data, 15, "r1c")["winner"]) == 11


def test_wrong_week_in_response_is_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=16, scores={})
        (folder / "week_15.json").write_text(json.dumps(_week_file(folder, 15, R1, week_label=16)))
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-23")
    assert card(data, 15, "r1a")["unresolved"] is True
    assert any("Week 15" in w for w in data["warnings"])


def test_lock_eliminated_teams_setting_is_flagged():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=15, scores={}, lock_eliminated=True)
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-16")
    assert any("Lock Eliminated Teams" in w for w in data["warnings"])


# --------------------------------------------------------- record and replay (item 3)


def test_record_then_replay_gives_same_result():
    with tempfile.TemporaryDirectory() as tmp:
        src, rec = Path(tmp) / "src", Path(tmp) / "rec"
        src.mkdir()
        write_fixtures(src, current_week=16, scores={15: R1})
        live = update.build(update.Recorder(update.Fixtures(src), rec), _config(), today="2026-12-23")
        replay = update.build(update.Fixtures(rec), _config(), today="2026-12-23")
        assert (rec / "settings.json").exists() and (rec / "week_15.json").exists()
    strip = lambda d: {k: v for k, v in d.items() if k != "updated_at"}
    assert strip(live) == strip(replay)


# ----------------------------------------------------- finished weeks are frozen


def test_finished_week_is_frozen_and_not_reread():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=16, scores={15: R1, 16: {SEED_TEAM_IDS[8]: 20.0}})
        first = update.build(update.Fixtures(folder), _config(), today="2026-12-23")
        assert first["frozen_weeks"] == []
        # Yahoo's Week 15 numbers change afterwards (in the 11 v 12 game, 12 would now win).
        changed = dict(R1); changed[SEED_TEAM_IDS[12]] = 150.0
        write_fixtures(folder, current_week=16, scores={15: changed, 16: {SEED_TEAM_IDS[8]: 35.0}})
        second = update.build(update.Fixtures(folder), _config(), today="2026-12-23", previous=first)
        forced = update.build(update.Fixtures(folder), _config(), today="2026-12-23",
                              previous=first, refresh_all=True)
    assert second["frozen_weeks"] == [15]
    assert seed_of(card(second, 15, "r1c")["winner"]) == 11        # Week 15 unchanged
    assert card(second, 16, "semi_a")["slots"][0]["pts"] == 35.0   # current week still updates
    assert seed_of(card(forced, 15, "r1c")["winner"]) == 12        # escape hatch re-reads


def test_live_or_undecided_weeks_are_not_frozen():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=15, scores={15: R1})
        live = update.build(update.Fixtures(folder), _config(), today="2026-12-18")
        write_fixtures(folder, current_week=16, scores={15: {}})      # final, but all zeros
        zeros = update.build(update.Fixtures(folder), _config(), today="2026-12-23", previous=live)
        write_fixtures(folder, current_week=16, scores={15: R1})
        later = update.build(update.Fixtures(folder), _config(), today="2026-12-23", previous=zeros)
    assert zeros["frozen_weeks"] == []   # Week 15 was live in the previous run
    assert later["frozen_weeks"] == []   # previous run had Week 15 undecided
    assert seed_of(card(later, 15, "r1a")["winner"]) == 9


def test_future_weeks_are_never_requested():
    asked = []

    class Spy(update.Fixtures):
        def get(self, kind, path):
            asked.append(kind)
            return super().get(kind, path)

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=15, scores={15: R1})
        update.build(Spy(folder), _config(), today="2026-12-18")
    assert not any(k.startswith(("week_16", "week_17")) for k in asked)


# ------------------------------------------------- bracket seeds, lineups, projections


def test_page_seeds_run_1_to_7_and_games_say_what_places_are_at_stake():
    layout = bracket.resolve(SEEDS, {}, {15: "upcoming", 16: "upcoming", 17: "upcoming"}, WEEKS)
    r1a = card(layout, 15, "r1a")
    assert r1a["title"] == "2 v 7" and [s["bseed"] for s in r1a["slots"]] == [2, 7]
    assert card(layout, 15, "bye8")["slot"]["bseed"] == 1
    assert card(layout, 17, "toilet_final")["title"] == "13th place game"
    assert all(c.get("places") for wk in layout["weeks"] for lane in wk["lanes"]
               for c in lane["cards"] if c["type"] == "game")


def test_lineups_come_through_in_yahoo_order_with_injury_tags():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=15, scores={15: R1}, proj={15: {t: 100.0 for t in SEED_TEAM_IDS.values()}})
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-18")
    players = data["rosters"]["15"][SEEDS[9]]
    assert [p["slot"] for p in players] == LINEUP
    assert players[3]["status"] == "Q" and players[0]["status"] is None
    assert update.starters_total(players, "pts") == R1[SEED_TEAM_IDS[9]]   # starters add up to the team score
    assert not any("player_key" in p for p in players)


def test_players_carry_their_nfl_game_state():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=15, scores={15: R1}, proj={15: {t: 100.0 for t in SEED_TEAM_IDS.values()}})
        asked = []
        games = {"HOU": {"state": "post", "opp": "SF", "score": 24, "opp_score": 17},
                 "SF": {"state": "in", "opp": "HOU", "clock": "Q2 4:55"}, "KC": {"state": "pre", "opp": "CAR"}}
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-18",
                            games=lambda season, week: asked.append((season, week)) or games)
        plain = update.build(update.Fixtures(folder), _config(), today="2026-12-18")
    assert asked == [(2026, 15)]          # only the week being read, never future weeks
    players = [p for team in data["rosters"]["15"].values() for p in team]
    want = lambda p: games.get(p["nfl"].upper(), {"state": "bye"})
    assert all(p["game"] == want(p) for p in players)
    assert {p["game"]["state"] for p in players} >= {"post", "in", "pre", "bye"}
    assert not any("game" in p for team in plain["rosters"]["15"].values() for p in team)
    assert update.NFL_ABBR.get("WAS") == "WSH"


def test_original_projection_locks_when_the_week_kicks_off():
    tids = list(SEED_TEAM_IDS.values())
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=15, scores={}, proj={15: {t: 100.0 for t in tids}})
        tuesday = update.build(update.Fixtures(folder), _config(), today="2026-12-15")
        write_fixtures(folder, current_week=15, scores={}, proj={15: {t: 104.0 for t in tids}})
        wednesday = update.build(update.Fixtures(folder), _config(), today="2026-12-16", previous=tuesday)
        write_fixtures(folder, current_week=15, scores={15: R1}, proj={15: {t: 90.0 for t in tids}})
        sunday = update.build(update.Fixtures(folder), _config(), today="2026-12-20", previous=wednesday)
    row = lambda d: d["points"]["15"][SEEDS[9]]
    assert row(tuesday)["orig_proj"] == 100.0
    assert row(wednesday)["orig_proj"] == 104.0          # lineup changes before kickoff still count
    assert row(sunday) == {"pts": R1[SEED_TEAM_IDS[9]], "proj": 90.0, "orig_proj": 104.0}
    qb = lambda d: d["rosters"]["15"][SEEDS[9]][0]
    assert qb(sunday)["orig_proj"] == qb(wednesday)["proj"] != qb(sunday)["proj"]
    slot = card(sunday, 15, "r1a")["slots"][0]
    assert (slot["proj"], slot["orig_proj"]) == (90.0, 104.0)


def test_team_projection_falls_back_to_the_starters():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=15, scores={}, proj={15: {SEED_TEAM_IDS[9]: 88.8}})
        week = json.loads((folder / "week_15.json").read_text())
        for t in items_of(week):                        # drop the team-level projection Yahoo might not send
            t["team"][1].pop("team_projected_points", None)
        (folder / "week_15.json").write_text(json.dumps(week))
        data = update.build(update.Fixtures(folder), _config(), today="2026-12-15")
    assert data["points"]["15"][SEEDS[9]]["proj"] == 88.8
    assert data["points"]["15"][SEEDS[10]]["proj"] is None   # no player projections either


def items_of(payload):
    teams = payload["fantasy_content"]["league"][1]["teams"]
    return [v for k, v in teams.items() if k != "count"]


def test_frozen_week_keeps_its_lineups_without_asking_yahoo():
    first = _published()
    asked = []

    class Spy(update.Fixtures):
        def get(self, kind, path):
            asked.append(kind)
            return super().get(kind, path)

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=16, scores={15: R1})
        second = update.build(Spy(folder), _config(), today="2026-12-23", previous=first)
    assert not any(k.startswith("roster_15") for k in asked)
    assert second["rosters"]["15"][SEEDS[9]] == first["rosters"]["15"]["seed9"]


# ------------------------------------------------------------ privacy of the published file


def _published(current_week=16, scores=None, config_extra=None, previous=None):
    """What the Action would write: build, then rename ids the way main() does."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write_fixtures(folder, current_week=current_week, scores=scores or {15: R1})
        cfg = {**_config(), **(config_extra or {})}
        data = update.build(update.Fixtures(folder), cfg, today="2026-12-23", previous=previous)
    ids = {k: f"seed{v['seed']}" for k, v in data["teams"].items()}
    return update.rename_keys(data, ids)


def test_published_file_has_no_yahoo_ids():
    text = json.dumps(_published(config_extra={"show_logos": False}))
    assert "45533" not in text and ".l." not in text and ".t." not in text and ".p." not in text
    assert "example.test" not in text
    assert '"manager": null' in text           # managers hidden by default


def test_logo_setting_is_all_none_or_a_list_of_seeds():
    off = _published(config_extra={"show_logos": False})
    on = _published(config_extra={"show_logos": True})
    some = _published(config_extra={"show_logos": [9, 11]})
    assert not any(t["logo"] for t in off["teams"].values())
    assert all(t["logo"] for t in on["teams"].values())
    assert {t["seed"] for t in some["teams"].values() if t["logo"]} == {9, 11}


def test_team_links_are_off_by_default_and_only_point_at_yahoo():
    assert not any(t["url"] for t in _published()["teams"].values())
    linked = _published(config_extra={"link_teams": True})
    urls = [t["url"] for t in linked["teams"].values()]
    assert all(u.startswith("https://football.fantasysports.yahoo.com/f1/") for u in urls)
    assert update.team_url("https://evil.example/x", LK, f"{LK}.t.5") == \
        "https://football.fantasysports.yahoo.com/f1/45533/5"   # a non-Yahoo url is never used


def test_warnings_do_not_leak_league_or_team_ids():
    update.warn(f"{LK}.t.5 missing from the response; 404 on league/{LK}/settings")
    assert all(".l." not in w for w in update.WARNINGS)
    assert "team 5" in update.WARNINGS[-1]


def test_freeze_works_from_the_published_file():
    first = _published()                               # renamed, as on the live site
    assert first["frozen_weeks"] == []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        changed = dict(R1); changed[SEED_TEAM_IDS[12]] = 150.0
        write_fixtures(folder, current_week=16, scores={15: changed})
        second = update.build(update.Fixtures(folder), _config(), today="2026-12-23", previous=first)
    assert second["frozen_weeks"] == [15]
    assert seed_of(card(second, 15, "r1c")["winner"]) == 11


def test_page_asks_search_engines_to_skip_it():
    html = (ROOT / "site" / "index.html").read_text()
    assert 'name="robots" content="noindex' in html


def test_workflow_copies_match_and_never_poll_faster_than_github_allows():
    a = (ROOT / "workflow" / "update.yml").read_text()
    assert a == (ROOT / ".github" / "workflows" / "update.yml").read_text()
    crons = re.findall(r'cron:\s*"([^"]+)"', a)
    assert len(crons) == 4
    for expr in crons:
        minute = expr.split()[0]
        assert not minute.startswith("*/") or int(minute[2:]) >= 5, expr


def test_animations_can_be_previewed_and_switched_off():
    for page, previews in (("index.html", ['"finale"']), ("matchup.html", ['"intro"', '"lead"'])):
        html = (ROOT / "site" / page).read_text()
        assert "prefers-reduced-motion: reduce" in html, page
        for value in previews:
            assert f"FX === {value}" in html, (page, value)
    # The title card and the takeover are tied to these bracket game ids.
    assert "eighth" in (ROOT / "site" / "matchup.html").read_text()
    assert '"eighth"' in (ROOT / "scripts" / "bracket.py").read_text()
    assert '"toilet_final"' in (ROOT / "scripts" / "bracket.py").read_text()


def test_league_logo_ships_with_the_site():
    assert (ROOT / "site" / "league-logo.jpg").stat().st_size > 1000
    assert 'src="league-logo.jpg"' in (ROOT / "site" / "index.html").read_text()


if __name__ == "__main__":
    failures = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok    {name}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL  {name}: {exc!r}")
    sys.exit(1 if failures else 0)
