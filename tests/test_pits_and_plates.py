"""Mirrors on pressure plates and mirrors in pits (PLAN.md section 2, ruled by the user 2026-12-16).

- A mirror pushed onto a pressure plate holds it down, like a creature standing on it.
- A mirror pushed into a pit falls in and is lost: the beam passes over it and it can
  never be moved again. The pit stays a pit, and it has no room for a second mirror.
"""

from mirrorgen.beam import is_solved, trace
from mirrorgen.board import parse_ascii
from mirrorgen.geometry import Diag, Dir, label_to_pos
from mirrorgen.plancheck import PlanError, check_plan
from mirrorgen.pushing import Action, Found, cheapest_plan, legal_pushes
from mirrorgen.rounds import combat_rounds
from mirrorgen.rules import Rules
from mirrorgen.solver import find_goal_configs

c = label_to_pos


def mk(rows, pieces=None):
    return parse_ascii("\n".join(rows), pieces)


def pushes_of(board, rules=None):
    return {(a.mirror_id, a.dir_or_turn) for a in legal_pushes(board, rules)}


# ---- mirrors on plates -----------------------------------------------------------------------

# The static mirror a turns the beam south onto the target only while the plate at C4 is held.
PLATE_ROOM = [
    "@....",
    ">.a..",
    "..*..",
    ".A+..",
]
PLATE_PIECES = {
    "a": {"facing": "SE"},
    "A": {"facing": "NE"},
    "C4": {"plate": [{"rotate_mirror": "a"}]},
    "C3": {"crystals": [{"role": "target", "faces": "S"}]},
}


def test_a_mirror_can_be_pushed_onto_a_plate():
    board = mk(PLATE_ROOM, PLATE_PIECES)
    assert ("A", Dir.E) in pushes_of(board)


def test_a_mirror_on_a_plate_holds_it_down():
    board = mk(PLATE_ROOM, PLATE_PIECES)
    assert not trace(board).lit
    on_plate = board.with_mirror("A", pos=c("C4"))
    assert on_plate.pressed_plates == frozenset({"C4"})
    assert "C3" in trace(on_plate).lit
    assert is_solved(on_plate, Rules(max_players_on_plates=0))


def test_pressing_is_not_applied_twice():
    # A player-held plate and the trace's own pressing must not both turn the mirror.
    board = mk(PLATE_ROOM, PLATE_PIECES).with_mirror("A", pos=c("C4"))
    held = board.apply_plates(frozenset({"C4"}))
    assert held.mirrors["a"].facing is Diag.SW
    assert "C3" in trace(held).lit
    assert held.live().mirrors["a"].facing is Diag.SW


def test_goal_search_uses_a_mirror_when_no_player_may_hold_the_plate():
    board = mk(PLATE_ROOM, PLATE_PIECES)
    configs = find_goal_configs(board, Rules(max_players_on_plates=0))
    assert configs
    best = configs[0]
    assert best.placements["A"][0] == c("C4")
    assert best.plates_held == frozenset()  # nobody stands on it: the mirror holds it


def test_planner_pushes_the_mirror_onto_the_plate():
    board = mk(PLATE_ROOM, PLATE_PIECES)
    res = cheapest_plan(board, Rules(max_players_on_plates=0))
    assert isinstance(res, Found), res
    assert [(a.kind, a.mirror_id, a.dir_or_turn) for a in res.plan] == [("push", "A", Dir.E)]
    final = check_plan(board, res.plan, res.goal, Rules(max_players_on_plates=0))
    assert "C3" in trace(final).lit


def test_a_player_on_the_plate_is_still_cheaper_when_allowed():
    res = cheapest_plan(mk(PLATE_ROOM, PLATE_PIECES), Rules(max_players_on_plates=1))
    assert isinstance(res, Found) and res.cost == 0 and res.goal.plates_held == frozenset({"C4"})


# A mirror pushed onto the plate at F3 opens the door at G4; only then can the party reach A
# and turn it to send the beam south onto the target.
DOOR_ROOM = [
    "#########",
    "#@......#",
    "#..B.+..#",
    "######%##",
    "#>..A...#",
    "####*####",
]
DOOR_PIECES = {
    "A": {"facing": "NE"},
    "B": {"facing": "NE"},
    "F3": {"plate": [{"open_door": "gate"}]},
    "doors": {"gate": ["G4"]},
    "E6": {"crystals": [{"role": "target", "faces": "S"}]},
}


