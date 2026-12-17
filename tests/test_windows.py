"""Glass windows (user, 2026-12-17): glass is a contiguous part of a wall, not a lone square
mid-room. The answer's beam sometimes passes through a window and sometimes doesn't."""

import functools
from dataclasses import replace

import pytest

from mirrorgen.beam import trace
from mirrorgen.board import Terrain
from mirrorgen.generator import generate
from tests.test_generator import FAST

pytestmark = pytest.mark.slow  # several rooms: about a minute

CONFIG = replace(FAST, pieces=replace(FAST.pieces, glass=2))


@functools.cache
def rooms():
    return [generate(CONFIG, seed) for seed in range(1, 9)]


def at(board, x, y):
    if not (0 <= x < board.width and 0 <= y < board.height) or (x, y) in board.crystals_at or (x, y) in board.emitter_at:
        return Terrain.WALL  # crystals and the beam source are set into walls
    return board.terrain[y][x]


def test_glass_sits_in_a_wall_in_runs_of_two_to_four():
    for p in rooms():
        b = p.board
        glass = {(x, y) for y in range(b.height) for x in range(b.width) if b.terrain[y][x] is Terrain.GLASS}
        assert glass, p.seed
        for x, y in glass:
            # along the wall: glass or wall both ways; across it: open floor both ways (you can see through)
            solid = {Terrain.WALL, Terrain.GLASS}
            ax, ay = (0, 1) if at(b, x - 1, y) not in solid and at(b, x + 1, y) not in solid else (1, 0)
            assert at(b, x + ay, y + ax) not in solid and at(b, x - ay, y - ax) not in solid, (p.seed, x, y)
            assert {at(b, x + ax, y + ay), at(b, x - ax, y - ay)} <= {Terrain.WALL, Terrain.GLASS}, (p.seed, x, y)
            run = 1
            for s in (1, -1):
                k = 1
                while at(b, x + s * k * ax, y + s * k * ay) is Terrain.GLASS:
                    run += 1
                    k += 1
            assert 2 <= run <= 4, (p.seed, x, y, run)


def test_the_answer_sometimes_looks_through_a_window_and_sometimes_not():
    through = []
    for p in rooms():
        b = p.board
        cells = set(trace(p.final_board()).cells)
        through.append(any(b.terrain[y][x] is Terrain.GLASS for x, y in cells))
    assert any(through) and not all(through)
