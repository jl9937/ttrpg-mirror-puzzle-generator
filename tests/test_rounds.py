"""Combat rounds (PLAN.md section 2, combat pacing): one free mirror interaction per PC turn,
walking 1 and pushing 2 out of 6 squares of movement, turning to any facing in one go."""

from __future__ import annotations

import pytest

from mirrorgen.board import parse_ascii
from mirrorgen.geometry import Dir
from mirrorgen.puzzle import make_puzzle
from mirrorgen.pushing import Action
from mirrorgen.rounds import combat_rounds
from mirrorgen.rules import Rules
from tests.fixtures.hall import HALL_MAP, HALL_PIECES

LINE = """\
############
#@A........#
############"""

OPEN = """\
############
#..........#
#..........#
#....A.....#
#..........#
############"""

NEXT = """\
############
#..........#
#..@A......#
#..........#
############"""

PAIR = """\
############
#..........#
#.B@A......#
#..........#
############"""


def push(mid, d, frm):
    return Action("push", mid, d, frm)


def rotate(mid, turn, frm):
    return Action("rotate", mid, turn, frm)


def board(text, entry=None, extra=None):
    if entry is not None:
        rows = [list(r) for r in text.split("\n")]
        rows[entry[1]][entry[0]] = "@"
        text = "\n".join("".join(r) for r in rows)
    return parse_ascii(text, {"A": {"facing": "NE"}, "B": {"facing": "NE"}, **(extra or {})})


def test_three_pushes_fit_in_one_turn_when_standing_next_to_the_mirror():
    b = board(LINE)
    plan = [push("A", Dir.E, (1 + i, 1)) for i in range(3)]
    est = combat_rounds(b, plan)
    assert est.turns == {"A": 1} and est.rounds == 1


def test_a_fourth_push_needs_a_second_turn():
    b = board(LINE)
    plan = [push("A", Dir.E, (1 + i, 1)) for i in range(4)]
    assert combat_rounds(b, plan).turns == {"A": 2}


def test_walking_to_the_mirror_uses_up_pushes():
    # the pusher stands at (4, 3), 4 squares from the entry: walk 4 + push 1 = 6, then 2 more pushes next turn
    b = board(OPEN, entry=(2, 1))
    plan = [push("A", Dir.E, (4 + i, 3)) for i in range(3)]
    assert combat_rounds(b, plan).turns == {"A": 2}
    assert combat_rounds(b, plan[:1]).turns == {"A": 1}


def test_a_long_walk_leaves_no_movement_to_push():
    # 5 squares of walking leaves 1, not enough for a push (2): the push comes next turn
    b = board(OPEN, entry=(1, 1))
    assert combat_rounds(b, [push("A", Dir.E, (4, 3))]).turns == {"A": 2}


def test_walking_around_the_mirror_to_change_direction_costs_movement():
    b = board(NEXT)
    plan = [push("A", Dir.E, (3, 2)), push("A", Dir.N, (5, 3))]  # push 2, walk 2, push 2 = 6
    assert combat_rounds(b, plan).turns == {"A": 1}
    plan.append(push("A", Dir.W, (6, 1)))  # walk 2 more and push: next turn
    assert combat_rounds(b, plan).turns == {"A": 2}


def test_turning_to_any_facing_is_one_interaction_but_not_with_a_push():
    b = board(NEXT)
    half_turn = [rotate("A", "cw", (3, 2)), rotate("A", "cw", (3, 2))]
    assert combat_rounds(b, half_turn).turns == {"A": 1}
    assert combat_rounds(b, half_turn + [push("A", Dir.E, (3, 2))]).turns == {"A": 2}
    assert combat_rounds(b, [push("A", Dir.E, (3, 2)), rotate("A", "cw", (4, 2))]).turns == {"A": 2}


def test_pcs_work_on_different_mirrors_at_once():
    b = board(PAIR)
    plan = [push("A", Dir.E, (3, 2)), push("B", Dir.W, (3, 2))]
    assert combat_rounds(b, plan, party_size=2).rounds == 1
    solo = combat_rounds(b, plan, party_size=1)
    assert solo.rounds == 2 and solo.turns == {"A": 1, "B": 1}


def test_a_pc_holding_a_plate_does_nothing_else():
    text = PAIR.replace("#..........#\n#.B", "#..+.......#\n#.B", 1)  # a plate next to the entry
    b = board(text)
    plate = b.plates[0].id
    plan = [push("A", Dir.E, (3, 2)), push("B", Dir.W, (3, 2))]
    assert combat_rounds(b, plan, party_size=2, plates_held=frozenset({plate})).rounds == 2
    est = combat_rounds(b, plan, party_size=3, plates_held=frozenset({plate}))
    assert est.rounds == 1 and est.plate_holders == 1
    with pytest.raises(ValueError, match="party"):
        combat_rounds(b, plan, party_size=1, plates_held=frozenset({plate}))


def test_rounds_for_the_hall():
    p = make_puzzle(parse_ascii(HALL_MAP, HALL_PIECES), Rules(), name="hall")
    est = p.rounds()
    assert max(est.turns.values()) <= est.rounds <= sum(est.turns.values())
    assert set(est.turns) == {a.mirror_id for a in p.plan}
    assert combat_rounds(p.board, list(p.plan), party_size=1).rounds >= est.rounds


# ---- wiring: config, generator, notes, files -----------------------------------------------

from tests.test_generator import cfg, check_invariants  # noqa: E402


@pytest.mark.parametrize("difficulty, words", [
    ({"min_rounds": 5, "max_rounds": 3}, "min_rounds"),
    ({"party_size": 0}, "party_size"),
    ({"speed": 1}, "speed"),
])
def test_bad_round_settings(difficulty, words):
    from mirrorgen.config import ConfigError

    with pytest.raises(ConfigError, match=words):
        cfg(difficulty=difficulty)


@pytest.mark.slow
def test_generator_keeps_rounds_in_range():
    from mirrorgen.generator import generate

    config = cfg(room={"interior_walls": 3}, difficulty={
        "min_actions": 1, "max_actions": 40, "min_mirrors_in_solution": 2, "max_attempts": 300,
        "party_size": 3, "min_rounds": 3, "max_rounds": 4})
    p = generate(config, 1)
    check_invariants(p, config)
    assert p.party_size == 3
    assert 3 <= p.rounds().rounds <= 4


def test_notes_files_and_index_report_rounds(tmp_path):
    import json

    from mirrorgen.gm_notes import gm_notes
    from mirrorgen.output import write_index, write_puzzle
    from mirrorgen.puzzle_io import from_json, to_json

    p = make_puzzle(parse_ascii(HALL_MAP, HALL_PIECES), Rules(), name="hall", seed=7)
    n = p.rounds().rounds
    notes = gm_notes(p)
    assert f"4 PCs who know the answer need about {n} rounds" in notes
    assert "turn a mirror to any facing" in notes
    assert "pushes per round" not in notes
    again = from_json(to_json(p))
    assert (again.party_size, again.speed) == (4, 6)
    assert json.loads(to_json(p))["rounds"] == n
    write_puzzle(p, tmp_path)
    assert f"about {n} rounds for 4 PCs" in write_index(tmp_path).read_text()
