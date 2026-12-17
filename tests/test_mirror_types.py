"""Mirror types (ruled by the user, 2026-12-17): by default a mirror can be pushed but not
turned. A `turnable` mirror can also be turned; a `pivot` mirror can be turned where it
stands but never pushed. Puzzle files without the `turnable` key read as turnable."""

from mirrorgen.board import parse_ascii
from mirrorgen.geometry import Diag, label_to_pos
from mirrorgen.pushing import Found, Infeasible, cheapest_plan, legal_pushes
from mirrorgen.puzzle import make_puzzle
from mirrorgen.puzzle_io import from_json, to_json

c = label_to_pos

# The beam fires east along row 3; the target is in the bottom wall at E6, lit from above.
# A mirror at E3 facing SW turns it south onto the target. Here it faces NE: it needs 2 turns.
ROOM = "\n".join([
    "#########",
    "#@......#",
    ">...A...#",
    "#.......#",
    "#.......#",
    "####*####",
])


def board(**spec):
    return parse_ascii(ROOM, {"A": {"facing": "NE", **spec}, "E6": {"crystals": [{"role": "target", "faces": "S"}]}})


def test_turnable_is_read_from_the_pieces_table_and_defaults_to_true():
    assert board().mirrors["A"].turnable  # old files: the old rule
    assert board(turnable=True).mirrors["A"].turnable
    assert not board(turnable=False).mirrors["A"].turnable


def test_a_turnable_mirror_is_turned_into_place():
    res = cheapest_plan(board(turnable=True))
    assert isinstance(res, Found)
    assert [a.kind for a in res.plan] == ["rotate", "rotate"]


def test_a_mirror_that_cannot_turn_keeps_its_facing():
    # facing NE it can never send an eastbound beam south, wherever it is pushed
    assert isinstance(cheapest_plan(board(turnable=False)), Infeasible)
    assert all(a.kind != "rotate" for a in legal_pushes(board(turnable=False)))


def test_a_mirror_that_cannot_turn_is_pushed_to_where_its_facing_works():
    b = parse_ascii(ROOM, {"A": {"facing": "SW", "turnable": False}, "E6": {"crystals": [{"role": "target", "faces": "S"}]}})
    moved = b.with_mirror("A", pos=c("D3"))
    res = cheapest_plan(moved)
    assert isinstance(res, Found)
    assert all(a.kind != "rotate" for a in res.plan)


def test_a_pivot_mirror_turns_in_place_but_is_never_pushed():
    b = board(kind="pivot")
    assert b.mirrors["A"].turnable
    assert all(a.kind == "rotate" for a in legal_pushes(b))
    res = cheapest_plan(b)
    assert isinstance(res, Found)
    assert [a.kind for a in res.plan] == ["rotate", "rotate"]
    # a pivot in the wrong square can't be pushed into the right one
    assert isinstance(cheapest_plan(b.with_mirror("A", pos=c("D3"))), Infeasible)


def test_turnable_and_pivot_survive_a_round_trip_through_json():
    for b in (board(turnable=False), board(turnable=True), board(kind="pivot")):
        p = make_puzzle(b, name="t") if not isinstance(cheapest_plan(b), Infeasible) else None
        if p is None:
            continue
        again = from_json(to_json(p)).board.mirrors["A"]
        assert (again.kind, again.turnable) == (b.mirrors["A"].kind, b.mirrors["A"].turnable)


def test_old_json_without_turnable_reads_as_turnable():
    p = make_puzzle(board(turnable=True), name="t")
    import json

    d = json.loads(to_json(p))
    for m in d["board"]["mirrors"]:
        del m["turnable"]
    assert from_json(json.dumps(d)).board.mirrors["A"].turnable


# --- config and generator -------------------------------------------------------------------

import pytest

from mirrorgen.config import ConfigError, parse_config
from mirrorgen.generator import generate
from tests.test_features import feat
from tests.test_generator import check_invariants


