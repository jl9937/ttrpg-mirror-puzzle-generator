import time

import pytest

from mirrorgen.board import parse_ascii
from mirrorgen.geometry import Diag, Dir, label_to_pos
from mirrorgen.plancheck import PlanError, check_plan
from mirrorgen.pushing import (
    Found,
    Infeasible,
    Unknown,
    cheapest_plan,
    legal_pushes,
    plan_pushes,
    pusher_reach,
)
from mirrorgen.rules import Rules
from mirrorgen.solver import GoalConfig, find_goal_configs
from tests.fixtures.hall import HALL_MAP, HALL_PDF_SOLUTION, HALL_PIECES

c = label_to_pos
NE, SE, SW, NW = Diag.NE, Diag.SE, Diag.SW, Diag.NW


def mk(rows, pieces=None):
    return parse_ascii("\n".join(rows), pieces)


def goal(**placements):
    return GoalConfig({k: v for k, v in placements.items()}, frozenset(), 0)


def pushes_of(board, rules=None):
    return {(a.mirror_id, a.dir_or_turn) for a in legal_pushes(board, rules or Rules())}


def solved(board, g, rules=None, **kw):
    """Plan, then confirm with the independent checker."""
    res = plan_pushes(board, g, rules or Rules(), **kw)
    assert isinstance(res, Found), res
    check_plan(board, res.plan, g, rules or Rules())
    return res


# ---- legal moves -----------------------------------------------------------------------


@pytest.mark.parametrize("blocker", ["#", "o", "=", "B"])  # pits and plates: test_pits_and_plates.py
def test_push_onto_a_blocked_cell_is_not_legal(blocker):
    board = mk([".....", f"@.A{blocker}.", "....."], {"A": {"facing": "NE"}, "B": {"facing": "NE"}})
    assert ("A", Dir.E) not in pushes_of(board)
    assert ("A", Dir.N) in pushes_of(board)  # the mirror itself is pushable


def test_push_onto_plain_floor_is_legal():
    board = mk([".....", "@.A..", "....."], {"A": {"facing": "NE"}})
    assert ("A", Dir.E) in pushes_of(board)


def test_push_onto_a_plate_is_legal():
    board = mk([".....", "@.A+.", "....."], {"A": {"facing": "NE"}})
    assert ("A", Dir.E) in pushes_of(board)


def test_pusher_cannot_stand_inside_a_mirror_or_wall_side():
    # Mirror A is against the west wall, so it cannot be pushed east (no room to stand).
    board = mk(["#####", "#A..#", "#..@#", "#####"], {"A": {"facing": "NE"}})
    assert ("A", Dir.E) not in pushes_of(board)
    assert ("A", Dir.S) not in pushes_of(board)  # north of it is wall


def test_pull_moves_only_exist_when_allowed():
    board = mk(["#####", "#A.@#", "#...#", "#####"], {"A": {"facing": "NE"}})
    assert pushes_of(board) == set()
    assert ("A", Dir.E) in pushes_of(board, Rules(allow_pull=True))


def test_pusher_reach_is_blocked_by_mirrors_and_walls():
    board = mk(["#####", "#@A.#", "#####"], {"A": {"facing": "NE"}})
    assert pusher_reach(board) == {(1, 1)}


# ---- infeasible cases ------------------------------------------------------------------


def test_mirror_in_a_corner_cannot_be_pushed_out():
    board = mk(["#####", "#A.@#", "#...#", "#####"], {"A": {"facing": "NE"}})
    assert isinstance(plan_pushes(board, goal(A=(c("C2"), NE)), Rules()), Infeasible)


def test_mirror_against_a_wall_only_slides_along_it():
    board = mk(["#######", "#@....#", "#.A...#", "#######"], {"A": {"facing": "NE"}})
    along = solved(board, goal(A=(c("E3"), NE)))
    assert [(a.kind, a.dir_or_turn) for a in along.plan] == [("push", Dir.E)] * 2
    assert isinstance(plan_pushes(board, goal(A=(c("C2"), NE)), Rules()), Infeasible)


def test_mirror_sealed_in_by_pillars_is_infeasible():
    board = mk(
        [".......", ".@.o...", "..oAo..", "...o...", "......."],
        {"A": {"facing": "NE"}},
    )
    assert isinstance(plan_pushes(board, goal(A=(c("F3"), NE)), Rules()), Infeasible)


def test_pull_solves_what_push_only_cannot():
    board = mk(["#####", "#A.@#", "#...#", "#####"], {"A": {"facing": "NE"}})
    g = goal(A=(c("C2"), NE))
    assert isinstance(plan_pushes(board, g, Rules()), Infeasible)
    res = solved(board, g, Rules(allow_pull=True))
    assert [(a.kind, a.dir_or_turn) for a in res.plan] == [("pull", Dir.E)]


