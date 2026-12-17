"""Targets anywhere (user, 2026-12-17): usually on a wall, inside walls included, sometimes free-standing
mid-room. A target lights from any open side; free-standing ones block beams and people like a pillar."""

from mirrorgen.beam import trace
from mirrorgen.board import Terrain
from mirrorgen.generator import generate
from mirrorgen.geometry import Dir
from tests.test_generator import FAST


OPEN = {Terrain.FLOOR, Terrain.PILLAR, Terrain.PIT, Terrain.GLASS, Terrain.FILTER, Terrain.PLATE, Terrain.PLATFORM}


def open_sides(board, pos):
    """Travel directions that reach `pos` from a square a beam can cross."""
    out = set()
    for d in Dir:
        x, y = pos[0] - d.dx, pos[1] - d.dy
        if 0 <= x < board.width and 0 <= y < board.height and board.terrain[y][x] in OPEN and (x, y) not in board.crystals_at \
                and (x, y) not in board.emitter_at:
            out.add(d)
    return out


import functools

import pytest

pytestmark = pytest.mark.slow  # 8 rooms: about a minute


@functools.cache
def rooms(n=8):
    return [generate(FAST, seed) for seed in range(1, n + 1)]


def test_a_target_lights_from_every_open_side_and_some_are_inside_the_room():
    inside = 0
    for p in rooms():
        for t in (c for c in p.board.crystals if c.role == "target"):
            sides = open_sides(p.board, t.pos)
            assert set(t.faces) == sides, (p.seed, t.pos)
            x, y = t.pos
            inside += 0 < x < p.board.width - 1 and 0 < y < p.board.height - 1  # an inside wall or free-standing
        assert trace(p.final_board()).lit  # still solved by its answer
    assert inside  # not always on the outer wall


def test_a_free_standing_target_blocks_the_beam_and_people():
    for p in rooms():
        for t in (c for c in p.board.crystals if c.role == "target"):
            assert not p.board.is_walkable(t.pos) and not p.board.can_hold_mirror(t.pos)  # solid, like a pillar