def test_mirror_types_set_the_piece_counts():
    raw = {"pieces": {"mirror_types": [
        {"name": "Pushed", "push": True, "turn": False, "count": 3},
        {"name": "Swivel", "push": True, "turn": True, "count": 1},
        {"name": "Rail", "push": True, "track": True, "count": 1},
        {"name": "Pivot", "push": False, "turn": True, "count": 1},
        {"name": "Fixed", "push": False, "turn": False, "count": 1},
    ]}}
    p = parse_config(raw).pieces
    assert (p.movable_mirrors, p.track_mirrors, p.pivot_mirrors, p.static_mirrors, p.turnable_mirrors) == (4, 1, 1, 1, 1)


def test_a_bad_mirror_type_is_an_error():
    with pytest.raises(ConfigError):
        parse_config({"pieces": {"mirror_types": [{"name": "x", "push": "yes", "count": 1}]}})
    with pytest.raises(ConfigError):
        parse_config({"pieces": {"turnable_mirrors": 9}})


def test_a_mirror_turns_only_if_its_type_says_so():
    config = feat(pieces={"turnable_mirrors": 0})
    p = generate(config, 1)
    check_invariants(p, config)
    assert not any(m.turnable for m in p.board.mirrors.values() if m.kind in ("movable", "track"))
    assert all(a.kind != "rotate" for a in p.plan)


@pytest.mark.parametrize("seed", [1, 2])
def test_turnable_and_pivot_mirrors_are_generated(seed):
    config = feat(pieces={"turnable_mirrors": 1, "pivot_mirrors": 1})
    p = generate(config, seed)
    check_invariants(p, config)
    mirrors = p.board.mirrors.values()
    assert sum(m.turnable for m in mirrors if m.kind in ("movable", "track")) == 1
    pivots = [m for m in mirrors if m.kind == "pivot"]
    assert len(pivots) == 1
    # the pivot is turned, never moved, and every turn in the plan is of a mirror that can turn
    assert p.final_board().mirrors[pivots[0].id].pos == pivots[0].pos
    assert all(p.board.mirrors[a.mirror_id].turnable for a in p.plan if a.kind == "rotate")


# --- difficulty by reasoning ---------------------------------------------------------------

import pytest as _pytest

from mirrorgen.config import ConfigError as _ConfigError
from mirrorgen.config import parse_config as _parse


def test_step_by_step_must_be_works_fails_or_any():
    assert _parse({"difficulty": {"step_by_step": "works"}}).difficulty.step_by_step == "works"
    with _pytest.raises(_ConfigError, match="step_by_step"):
        _parse({"difficulty": {"step_by_step": "maybe"}})
    with _pytest.raises(_ConfigError, match="max_near_misses"):
        _parse({"difficulty": {"min_near_misses": 3, "max_near_misses": 2}})


def _level(**difficulty):
    import tomllib

    raw = tomllib.load(open("configs/default.toml", "rb"))
    raw["difficulty"].update(difficulty)
    return _parse(raw)


def test_an_easy_room_solves_step_by_step_without_traps():
    from mirrorgen.beam import trace
    from mirrorgen.generator import generate
    from mirrorgen.near_miss import deception_score, first_idea

    config = _level(step_by_step="works", min_near_misses=0, max_near_misses=0, near_miss_depth=2,
                    min_bends=3, min_moved_mirrors=2, min_rounds=1, min_actions=6)
    p = generate(config, 1)
    assert first_idea(p.board, 2) == "real"
    assert deception_score(p.board, min_depth=2) == 0
    # build the answer from the source in beam order: no trap at any step
    final = p.final_board()
    order = list(trace(final.live()).cells)
    layout = {m.id: m for m in p.board.mirrors.values()}
    from dataclasses import replace as _replace

    board = p.board
    for m in sorted((m for m in final.mirrors.values() if m.pos in order and m.id in layout and layout[m.id] != m),
                    key=lambda m: order.index(m.pos)):
        board = _replace(board, mirrors={**board.mirrors, m.id: m})
        assert not trace(board).triggered


def test_a_hard_room_hides_the_answer_behind_a_near_miss():
    from mirrorgen.generator import generate
    from mirrorgen.near_miss import deception_score, first_idea

    config = _level(step_by_step="fails", min_near_misses=3, near_miss_depth=2)
    p = generate(config, 1)
    assert first_idea(p.board, 2) == "near miss"
    assert deception_score(p.board, min_depth=2) >= 3
