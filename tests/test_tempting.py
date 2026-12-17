"""Review of a Brutal room (user, 2026-12-17): traps in odd places, stained glass already on the
beam, a safe and easy plate, push-and-turn mixed with push-only, one fixed mirror that must be used.

Each test checks a generated room from the outside: apply layouts and call trace.
"""

import itertools
import tomllib
from dataclasses import replace

import pytest

from mirrorgen.beam import trace
from mirrorgen.config import parse_config
from mirrorgen.generator import generate
from mirrorgen.geometry import Dir


def brutal(**pieces):
    raw = tomllib.load(open("configs/default.toml", "rb"))
    raw["pieces"].update(filters=1, platforms=1, trap_crystals=4, **pieces)
    # the page's Normal length; a Brutal room may take many attempts
    raw["difficulty"].update(max_attempts=1500, min_actions=8, max_actions=30, min_rounds=3, max_rounds=8, order_traps=1)
    return parse_config(raw)


@pytest.fixture(scope="module", params=[pytest.param(3, marks=pytest.mark.slow), pytest.param(4, marks=pytest.mark.slow)])
def room(request):
    return generate(brutal(decoy_mirrors=1), request.param)


def layouts_between(start, final):
    """Every layout with some of the moved mirrors where the answer puts them, the rest where
    they start: the states a party passes through, whatever order it works in."""
    moved = [m for m in final.mirrors if final.mirrors[m] != start.mirrors[m]]
    for k in range(len(moved) + 1):
        for subset in itertools.combinations(moved, k):
            yield replace(start, mirrors={**start.mirrors, **{m: final.mirrors[m] for m in subset}})


def single_moves(board):
    for mid, m in board.mirrors.items():
        if m.kind in ("static", "reflective_wall"):
            continue
        options = []
        if m.turnable:
            options += [replace(m, facing=m.facing.cw), replace(m, facing=m.facing.ccw)]
        if m.kind != "pivot":
            options += [replace(m, pos=(m.pos[0] + d.dx, m.pos[1] + d.dy)) for d in Dir]
        for o in options:
            if o.pos == m.pos or board.can_hold_mirror(o.pos) and o.pos not in board.mirror_at:
                yield replace(board, mirrors={**board.mirrors, mid: o})


def held(board):
    return board.apply_plates(frozenset(pl.id for pl in board.plates))


def test_every_trap_is_where_a_tempting_layout_sends_the_beam(room):
    start, final = room.board, room.final_board()
    reached = set()
    for b in [b for mid in layouts_between(start, final) for b in (mid, *single_moves(mid))]:
        for b2 in (b, held(b)):
            reached |= trace(b2).triggered
    traps = {c.id for c in start.crystals if c.role == "trap"}
    assert traps and traps <= reached


def test_the_right_mirrors_in_a_wrong_order_set_off_a_trap(room):
    """Brutal (user, 2026-12-17): finding the layout isn't enough; the order of work matters."""
    start, final = room.board, room.final_board()
    assert any(trace(b).triggered or trace(held(b)).triggered for b in layouts_between(start, final))


def test_stained_glass_is_off_the_starting_beam(room):
    start_cells = set(trace(room.board).cells)
    assert room.board.filters and not set(room.board.filters) & start_cells


def test_the_platform_plate_is_in_the_beam_if_you_step_on_it_too_soon(room):
    start, final = room.board, room.final_board()
    plate = next(pl for pl in start.plates if any(e.kind == "lower_platform" for e in pl.effects))
    assert plate.pos not in trace(held(final)).cells  # safe at the end
    # but in some order of the moves, holding it puts its square in the beam
    assert any(plate.pos in trace(held(b)).cells for b in layouts_between(start, final))


def test_a_decoy_fixed_mirror_the_answer_does_not_use(room):
    final = held(room.final_board())
    beam = set(trace(final).cells)
    fixed = [m for m in final.mirrors.values() if m.kind == "static"]
    assert any(m.pos not in beam for m in fixed)


def test_presets_have_push_only_or_turn_only_mirrors():
    import glob

    for path in glob.glob("configs/*.toml"):
        p = parse_config(tomllib.load(open(path, "rb"))).pieces
        assert p.turnable_mirrors == 0, path


def test_a_false_route_ends_where_its_beam_runs_on_past_the_missing_mirror():
    # designed rooms (2026-12-17): a false route's last mirror can't stand (a pit), so a party
    # testing it sends the beam straight on, past the pit, into the wall: a place for a trap
    from mirrorgen.generator import _false_route_end
    from mirrorgen.geometry import label_to_pos as c

    rows = ["#######", "#.....#", "#..._.#", "#.....#", "#######"]

    class Lay:
        def char(self, p):
            return rows[p[1]][p[0]]

    # the route turns at B3 and then E3 (the pit): the beam goes east from E3 into G3
    assert _false_route_end(Lay(), [c("B2"), c("B3"), c("E3")]) == c("G3")
    assert _false_route_end(Lay(), [c("E3")]) is None  # a one-turn route has no way in to follow
