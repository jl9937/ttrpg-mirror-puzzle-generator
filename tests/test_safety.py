"""M5: replaying a plan step by step, and finding the safest order (PLAN.md 6.3)."""

from mirrorgen.board import parse_ascii
from mirrorgen.geometry import Diag, Dir, label_to_pos
from mirrorgen.plancheck import check_plan
from mirrorgen.pushing import Action, Found, cheapest_plan, plan_pushes
from mirrorgen.rules import Rules
from mirrorgen.safety import replay, safest_order
from mirrorgen.solver import GoalConfig
from tests.fixtures.hall import HALL_MAP, HALL_PIECES

c = label_to_pos


def mk(rows, pieces=None):
    return parse_ascii("\n".join(rows), pieces)


def hall():
    return parse_ascii(HALL_MAP, HALL_PIECES)


def layout(board):
    return {m.id: (m.pos, m.facing) for m in board.mirrors.values()}


# Hall, PDF-style moves with B first: B N from S5, then C and D into place.
B_FIRST = [
    Action("push", "B", Dir.N, c("S5")),
    Action("rotate", "C", "cw", c("E7")),
    Action("rotate", "C", "cw", c("E7")),
    Action("push", "C", Dir.E, c("C7")),
    Action("push", "C", Dir.N, c("E8")),
    Action("push", "C", Dir.N, c("E7")),
    Action("push", "C", Dir.N, c("E6")),
    Action("push", "C", Dir.N, c("E5")),
    Action("rotate", "D", "cw", c("E9")),
    Action("rotate", "D", "cw", c("E9")),
    Action("push", "D", Dir.E, c("C9")),
    Action("push", "D", Dir.N, c("E10")),
]


def test_b_first_plan_is_legal_and_solves_the_hall():
    final = check_plan(hall(), B_FIRST)
    assert layout(final)["C"] == (c("E3"), Diag.SE)
    assert layout(final)["D"] == (c("E8"), Diag.NE)


# ---- replay ------------------------------------------------------------------------------


def test_replay_gives_one_report_per_action():
    steps = replay(hall(), B_FIRST)
    assert [s.step for s in steps] == list(range(1, len(B_FIRST) + 1))
    assert [s.action for s in steps] == B_FIRST


def test_replay_finds_the_trap_when_b_moves_first():
    steps = replay(hall(), B_FIRST)
    assert steps[0].trap_cells == (c("C3"),)  # B reaches S3: the beam runs west along row 3
    assert steps[0].traps == ("C3",)


def test_replay_reports_the_pusher_in_the_beam():
    steps = replay(hall(), B_FIRST)
    assert steps[0].pusher == c("S4")  # pushed B north from S5, now stands where B was
    assert steps[0].pusher_in_beam


def test_replay_ends_with_the_target_lit():
    steps = replay(hall(), B_FIRST)
    assert steps[-1].lit == ("I8/0",)
    assert not steps[-1].traps


def test_replay_of_an_empty_plan_is_empty():
    assert replay(hall(), []) == []


# ---- safest order --------------------------------------------------------------------------


def test_safest_order_moves_c_before_b_and_sets_off_no_trap():
    report = safest_order(hall(), B_FIRST)
    ids = [a.mirror_id for a in report.order]
    assert ids.index("C") < ids.index("B")
    assert report.trap_steps == 0
    assert all(not s.traps for s in report.steps)


def test_safest_order_keeps_the_end_layout():
    board = hall()
    report = safest_order(board, B_FIRST)
    assert layout(check_plan(board, report.order)) == layout(check_plan(board, B_FIRST))


def test_safest_order_warns_about_the_dangerous_order():
    report = safest_order(hall(), B_FIRST)
    assert any("B" in w and "C" in w and "C3" in w for w in report.dangers)


def test_safest_order_counts_steps_with_the_pusher_in_the_beam():
    report = safest_order(hall(), B_FIRST)
    assert report.beam_steps >= 1  # pushing B north always leaves the pusher in the beam
    assert any("S4" in w for w in report.warnings)


def test_safest_order_works_on_the_planners_own_hall_plan():
    board = hall()
    res = cheapest_plan(board, Rules())
    assert isinstance(res, Found)
    report = safest_order(board, res.plan)
    assert report.trap_steps == 0
    check_plan(board, report.order, res.goal, Rules())


# A mirror that must cross row 2, under two traps, to reach its goal: no order is safe.
TRAPPED = [
    "##!!*##",
    "#.....#",
    ">.....#",
    "#.A####",
    "#..@###",
    "#######",
]
TRAPPED_PIECES = {"A": {"facing": "NW"}, "E1": {"crystals": [{"role": "target", "faces": "N"}]}}


def test_when_no_order_is_safe_the_least_bad_one_is_returned_with_warnings():
    board = mk(TRAPPED, TRAPPED_PIECES)
    goal = GoalConfig({"A": (c("E3"), Diag.NW)}, frozenset(), 0)
    res = plan_pushes(board, goal, Rules())
    assert isinstance(res, Found)
    report = safest_order(board, res.plan)
    assert report.trap_steps == 2
    text = " ".join(report.warnings)
    assert "C1" in text and "D1" in text
    assert "step 1" in text.lower()
    assert report.steps[-1].lit == ("E1",)


# A pressure plate on the beam's path: whoever stands on it is burned.
PLATE = [
    "#####*#",
    "#>.+.a#",
    "#@....#",
    "#######",
]
PLATE_PIECES = {
    "a": {"facing": "SW", "kind": "static"},
    "F1": {"crystals": [{"role": "target", "faces": "N"}]},
    "D2": {"plate": [{"rotate_mirror": "a"}]},
}


def test_a_held_plate_on_the_beam_is_a_warning():
    board = mk(PLATE, PLATE_PIECES)
    report = safest_order(board, [], plates_held=frozenset({"D2"}))
    assert report.final.lit == {"F1": "green"}
    assert any("D2" in w and "plate" in w.lower() for w in report.warnings)


def test_the_start_beam_is_reported():
    report = safest_order(hall(), B_FIRST)
    assert c("J8") in report.start.cells
    assert report.start.ends == [(c("V12"), "wall")]


def test_dangers_name_each_mirror_and_trap_once():
    report = safest_order(hall(), B_FIRST)
    keys = [(w.split()[1], w.split("trap at ")[-1]) for w in report.dangers if w.startswith("If ")]
    assert len(keys) == len(set(keys))