def test_track_mirror_never_leaves_its_track():
    board = mk(
        ["#######", "#@....#", "#.E...#", "#.....#", "#######"],
        {"E": {"facing": "SW", "kind": "track", "track": ["C3", "D3"]}},
    )
    res = solved(board, goal(E=(c("D3"), SW)))
    assert len(res.plan) == 1
    assert isinstance(plan_pushes(board, goal(E=(c("E3"), SW)), Rules()), Infeasible)
    assert isinstance(plan_pushes(board, goal(E=(c("C4"), SW)), Rules()), Infeasible)


def test_boxed_in_mirror_cannot_be_rotated():
    board = mk([".......", ".@.o...", "..oAo..", "...o...", "......."], {"A": {"facing": "NE"}})
    assert isinstance(plan_pushes(board, goal(A=(c("D3"), SE)), Rules()), Infeasible)


def test_rotation_happens_at_the_first_state_the_pusher_can_reach_the_mirror():
    board = mk(["#######", "#@....#", "#.A...#", "#######"], {"A": {"facing": "NE"}})
    res = solved(board, goal(A=(c("E3"), SE)))
    assert [a.kind for a in res.plan] == ["rotate", "push", "push"]  # rotate first: already reachable
    assert len(res.plan) == 3


def test_rotation_is_postponed_until_a_neighbour_is_reachable():
    # A sits in a pocket under B; the pusher can only touch it after B has been pushed away.
    board = mk(["#####", "#@B.#", "##A##", "#####"], {"A": {"facing": "NE"}, "B": {"facing": "NE"}})
    res = solved(board, goal(A=(c("C3"), SE), B=(c("D2"), NE)))
    assert [a.kind for a in res.plan] == ["push", "rotate"]


# ---- optimality ------------------------------------------------------------------------


def test_optimal_single_mirror_straight_push():
    board = mk(["#########", "#@.A....#", "#########"], {"A": {"facing": "NE"}})
    assert len(solved(board, goal(A=(c("G2"), NE))).plan) == 3


def test_optimal_single_mirror_diagonal_with_turn():
    rows = ["#########"] + ["#.......#"] * 7 + ["#########"]
    rows[1] = "#@......#"
    rows[3] = "#.A.....#"
    board = mk(rows, {"A": {"facing": "NE"}})
    # (2,3) -> (4,5): 4 pushes, plus one quarter turn NE -> SE.
    assert len(solved(board, goal(A=(c("E6"), SE))).plan) == 5


def test_optimal_two_mirrors():
    rows = ["#########", "#@......#", "#.A.B...#", "#.......#", "#########"]
    board = mk(rows, {"A": {"facing": "NE"}, "B": {"facing": "NE"}})
    # A: 2 pushes east. B: 1 push south, 2 turns (NE -> SW).
    assert len(solved(board, goal(A=(c("E3"), NE), B=(c("E4"), SW))).plan) == 5


def test_detour_is_found_when_the_direct_route_is_blocked():
    rows = ["#########", "#@......#", "#.A.o...#", "#.......#", "#.......#", "#########"]
    board = mk(rows, {"A": {"facing": "NE"}})
    # Straight east is blocked by the pillar at E3. Row 1 has no room to push back down
    # (the pusher would stand in the wall), so the only way round is S, E, E, E, N = 5 pushes.
    assert len(solved(board, goal(A=(c("F3"), NE))).plan) == 5


# ---- node limit ------------------------------------------------------------------------


def hall():
    return parse_ascii(HALL_MAP, HALL_PIECES)


def hall_goal():
    return GoalConfig({k: (c(p), Diag[f]) for k, (p, f) in HALL_PDF_SOLUTION.items()}, frozenset(), 0)


def test_node_limit_gives_unknown_never_infeasible():
    board = mk(["#" * 18, "#@" + "." * 15 + "#", "#.A" + "." * 14 + "#", "#" * 18], {"A": {"facing": "NE"}})
    g = goal(A=(c("O3"), NE))
    assert isinstance(plan_pushes(board, g, Rules()), Found)  # solvable: 12 pushes
    res = plan_pushes(board, g, Rules(), max_nodes=10)
    assert isinstance(res, Unknown)
    assert res.reason


# ---- checker ---------------------------------------------------------------------------


def test_checker_rejects_an_illegal_plan():
    board = mk(["#####", "#A.@#", "#...#", "#####"], {"A": {"facing": "NE"}})
    from mirrorgen.pushing import Action

    bad = [Action("push", "A", Dir.E, c("A2"))]  # stands in the wall
    with pytest.raises(PlanError):
        check_plan(board, bad, goal(A=(c("C2"), NE)), Rules())


def test_checker_rejects_a_plan_that_misses_the_goal():
    board = mk(["#######", "#@....#", "#.A...#", "#######"], {"A": {"facing": "NE"}})
    res = solved(board, goal(A=(c("D3"), NE)))
    with pytest.raises(PlanError):
        check_plan(board, res.plan, goal(A=(c("E3"), NE)), Rules())


# ---- Hall of Mirrors ---------------------------------------------------------------------


def test_hall_pdf_solution_plan_costs_at_most_12():
    board, g = hall(), hall_goal()
    t = time.perf_counter()
    res = plan_pushes(board, g, Rules())
    elapsed = time.perf_counter() - t
    assert isinstance(res, Found)
    check_plan(board, res.plan, g, Rules())
    assert len(res.plan) <= 12
    assert elapsed < 2


