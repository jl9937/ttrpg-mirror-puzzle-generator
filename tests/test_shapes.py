"""Room shapes: every template is one connected room with working doors, and each has its own look."""

from __future__ import annotations

import random

import pytest

from mirrorgen.board import Terrain
from mirrorgen.config import ConfigError
from mirrorgen.templates import build_room
from tests.test_generator import _floor, _reachable, cfg

NEW = ["l_shape", "cross", "notched", "two_rooms"]
ALL = ["rectangle", "octagon", "partition"] + NEW


def _inner(room, cell):
    x, y = cell
    if y == 0:
        return (x, 1)
    if y == room.height - 1:
        return (x, room.height - 2)
    if x == 0:
        return (1, y)
    return (room.width - 2, y)


@pytest.mark.parametrize("template", ALL)
@pytest.mark.parametrize("seed", range(6))
def test_every_shape_is_one_room_with_working_doors(template, seed):
    config = cfg(room={"template": template, "doors": ["N", "E", "S", "W"], "entry": "W", "interior_walls": 2})
    room = build_room(config, random.Random(seed))
    w, h = room.width, room.height
    assert room.template == template
    floor = _floor(room)
    assert _reachable(room, room.entry) == floor  # one room, nothing sealed off
    assert len(floor) >= 0.45 * (w - 2) * (h - 2)  # still a big room
    assert set(room.doors) == {"north", "east", "south", "west"}
    for cells in room.doors.values():
        assert len(cells) == 2
        for x, y in cells:
            assert x in (0, w - 1) or y in (0, h - 1)
            assert room.terrain[y][x] is Terrain.DOOR
            assert _inner(room, (x, y)) in floor  # the door opens onto floor
    assert any(abs(room.entry[0] - x) + abs(room.entry[1] - y) == 1 for x, y in room.doors["west"])


def _inner_walls(room):
    return {(x, y) for y in range(1, room.height - 1) for x in range(1, room.width - 1) if room.terrain[y][x] is Terrain.WALL}


def _corners(room):
    w, h = room.width, room.height
    return {"NW": (1, 1), "NE": (w - 2, 1), "SW": (1, h - 2), "SE": (w - 2, h - 2)}


@pytest.mark.parametrize("seed", range(6))
def test_l_shape_walls_off_one_corner_block(seed):
    room = build_room(cfg(room={"template": "l_shape"}), random.Random(seed))
    walled = [c for c, (x, y) in _corners(room).items() if room.terrain[y][x] is Terrain.WALL]
    assert len(walled) == 1
    cells = _inner_walls(room)
    xs, ys = {x for x, _ in cells}, {y for _, y in cells}
    assert len(cells) == len(xs) * len(ys)  # a solid rectangle
    assert len(cells) >= 0.08 * (room.width - 2) * (room.height - 2)


@pytest.mark.parametrize("seed", range(6))
def test_cross_walls_off_all_four_corners_and_keeps_the_middle_open(seed):
    room = build_room(cfg(room={"template": "cross"}), random.Random(seed))
    t, w, h = room.terrain, room.width, room.height
    assert all(t[y][x] is Terrain.WALL for x, y in _corners(room).values())
    assert all(t[h // 2][x] is Terrain.FLOOR for x in range(1, w - 1))
    assert all(t[y][w // 2] is Terrain.FLOOR for y in range(1, h - 1))


def _components(cells):
    cells, out = set(cells), []
    while cells:
        todo = [cells.pop()]
        comp = set(todo)
        while todo:
            x, y = todo.pop()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q in cells:
                    cells.discard(q)
                    comp.add(q)
                    todo.append(q)
        out.append(comp)
    return out


@pytest.mark.parametrize("seed", range(6))
def test_notches_push_in_from_the_walls(seed):
    room = build_room(cfg(room={"template": "notched"}), random.Random(seed))
    w, h = room.width, room.height
    notches = _components(_inner_walls(room))
    assert len(notches) >= 2
    for n in notches:  # each notch is part of the outer wall pushed inward
        assert any(x in (1, w - 2) or y in (1, h - 2) for x, y in n)


@pytest.mark.parametrize("seed", range(6))
def test_two_rooms_split_by_a_wall_with_gaps(seed):
    room = build_room(cfg(room={"template": "two_rooms"}), random.Random(seed))
    t, w, h = room.terrain, room.width, room.height
    columns = [x for x in range(2, w - 2) if sum(t[y][x] is Terrain.WALL for y in range(1, h - 1)) >= h - 2 - 6]
    rows = [y for y in range(2, h - 2) if sum(t[y][x] is Terrain.WALL for x in range(1, w - 1)) >= w - 2 - 6]
    assert len(columns) + len(rows) == 1  # one dividing wall
    if columns:
        line = [t[y][columns[0]] for y in range(1, h - 1)]
    else:
        line = [t[rows[0]][x] for x in range(1, w - 1)]
    gaps = len(line) - sum(c is Terrain.WALL for c in line)
    assert 2 <= gaps <= 6


@pytest.mark.parametrize("template", NEW)
def test_shapes_are_deterministic(template):
    config = cfg(room={"template": template})
    a, b = build_room(config, random.Random(9)), build_room(config, random.Random(9))
    assert a.terrain == b.terrain and a.doors == b.doors


def test_a_list_of_templates_mixes_shapes_per_puzzle():
    config = cfg(room={"template": ["octagon", "l_shape", "two_rooms"]})
    shapes = [build_room(config, random.Random(seed)).template for seed in range(30)]
    assert set(shapes) <= {"octagon", "l_shape", "two_rooms"}
    assert len(set(shapes)) == 3


@pytest.mark.parametrize("template, words", [(["octagon", "blob"], "blob"), ([], "template")])
def test_bad_template_lists(template, words):
    with pytest.raises(ConfigError, match=words):
        cfg(room={"template": template})


@pytest.mark.slow
def test_mixed_config_keeps_every_invariant():
    from pathlib import Path

    from mirrorgen.config import load_config
    from mirrorgen.generator import generate
    from tests.test_generator import check_invariants

    config = load_config(Path(__file__).parent.parent / "configs" / "mixed.toml")
    for seed in range(14):
        check_invariants(generate(config, seed), config)
