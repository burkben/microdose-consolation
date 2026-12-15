"""Run with:  python3 -m pytest tests   (or: python3 tests/test_bracket.py)"""

from __future__ import annotations

import json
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


def write_fixtures(folder: Path, current_week: int, scores: dict[int, dict[int, float]]):
    settings = {"fantasy_content": {"league": [
        {"league_key": LK, "name": "Monday Night Microdose", "current_week": current_week,
         "start_week": "1", "end_week": "17", "end_date": "2027-01-04", "is_finished": 0},
        {"settings": [{"playoff_start_week": "15", "num_playoff_teams": "7"}]},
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
        payload = teams_payload(lambda tid: [{
            "team_stats": {"coverage_type": "week", "week": str(week), "stats": []},
            "team_points": {"coverage_type": "week", "week": str(week), "total": str(by_tid.get(tid, 0))},
        }])
        (folder / f"week_{week}.json").write_text(json.dumps(payload))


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
    assert team["logo"] == "https://example.test/2.png"
    r1c = card(data, 15, "r1c")
    assert r1c["slots"][0]["pts"] == 100.25
    assert seed_of(r1c["winner"]) == 11
    semi_a = card(data, 16, "semi_a")
    assert [s["seed"] for s in semi_a["slots"]] == [8, 11]
    assert seed_of(semi_a["leader"]) == 11
    assert data["league"]["focus_week"] == 16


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