def test_hall_cheapest_plan_exists_and_costs_at_most_12():
    board = hall()
    t = time.perf_counter()
    res = cheapest_plan(board, Rules())
    elapsed = time.perf_counter() - t
    assert isinstance(res, Found)
    check_plan(board, res.plan, res.goal, Rules())
    assert len(res.plan) <= 12
    assert elapsed < 10  # configs + planning together; plan_pushes alone has the 2 s budget


# ---- overall cheapest --------------------------------------------------------------------


def test_cheapest_plan_equals_brute_force_minimum():
    board = mk(
        ["#########", "#@...*..#", "#.....B.#", "#>......#", "#..A....#", "#########"],
        {"A": {"facing": "NE"}, "B": {"facing": "NE"}, "F2": {"crystals": [{"role": "target", "faces": "N"}]}},
    )
    configs = find_goal_configs(board, Rules())
    assert configs
    results = [plan_pushes(board, cfg, Rules()) for cfg in configs]
    best = min(len(r.plan) for r in results if isinstance(r, Found))
    res = cheapest_plan(board, Rules())
    assert isinstance(res, Found) and len(res.plan) == best == 3
    check_plan(board, res.plan, res.goal, Rules())


def test_cheapest_plan_infeasible_when_no_layout_solves_the_room():
    board = mk(["#####", "#@>o*", "#####"], {"E2": {"crystals": [{"role": "target", "faces": "E"}]}})
    assert isinstance(cheapest_plan(board, Rules()), Infeasible)


def test_cheapest_plan_infeasible_when_the_only_layout_cannot_be_reached():
    # A must turn to SE, but every cell next to it is wall, emitter or glass: no one can touch it.
    board = mk(
        ["######", "#A=*##", "#^..@#", "######"],
        {"A": {"facing": "NE"}, "D2": {"crystals": [{"role": "target", "faces": "E"}]}},
    )
    assert find_goal_configs(board, Rules())  # the room is solvable on paper...
    assert isinstance(cheapest_plan(board, Rules()), Infeasible)  # ...but not by hand


# ---- node limits in the overall search (PLAN.md 6.2: never Infeasible when a limit was hit) ----


def test_cheapest_plan_is_unknown_when_the_goal_search_is_cut_short():
    # The Hall is solvable, but one search node finds no layout: that is "don't know", not "impossible".
    res = cheapest_plan(hall(), Rules(), goal_max_nodes=1)
    assert isinstance(res, Unknown)
    assert res.reason


def test_cheapest_plan_is_proven_when_every_cheaper_layout_was_searched():
    res = cheapest_plan(hall(), Rules())
    assert isinstance(res, Found) and res.proven_cheapest


def test_plan_pushes_results_are_proven_cheapest():
    res = plan_pushes(hall(), hall_goal(), Rules())
    assert isinstance(res, Found) and res.proven_cheapest


def test_cheapest_plan_flags_a_plan_that_may_not_be_cheapest(monkeypatch):
    # If every layout with the lowest lower bound runs out of nodes, a dearer plan may be
    # returned, but it must say it is only the best found.
    import mirrorgen.pushing as pushing

    board = hall()
    configs = find_goal_configs(board, Rules())
    lowest = configs[0].lower_bound_cost
    real = pushing.plan_pushes

    def flaky(b, cfg, rules=None, **kw):
        if cfg.lower_bound_cost == lowest:
            return Unknown("node limit (simulated)")
        return real(b, cfg, rules, **kw)

    monkeypatch.setattr(pushing, "plan_pushes", flaky)
    res = pushing.cheapest_plan(board, Rules())
    assert isinstance(res, Found)
    assert res.cost > lowest
    assert not res.proven_cheapest


def test_cheapest_plan_stops_at_its_layout_budget():
    # A budget of one layout: whatever it finds is not proven cheapest, and no budget is never Infeasible.
    full = cheapest_plan(hall(), Rules())
    assert isinstance(full, Found)
    capped = cheapest_plan(hall(), Rules(), max_layouts=1)
    assert isinstance(capped, (Found, Unknown))
    if isinstance(capped, Found):
        assert not capped.proven_cheapest or capped.cost == full.cost
    board = mk(["#####", "#@>o*", "#####"], {"E2": {"crystals": [{"role": "target", "faces": "E"}]}})
    assert isinstance(cheapest_plan(board, Rules(), max_layouts=1), Infeasible)  # no layout at all: still impossible


def test_cheapest_plan_gives_up_after_too_many_unfinished_layouts(monkeypatch):
    import mirrorgen.pushing as pushing

    calls = []
    real = pushing.plan_pushes
    monkeypatch.setattr(pushing, "plan_pushes", lambda *a, **k: calls.append(1) or real(*a, **k))
    res = cheapest_plan(hall(), Rules(), max_nodes=1, max_unknown=2)  # every layout runs out of nodes
    assert isinstance(res, Unknown) and len(calls) == 2