def test_a_door_opened_by_a_mirror_on_a_plate_lets_the_party_through():
    board = mk(DOOR_ROOM, DOOR_PIECES)
    rules = Rules(max_players_on_plates=0)
    res = cheapest_plan(board, rules)
    assert isinstance(res, Found), res
    kinds = [(a.kind, a.mirror_id) for a in res.plan]
    assert kinds == [("push", "B"), ("push", "B"), ("rotate", "A"), ("rotate", "A")]
    final = check_plan(board, res.plan, res.goal, rules)
    assert final.mirrors["B"].pos == c("F3")
    assert "E6" in trace(final).lit


def test_plan_checker_refuses_to_walk_through_a_closed_door():
    board = mk(DOOR_ROOM, DOOR_PIECES)
    sneak = [Action("rotate", "A", "cw", c("D5"))]
    try:
        check_plan(board, sneak)
    except PlanError as e:
        assert "cannot reach" in str(e)
    else:
        raise AssertionError("walked through a closed door")


def test_rounds_estimate_follows_the_door():
    board = mk(DOOR_ROOM, DOOR_PIECES)
    res = cheapest_plan(board, Rules(max_players_on_plates=0))
    est = combat_rounds(board, res.plan, 4, 6, frozenset())
    assert est.rounds >= 2  # B has to reach the plate before anyone can get to A


# ---- mirrors in pits -------------------------------------------------------------------------


def test_a_mirror_can_be_pushed_into_a_pit():
    board = mk([".....", "@.A_.", "....."], {"A": {"facing": "NE"}})
    assert ("A", Dir.E) in pushes_of(board)


def test_a_fallen_mirror_is_ignored_by_the_beam():
    board = mk(["@>._.*"], {"F1": {"crystals": [{"role": "target", "faces": "E"}]}})
    assert "F1" in trace(board).lit
    with_a = mk(["@>A_.*"], {"F1": {"crystals": [{"role": "target", "faces": "E"}]}, "A": {"facing": "NW"}})
    assert "F1" not in trace(with_a).lit  # standing on the floor, A turns the beam north
    fallen = with_a.with_mirror("A", pos=c("D1"))
    assert fallen.fallen_mirrors == frozenset({"A"})
    assert c("D1") not in fallen.mirror_at
    assert "F1" in trace(fallen).lit


def test_a_fallen_mirror_cannot_be_moved_or_turned():
    board = mk([".....", "@.A_.", "....."], {"A": {"facing": "NE"}}).with_mirror("A", pos=c("D2"))
    assert not [a for a in legal_pushes(board, pusher=c("C2")) if a.mirror_id == "A"]
    for plan in ([Action("push", "A", Dir.E, c("C2"))], [Action("rotate", "A", "cw", c("C2"))]):
        try:
            check_plan(board, plan)
        except PlanError as e:
            assert "pit" in str(e)
        else:
            raise AssertionError(plan)


def test_a_pit_takes_only_one_mirror():
    board = mk(["......", "@.AB_.", "......"], {"A": {"facing": "NE"}, "B": {"facing": "NE"}})
    board = board.with_mirror("B", pos=c("E2")).with_mirror("A", pos=c("D2"))
    assert ("A", Dir.E) not in {(a.mirror_id, a.dir_or_turn) for a in legal_pushes(board, pusher=c("C2"))}


# A sits in the beam and the only way out of the corridor is down into the pit.
PIT_ROOM = [
    "#####",
    "#@..#",
    ">.A.*",
    "##_##",
]
PIT_PIECES = {"A": {"facing": "NE"}, "E3": {"crystals": [{"role": "target", "faces": "E"}]}}


def test_goal_search_drops_a_blocking_mirror_into_a_pit():
    board = mk(PIT_ROOM, PIT_PIECES)
    configs = find_goal_configs(board)
    assert configs and configs[0].placements["A"][0] == c("C4")


def test_planner_pushes_the_blocking_mirror_into_the_pit():
    board = mk(PIT_ROOM, PIT_PIECES)
    res = cheapest_plan(board)
    assert isinstance(res, Found), res
    assert [(a.kind, a.mirror_id, a.dir_or_turn) for a in res.plan] == [("push", "A", Dir.S)]
    final = check_plan(board, res.plan, res.goal)
    assert final.fallen_mirrors == frozenset({"A"})
    assert "E3" in trace(final).lit
