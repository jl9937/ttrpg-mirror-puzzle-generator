"""Room shapes for the generator: rectangle, octagon (cut corners), partition (a
middle wall with reflective ends and a statue holding the target, like the Hall)."""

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
    width: int
    height: int
    terrain: list[list[Terrain]]  # terrain[y][x]
    entry: Pos
    exit: str = ""  # id of the locked door the target opens ("" if the doors are open); never the entry door
    doors: dict[str, set[Pos]] = field(default_factory=dict)
    fixed_mirrors: list[Mirror] = field(default_factory=list)  # reflective walls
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


def build_room(config: GenConfig, rng: random.Random) -> Room:
    r = config.room
    w, h = r.width, r.height
    terrain = [[Terrain.WALL if x in (0, w - 1) or y in (0, h - 1) else Terrain.FLOOR for x in range(w)] for y in range(h)]
    cx, cy = w // 2, h // 2
    door_cells = {
        "N": [(cx - 1, 0), (cx, 0)],
        "S": [(cx - 1, h - 1), (cx, h - 1)],
        "W": [(0, cy - 1), (0, cy)],
        "E": [(w - 1, cy - 1), (w - 1, cy)],
    }
    inside = {"N": (cx - 1, 1), "S": (cx - 1, h - 2), "W": (1, cy - 1), "E": (w - 2, cy - 1)}
    room = Room(w, h, terrain, inside[r.entry])
    for side in r.doors:
        room.doors[DOOR_IDS[side]] = set(door_cells[side])
        for x, y in door_cells[side]:
            terrain[y][x] = Terrain.DOOR
    if r.exit_door == "locked" or (r.exit_door == "either" and rng.random() < 0.5):
        room.exit = DOOR_IDS[rng.choice([s for s in r.doors if s != r.entry])]

    if r.template in ("octagon", "partition") and r.corner_cut:
        diagonal = _cut(room, r.corner_cut)
        if config.rules.diagonal_walls_reflect:
            for pos, corner in sorted(diagonal, key=lambda pc: (pc[0][1], pc[0][0])):
                room.fixed_mirrors.append(Mirror("", pos, CORNER_FACING[corner], "reflective_wall"))

    if r.template == "partition":
        x = rng.randint(w // 3, 2 * w // 3 - 1)
        for y in range(4, h - 4):
            terrain[y][x] = Terrain.WALL
        side = rng.choice([1, -1])  # which side the reflective ends stand on
        top, bottom = (Diag.SE, Diag.NE) if side == 1 else (Diag.SW, Diag.NW)
        room.fixed_mirrors.append(Mirror("", (x + side, 3), top, "reflective_wall"))
        room.fixed_mirrors.append(Mirror("", (x + side, h - 4), bottom, "reflective_wall"))
        room.partition_x = x
        room.statue = (x, cy)
        room.statue_face = rng.choice([Dir.E, Dir.W])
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
