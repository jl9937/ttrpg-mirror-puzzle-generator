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


@dataclass
class Room:
    width: int
    height: int
    terrain: list[list[Terrain]]  # terrain[y][x]
    entry: Pos
    doors: dict[str, set[Pos]] = field(default_factory=dict)
    fixed_mirrors: list[Mirror] = field(default_factory=list)  # reflective walls
    partition_x: int | None = None
    statue: Pos | None = None  # the target's cell, in the partition
    statue_face: Dir | None = None  # travel direction that lights it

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
    return room
