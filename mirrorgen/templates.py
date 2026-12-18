"""Room shapes for the generator: rectangle, octagon (cut corners), partition (a
middle wall with fixed mirrors at its ends and a statue holding the target, like the Hall)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from mirrorgen.board import Mirror, Terrain
from mirrorgen.config import GenConfig
from mirrorgen.geometry import Diag, Dir, Pos

DOOR_IDS = {"N": "north", "E": "east", "S": "south", "W": "west"}
CORNER_FACING = {"NW": Diag.SE, "NE": Diag.SW, "SW": Diag.NE, "SE": Diag.NW}
WALL_TRIES = 400  # placement tries per interior wall segment


class RoomError(Exception):
    """The template could not fit what the config asks for."""


@dataclass
class Room:
    template: str
    width: int
    height: int
    terrain: list[list[Terrain]]  # terrain[y][x]
    entry: Pos
    exit: str = ""  # id of the locked door the target opens ("" if the doors are open); never the entry door
    doors: dict[str, set[Pos]] = field(default_factory=dict)
    fixed_mirrors: list[Mirror] = field(default_factory=list)  # fixed mirrors in the walls (the partition's ends, reflecting corners)
    partition_x: int | None = None
    statue: Pos | None = None  # the target's cell, in the partition
    statue_face: Dir | None = None  # travel direction that lights it
    interior_walls: list[tuple[Pos, ...]] = field(default_factory=list)

    def is_floor(self, p: Pos) -> bool:
        x, y = p
        return 0 <= x < self.width and 0 <= y < self.height and self.terrain[y][x] is Terrain.FLOOR


def _cut(room: Room, cut: int) -> list[tuple[Pos, str]]:
    """Wall off the corners; return the diagonal cells of each cut with its corner name."""
    w, h = room.width, room.height
    diagonal = []
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            dx_w, dx_e = x - 1, w - 2 - x
            dy_n, dy_s = y - 1, h - 2 - y
            dx, dy = min(dx_w, dx_e), min(dy_n, dy_s)
            if dx + dy < cut:
                room.terrain[y][x] = Terrain.WALL
                if dx + dy == cut - 1:
                    corner = ("N" if dy_n <= dy_s else "S") + ("W" if dx_w <= dx_e else "E")
                    diagonal.append(((x, y), corner))
    return diagonal


SHAPE_TRIES = 40


def _base(w: int, h: int) -> list[list[Terrain]]:
    return [[Terrain.WALL if x in (0, w - 1) or y in (0, h - 1) else Terrain.FLOOR for x in range(w)] for y in range(h)]


def _fill(room: Room, x0: int, y0: int, x1: int, y1: int) -> None:
    """Wall in the cells x0..x1, y0..y1 (inclusive, clipped to the inside of the room)."""
    for y in range(max(y0, 1), min(y1, room.height - 2) + 1):
        for x in range(max(x0, 1), min(x1, room.width - 2) + 1):
            room.terrain[y][x] = Terrain.WALL


def _corner_block(room: Room, corner: str, cw: int, ch: int) -> None:
    w, h = room.width, room.height
    xs = (1, cw) if "W" in corner else (w - 1 - cw, w - 2)
    ys = (1, ch) if "N" in corner else (h - 1 - ch, h - 2)
    _fill(room, xs[0], ys[0], xs[1], ys[1])


def _l_shape(room: Room, rng: random.Random) -> None:
    w, h = room.width, room.height
    _corner_block(room, rng.choice(["NW", "NE", "SW", "SE"]), rng.randint(w // 3, w // 2), rng.randint(h // 3, h // 2))


def _cross(room: Room, rng: random.Random) -> None:
    w, h = room.width, room.height
    for corner in ("NW", "NE", "SW", "SE"):  # each arm a little different
        _corner_block(room, corner, rng.randint(max(2, w // 5), w // 3), rng.randint(max(2, h // 5), h // 3))


def _notched(room: Room, rng: random.Random) -> None:
    w, h = room.width, room.height
    for _ in range(rng.randint(2, 4)):
        side = rng.choice("NESW")
        along = w if side in "NS" else h
        length = rng.randint(3, min(7, along - 6))
        depth = rng.randint(2, min(4, (h if side in "NS" else w) // 4))
        a = rng.randint(2, along - 3 - length)
        if side == "N":
            _fill(room, a, 1, a + length - 1, depth)
        elif side == "S":
            _fill(room, a, h - 1 - depth, a + length - 1, h - 2)
        elif side == "W":
            _fill(room, 1, a, depth, a + length - 1)
        else:
            _fill(room, w - 1 - depth, a, w - 2, a + length - 1)


def _two_rooms(room: Room, rng: random.Random) -> None:
    """A wall right across the room (across its long side), with one or two gaps."""
    w, h = room.width, room.height
    vertical = w >= h
    span = h - 2 if vertical else w - 2  # cells along the dividing wall
    at = rng.randint(w // 3, 2 * w // 3 - 1) if vertical else rng.randint(h // 3, 2 * h // 3 - 1)
    gaps: set[int] = set()
    for _ in range(rng.randint(1, 2)):
        size = rng.randint(2, 3)
        start = rng.randint(2, span - 1 - size)
        gaps |= set(range(start, start + size))
    for i in range(1, span + 1):
        if i not in gaps:
            if vertical:
                room.terrain[i][at] = Terrain.WALL
            else:
                room.terrain[at][i] = Terrain.WALL


def _partition(room: Room, rng: random.Random) -> None:
    w, h = room.width, room.height
    x = rng.randint(w // 3, 2 * w // 3 - 1)
    for y in range(4, h - 4):
        room.terrain[y][x] = Terrain.WALL
    side = rng.choice([1, -1])  # which side the end mirrors stand on
    top, bottom = (Diag.SE, Diag.NE) if side == 1 else (Diag.SW, Diag.NW)
    room.fixed_mirrors.append(Mirror("", (x + side, 3), top, "static"))
    room.fixed_mirrors.append(Mirror("", (x + side, h - 4), bottom, "static"))
    room.partition_x = x
    room.statue = (x, h // 2)
    room.statue_face = rng.choice([Dir.E, Dir.W])


SHAPERS = {"l_shape": _l_shape, "cross": _cross, "notched": _notched, "two_rooms": _two_rooms}


def _connected(room: Room) -> bool:
    floor = {(x, y) for y in range(room.height) for x in range(room.width) if room.terrain[y][x] is Terrain.FLOOR}
    if not floor:
        return False
    start = min(floor)
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q in floor and q not in seen:
                seen.add(q)
                todo.append(q)
    return seen == floor


def _door_spot(room: Room, side: str) -> tuple[list[Pos], Pos]:
    """Two door cells on this side of the room, as near the middle as the shape allows,
    and the floor cell inside the first one."""
    w, h = room.width, room.height
    if side in "NS":
        y, iy = (0, 1) if side == "N" else (h - 1, h - 2)
        spots = [([(x, y), (x + 1, y)], (x, iy)) for x in range(1, w - 2)]
        middle = w // 2 - 1
    else:
        x, ix = (0, 1) if side == "W" else (w - 1, w - 2)
        spots = [([(x, y), (x, y + 1)], (ix, y)) for y in range(1, h - 2)]
        middle = h // 2 - 1
    def ok(spot):
        cells, inner = spot
        step = (1, 0) if side in "NS" else (0, 1)
        second = (inner[0] + step[0], inner[1] + step[1])
        return room.is_floor(inner) and room.is_floor(second)
    good = [sp for sp in spots if ok(sp)]
    if not good:
        raise RoomError(f"no place for the {DOOR_IDS[side]} door")
    return min(good, key=lambda sp: (abs((sp[0][0][0] if side in "NS" else sp[0][0][1]) - middle), sp[0][0]))


def build_room(config: GenConfig, rng: random.Random) -> Room:
    r = config.room
    w, h = r.width, r.height
    template = r.template if isinstance(r.template, str) else rng.choice(r.template)
    for _ in range(SHAPE_TRIES):
        room = Room(template, w, h, _base(w, h), (0, 0))
        if template in ("octagon", "partition") and r.corner_cut:
            diagonal = _cut(room, r.corner_cut)
            if config.rules.diagonal_walls_reflect:
                for pos, corner in sorted(diagonal, key=lambda pc: (pc[0][1], pc[0][0])):
                    room.fixed_mirrors.append(Mirror("", pos, CORNER_FACING[corner], "static"))
        if template == "partition":
            _partition(room, rng)
        elif template in SHAPERS:
            SHAPERS[template](room, rng)
        floor = sum(row.count(Terrain.FLOOR) for row in room.terrain)
        if _connected(room) and floor >= 0.5 * (w - 2) * (h - 2):
            break
    else:
        raise RoomError(f"could not make a {template} room that holds together")

    for side in r.doors:
        cells, inner = _door_spot(room, side)
        room.doors[DOOR_IDS[side]] = set(cells)
        for x, y in cells:
            room.terrain[y][x] = Terrain.DOOR
        if side == r.entry:
            room.entry = inner
    if r.exit_door == "locked" or (r.exit_door == "either" and rng.random() < 0.5):
        room.exit = DOOR_IDS[rng.choice([s for s in r.doors if s != r.entry])]
    for _ in range(r.interior_walls):
        _add_wall(room, r.wall_length, rng)
    return room


def _ring(cells) -> set[Pos]:
    return {(x + dx, y + dy) for x, y in cells for dx in (-1, 0, 1) for dy in (-1, 0, 1)} - set(cells)


def _add_wall(room: Room, length: tuple[int, int], rng: random.Random) -> None:
    """Add one straight wall segment: a spur from the outer wall, or free-standing.

    The segment keeps a one-square gap from every other wall, door, mirror and the
    entry. A spur touches the outer wall only at its end. Each segment is a straight
    line touching at most the outer wall, so it can never close a loop and seal off
    part of the room."""
    w, h = room.width, room.height
    keep_clear = {room.entry} | {m.pos for m in room.fixed_mirrors}
    if room.statue is not None:
        keep_clear |= _ring([room.statue])
    for _ in range(WALL_TRIES):
        n = rng.randint(*length)
        if rng.random() < 0.5:  # spur from a side
            side = rng.choice("NESW")
            if side in "NS":
                x = rng.randint(2, w - 3)
                ys = range(1, 1 + n) if side == "N" else range(h - 2, h - 2 - n, -1)
                cells = [(x, y) for y in ys]
                anchor = {(x + dx, 0 if side == "N" else h - 1) for dx in (-1, 0, 1)}
            else:
                y = rng.randint(2, h - 3)
                xs = range(1, 1 + n) if side == "W" else range(w - 2, w - 2 - n, -1)
                cells = [(x, y) for x in xs]
                anchor = {(0 if side == "W" else w - 1, y + dy) for dy in (-1, 0, 1)}
        else:
            horizontal = rng.random() < 0.5
            x0, y0 = rng.randint(2, w - 3), rng.randint(2, h - 3)
            cells = [(x0 + i, y0) if horizontal else (x0, y0 + i) for i in range(n)]
            anchor = set()
        if not all(room.is_floor(p) and p not in keep_clear for p in cells):
            continue
        halo = _ring(cells)
        if any(room.terrain[y][x] is not Terrain.WALL for x, y in anchor):
            continue  # a spur must meet plain wall, not a door
        if not all(room.is_floor(p) and p not in keep_clear for p in halo - anchor):
            continue
        for x, y in cells:
            room.terrain[y][x] = Terrain.WALL
        room.interior_walls.append(tuple(cells))
        return
    raise RoomError("no room for the interior walls")
