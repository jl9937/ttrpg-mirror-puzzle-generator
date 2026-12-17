"""Terrain, pieces, the immutable Board, and the ASCII map format (PLAN.md section 5)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from functools import cached_property
from typing import Any, Literal, Mapping

from mirrorgen.geometry import Diag, Dir, Pos, label_to_pos, pos_to_label


class ParseError(ValueError):
    """A map or pieces table could not be parsed. The message names the cell."""


class Terrain(Enum):
    FLOOR = "."
    WALL = "#"
    PILLAR = "o"
    PIT = "_"
    GLASS = "="
    FILTER = "$"
    PLATE = "+"
    PLATFORM = "&"
    DOOR = "%"


_TERRAIN_BY_CHAR = {t.value: t for t in Terrain}
_EMITTER_CHARS = {"^": Dir.N, ">": Dir.E, "v": Dir.S, "<": Dir.W}
_CHAR_BY_EMITTER = {d: c for c, d in _EMITTER_CHARS.items()}
# 'o' (pillar) and 'v' (emitter) are taken, so they cannot be mirror letters.
_RESERVED_LETTERS = {"o", "v"}

MIRROR_KINDS = ("movable", "track", "pivot", "static", "reflective_wall")


@dataclass(frozen=True)
class Emitter:
    id: str
    pos: Pos
    dir: Dir
    colour: str = "green"


@dataclass(frozen=True)
class Mirror:
    id: str
    pos: Pos
    facing: Diag
    kind: str = "movable"
    track: frozenset[Pos] | None = None
    turnable: bool = True  # can the party turn it by hand (PLAN section 2, Mirror kinds)


@dataclass(frozen=True)
class Splitter:
    id: str
    pos: Pos
    orient: Literal["/", "\\"]


@dataclass(frozen=True)
class Crystal:
    id: str
    pos: Pos
    role: Literal["target", "trap", "decoy"]  # a decoy lights up but does nothing
    faces: frozenset[Dir]
    colour: str | None = None
    opens: str | None = None


@dataclass(frozen=True)
class Effect:
    """kind is rotate_mirror, raise_platform, lower_platform or open_door.

    target is a mirror id, a platform cell label or a door id. steps is only used
    by rotate_mirror (clockwise quarter turns).
    """

    kind: str
    target: str
    steps: int = 1


@dataclass(frozen=True)
class Plate:
    id: str
    pos: Pos
    effects: tuple[Effect, ...] = ()


@dataclass(frozen=True)
class Enemy:
    id: str
    pos: Pos
    kind: str = ""


@dataclass(frozen=True)
class Board:
    width: int
    height: int
    terrain: tuple[tuple[Terrain, ...], ...]  # terrain[y][x]
    entry: Pos
    emitters: tuple[Emitter, ...] = ()
    mirrors: Mapping[str, Mirror] = field(default_factory=dict)
    splitters: tuple[Splitter, ...] = ()
    crystals: tuple[Crystal, ...] = ()
    filters: Mapping[Pos, str] = field(default_factory=dict)
    plates: tuple[Plate, ...] = ()
    doors: Mapping[str, frozenset[Pos]] = field(default_factory=dict)
    enemies: tuple[Enemy, ...] = ()
    raised_platforms: frozenset[Pos] = frozenset()
    open_doors: frozenset[str] = frozenset()
    applied_plates: frozenset[str] = frozenset()  # plates whose effects this board already shows

    # --- lookups (cached: a Board never changes) ---------------------------

    @cached_property
    def emitter_at(self) -> dict[Pos, Emitter]:
        return {e.pos: e for e in self.emitters}

    @cached_property
    def mirror_at(self) -> dict[Pos, Mirror]:
        """Mirrors standing in the room. A mirror that fell into a pit is not one of them."""
        return {m.pos: m for m in self.mirrors.values() if self.terrain_at(m.pos) is not Terrain.PIT}

    @cached_property
    def fallen_mirrors(self) -> frozenset[str]:
        """Mirrors pushed into a pit: lost for good."""
        return frozenset(m.id for m in self.mirrors.values() if self.terrain_at(m.pos) is Terrain.PIT)

    @cached_property
    def pressed_plates(self) -> frozenset[str]:
        """Plates a mirror stands on, which holds them down."""
        at = {m.pos for m in self.mirror_at.values()}
        return frozenset(p.id for p in self.plates if p.pos in at)

    @cached_property
    def plate_at(self) -> dict[Pos, Plate]:
        return {p.pos: p for p in self.plates}

    @cached_property
    def splitter_at(self) -> dict[Pos, Splitter]:
        return {s.pos: s for s in self.splitters}

    @cached_property
    def crystals_at(self) -> dict[Pos, tuple[Crystal, ...]]:
        out: dict[Pos, list[Crystal]] = {}
        for c in self.crystals:
            out.setdefault(c.pos, []).append(c)
        return {p: tuple(cs) for p, cs in out.items()}

    @cached_property
    def door_at(self) -> dict[Pos, str]:
        return {p: did for did, cells in self.doors.items() for p in cells}

    def in_bounds(self, pos: Pos) -> bool:
        return 0 <= pos[0] < self.width and 0 <= pos[1] < self.height

    def terrain_at(self, pos: Pos) -> Terrain:
        return self.terrain[pos[1]][pos[0]]

    # --- predicates -----------------------------------------------------------
    # Both predicates look at terrain and *fixed* pieces only. Movable and track
    # mirrors are ignored: they move, so callers track their occupancy themselves.

    def _has_fixed_piece(self, pos: Pos) -> bool:
        if pos in self.emitter_at or pos in self.splitter_at or pos in self.crystals_at:
            return True
        m = self.mirror_at.get(pos)
        return m is not None and m.kind in ("static", "reflective_wall")

    def can_hold_mirror(self, pos: Pos) -> bool:
        """A mirror may stand here and work: floor or a pressure plate (which it holds down),
        with no fixed piece on it."""
        if not self.in_bounds(pos) or self.terrain_at(pos) not in (Terrain.FLOOR, Terrain.PLATE):
            return False
        return not self._has_fixed_piece(pos)

    def can_take_mirror(self, pos: Pos) -> bool:
        """A mirror may be pushed here: where it can stand, or into a pit (where it is lost)."""
        return self.can_hold_mirror(pos) or (self.in_bounds(pos) and self.terrain_at(pos) is Terrain.PIT)

    def is_pit(self, pos: Pos) -> bool:
        return self.in_bounds(pos) and self.terrain_at(pos) is Terrain.PIT

    def is_walkable(self, pos: Pos) -> bool:
        """People can walk here right now (ignoring movable mirrors)."""
        if not self.in_bounds(pos):
            return False
        t = self.terrain_at(pos)
        if t is Terrain.PLATFORM:
            ok = pos not in self.raised_platforms
        elif t is Terrain.DOOR:
            ok = self.door_at.get(pos) in self.open_doors
        else:
            ok = t in (Terrain.FLOOR, Terrain.PLATE)
        return ok and not self._has_fixed_piece(pos)

    # --- derived boards ---------------------------------------------------------

    def with_mirror(self, id: str, *, pos: Pos | None = None, facing: Diag | None = None) -> Board:
        old = self.mirrors[id]
        new = replace(old, pos=old.pos if pos is None else pos, facing=old.facing if facing is None else facing)
        return replace(self, mirrors={**self.mirrors, id: new})

    def without_mirrors(self, ids) -> Board:
        gone = set(ids)
        return replace(self, mirrors={i: m for i, m in self.mirrors.items() if i not in gone})

    def live(self) -> Board:
        """The board with the plates that mirrors stand on held down. Use it for anything
        that looks at the room as it is right now (the beam, where people can walk); never
        move mirrors on a live board."""
        return self.apply_plates(self.pressed_plates)

    def apply_plates(self, held: frozenset[str]) -> Board:
        """The board as it is while the plates with these ids are held. A plate already
        applied to this board is not applied again."""
        held = frozenset(held) - self.applied_plates
        if not held:
            return self
        mirrors = dict(self.mirrors)
        raised = set(self.raised_platforms)
        opened = set(self.open_doors)
        for plate in sorted((p for p in self.plates if p.id in held), key=lambda p: p.id):
            for eff in plate.effects:
                if eff.kind == "rotate_mirror":
                    m = mirrors[eff.target]
                    facing = m.facing
                    for _ in range(eff.steps % 4):
                        facing = facing.cw
                    mirrors[eff.target] = replace(m, facing=facing)
                elif eff.kind == "raise_platform":
                    raised.add(label_to_pos(eff.target))
                elif eff.kind == "lower_platform":
                    raised.discard(label_to_pos(eff.target))
                elif eff.kind == "open_door":
                    opened.add(eff.target)
        return replace(self, mirrors=mirrors, raised_platforms=frozenset(raised), open_doors=frozenset(opened),
                       applied_plates=self.applied_plates | held)


# ---------------------------------------------------------------------------
# ASCII format
# ---------------------------------------------------------------------------


def _parse_faces(raw: Any, where: str) -> frozenset[Dir]:
    letters = list(raw) if isinstance(raw, (str, list, tuple, set, frozenset)) else None
    if not letters:
        raise ParseError(f"{where}: crystal needs a non-empty 'faces'")
    faces = set()
    for ch in letters:
        try:
            faces.add(Dir[str(ch).upper()])
        except KeyError:
            raise ParseError(f"{where}: bad face {ch!r}, expected N, E, S or W") from None
    return frozenset(faces)


def _parse_effect(raw: Mapping[str, Any], where: str) -> Effect:
    kinds = [k for k in raw if k in ("rotate_mirror", "raise_platform", "lower_platform", "open_door")]
    if len(kinds) != 1:
        raise ParseError(f"{where}: plate effect {dict(raw)!r} needs exactly one effect kind")
    return Effect(kinds[0], str(raw[kinds[0]]), int(raw.get("steps", 1)))


def parse_ascii(text: str, pieces: Mapping[str, Any] | None = None) -> Board:
    pieces = dict(pieces or {})
    lines = text.strip("\n").split("\n")
    height = len(lines)
    width = len(lines[0])
    for y, line in enumerate(lines):
        if len(line) != width:
            raise ParseError(
                f"ragged rows: row {y + 1} (starting at {pos_to_label((0, y))}) has {len(line)} cells, expected {width}"
            )

    def check_label(label: str, what: str) -> Pos:
        try:
            pos = label_to_pos(label)
        except ValueError as exc:
            raise ParseError(f"{what}: {exc}") from None
        if not (0 <= pos[0] < width and 0 <= pos[1] < height):
            raise ParseError(f"{what}: cell {label} is outside the {width}x{height} map")
        return pos

    mirror_specs: dict[str, Any] = {}
    cell_specs: dict[Pos, Any] = {}
    for key, spec in pieces.items():
        if key in ("enemies", "doors"):
            continue
        if len(key) == 1 and key.isalpha():
            mirror_specs[key] = spec
        else:
            cell_specs[check_label(key, f"pieces table key {key!r}")] = spec

    terrain: list[list[Terrain]] = []
    emitters: list[Emitter] = []
    mirrors: dict[str, Mirror] = {}
    splitters: list[Splitter] = []
    crystals: list[Crystal] = []
    filters: dict[Pos, str] = {}
    plates: list[Plate] = []
    raised: set[Pos] = set()
    entry: Pos | None = None

    for y, line in enumerate(lines):
        row: list[Terrain] = []
        for x, ch in enumerate(line):
            pos = (x, y)
            label = pos_to_label(pos)
            spec = cell_specs.get(pos, {})
            t = Terrain.FLOOR
            if ch in _TERRAIN_BY_CHAR:
                t = _TERRAIN_BY_CHAR[ch]
                if t is Terrain.FILTER:
                    if "filter" not in spec:
                        raise ParseError(f"{label}: filter '$' needs a pieces entry {{'filter': colour}}")
                    filters[pos] = str(spec["filter"])
                elif t is Terrain.PLATE:
                    effects = tuple(_parse_effect(e, label) for e in spec.get("plate", ()))
                    plates.append(Plate(label, pos, effects))
                elif t is Terrain.PLATFORM:
                    state = spec.get("platform", "lowered")
                    if state not in ("raised", "lowered"):
                        raise ParseError(f"{label}: platform state must be 'raised' or 'lowered', got {state!r}")
                    if state == "raised":
                        raised.add(pos)
            elif ch == "@":
                if entry is not None:
                    raise ParseError(f"{label}: duplicate party entry '@' (first at {pos_to_label(entry)})")
                entry = pos
            elif ch in _EMITTER_CHARS:
                emitters.append(Emitter(label, pos, _EMITTER_CHARS[ch], spec.get("colour", "green")))
            elif ch in "/\\":
                splitters.append(Splitter(label, pos, ch))  # type: ignore[arg-type]
            elif ch == "!":
                crystals.append(Crystal(label, pos, "trap", frozenset(Dir)))
            elif ch == "*":
                entries = spec.get("crystals")
                if not entries:
                    raise ParseError(f"{label}: crystal '*' needs a pieces entry with 'crystals'")
                seen: set[Dir] = set()
                for i, raw in enumerate(entries):
                    role = raw.get("role")
                    if role not in ("target", "trap", "decoy"):
                        raise ParseError(f"{label}: crystal role must be 'target', 'trap' or 'decoy', got {role!r}")
                    faces = _parse_faces(raw.get("faces"), label)
                    if faces & seen:
                        raise ParseError(f"{label}: crystals in one cell have overlapping faces")
                    seen |= faces
                    cid = raw.get("id") or (label if len(entries) == 1 else f"{label}/{i}")
                    crystals.append(Crystal(cid, pos, role, faces, raw.get("colour"), raw.get("opens")))
            elif ch.isalpha() and ch not in _RESERVED_LETTERS:
                mspec = mirror_specs.get(ch)
                if mspec is None or "facing" not in mspec:
                    raise ParseError(f"{label}: mirror '{ch}' has no facing in the pieces table")
                if ch in mirrors:
                    raise ParseError(f"{label}: mirror letter '{ch}' is already used at {pos_to_label(mirrors[ch].pos)}")
                try:
                    facing = Diag[str(mspec["facing"]).upper()]
                except KeyError:
                    raise ParseError(f"{label}: bad facing {mspec['facing']!r} for mirror '{ch}'") from None
                kind = mspec.get("kind", "movable" if ch.isupper() else "static")
                allowed = ("movable", "track", "pivot") if ch.isupper() else ("static", "reflective_wall")
                if kind not in allowed:
                    raise ParseError(f"{label}: mirror '{ch}' cannot be kind {kind!r} (allowed: {', '.join(allowed)})")
                track = None
                if kind == "track":
                    track = frozenset(check_label(c, f"{label}: track of mirror '{ch}'") for c in mspec.get("track", ()))
                    if pos not in track:
                        raise ParseError(f"{label}: the track of mirror '{ch}' does not include its start cell")
                if kind == "pivot":
                    track = frozenset({pos})  # it turns where it stands
                turnable = kind == "pivot" or (ch.isupper() and bool(mspec.get("turnable", True)))
                mirrors[ch] = Mirror(ch, pos, facing, kind, track, turnable)
            else:
                raise ParseError(f"{label}: unknown character {ch!r}")
            row.append(t)
        terrain.append(row)

    if entry is None:
        raise ParseError("no party entry '@' on the map")

    doors: dict[str, frozenset[Pos]] = {}
    for did, labels in pieces.get("doors", {}).items():
        cells = []
        for lab in labels:
            p = check_label(lab, f"door {did!r}")
            if terrain[p[1]][p[0]] is not Terrain.DOOR:
                raise ParseError(f"{lab}: door {did!r} must be on a '%' cell")
            cells.append(p)
        doors[did] = frozenset(cells)

    for plate in plates:
        for eff in plate.effects:
            ok = (
                eff.target in mirrors
                if eff.kind == "rotate_mirror"
                else eff.target in doors
                if eff.kind == "open_door"
                else _is_platform(eff.target, terrain)
            )
            if not ok:
                raise ParseError(f"{plate.id}: plate effect {eff.kind} refers to unknown target {eff.target!r}")

    enemies = tuple(
        Enemy(f"E{i + 1}", check_label(e["pos"], f"enemy {i + 1}"), e.get("kind", ""))
        for i, e in enumerate(pieces.get("enemies", ()))
    )
    return Board(
        width=width,
        height=height,
        terrain=tuple(tuple(r) for r in terrain),
        entry=entry,
        emitters=tuple(emitters),
        mirrors=mirrors,
        splitters=tuple(splitters),
        crystals=tuple(crystals),
        filters=filters,
        plates=tuple(plates),
        doors=doors,
        enemies=enemies,
        raised_platforms=frozenset(raised),
    )


def _is_platform(label: str, terrain: list[list[Terrain]]) -> bool:
    try:
        x, y = label_to_pos(label)
        return terrain[y][x] is Terrain.PLATFORM
    except (ValueError, IndexError):
        return False


def to_ascii(board: Board) -> str:
    rows = []
    for y in range(board.height):
        chars = []
        for x in range(board.width):
            pos = (x, y)
            if pos in board.emitter_at:
                ch = _CHAR_BY_EMITTER[board.emitter_at[pos].dir]
            elif pos in board.mirror_at:
                ch = board.mirror_at[pos].id
            elif pos in board.splitter_at:
                ch = board.splitter_at[pos].orient
            elif pos in board.crystals_at:
                cs = board.crystals_at[pos]
                bang = len(cs) == 1 and cs[0].role == "trap" and cs[0].faces == frozenset(Dir)
                ch = "!" if bang else "*"
            elif pos == board.entry:
                ch = "@"
            else:
                ch = board.terrain_at(pos).value
            chars.append(ch)
        rows.append("".join(chars))
    return "\n".join(rows)
