"""Beam tracing (PLAN.md section 2.4) and the win condition (section 2.5)."""

from __future__ import annotations

from dataclasses import dataclass, field

from mirrorgen.board import Board, Terrain
from mirrorgen.geometry import Diag, Dir, Pos
from mirrorgen.rules import Rules


class TraceError(RuntimeError):
    """The step cap was reached: a bug, since the loop guard should stop every beam."""


@dataclass(frozen=True)
class Segment:
    """A straight run of beam from `start` to `end` (both cells are occupied)."""

    emitter_id: str
    colour: str
    start: Pos
    end: Pos
    dir: Dir


@dataclass
class BeamResult:
    cells: dict[Pos, set[tuple[str, str]]] = field(default_factory=dict)  # pos -> {(emitter_id, colour)}
    segments: list[Segment] = field(default_factory=list)
    lit: dict[str, str] = field(default_factory=dict)  # target id -> colour that lit it
    wrong_colour: set[str] = field(default_factory=set)
    triggered: set[str] = field(default_factory=set)  # trap ids
    decoys: dict[str, str] = field(default_factory=dict)  # decoy crystal id -> colour that lit it
    crossings: set[Pos] = field(default_factory=set)
    looped: bool = False
    ends: list[tuple[Pos, str]] = field(default_factory=list)  # where each head stopped, and why
    end_dirs: list[Dir] = field(default_factory=list)  # travel direction of each head when it stopped
    end_colours: list[str] = field(default_factory=list)  # colour of each head when it stopped


def _build_reflect_table() -> dict[tuple[Diag, Dir], Dir | None]:
    table: dict[tuple[Diag, Dir], Dir | None] = {}
    for facing in Diag:
        for travel in Dir:
            if travel.reverse in facing.components:
                (out,) = facing.components - {travel.reverse}
                table[(facing, travel)] = out
            else:
                table[(facing, travel)] = None
    return table


_REFLECT = _build_reflect_table()


def reflect(facing: Diag, travel: Dir) -> Dir | None:
    """The direction a beam leaves a one-sided mirror, or None if it hits the back."""
    return _REFLECT[(facing, travel)]


_SPLIT = {
    "/": {Dir.E: Dir.N, Dir.N: Dir.E, Dir.W: Dir.S, Dir.S: Dir.W},
    "\\": {Dir.E: Dir.S, Dir.S: Dir.E, Dir.W: Dir.N, Dir.N: Dir.W},
}
_STOPPING_TERRAIN = {Terrain.WALL: "wall", Terrain.PILLAR: "pillar", Terrain.DOOR: "door"}


def trace(board: Board) -> BeamResult:
    """Follow every beam. Plates that mirrors stand on are held down (`Board.live`)."""
    board = board.live()
    result = BeamResult()
    cells = result.cells
    cap = 4 * board.width * board.height * 4
    steps = 0
    visited: set[tuple[Pos, Dir, str, str]] = set()
    pending = [(e.pos, e.dir, e.colour, e.id) for e in board.emitters]
    emitter_at, crystals_at = board.emitter_at, board.crystals_at
    mirror_at, splitter_at, filters = board.mirror_at, board.splitter_at, board.filters
    raised = board.raised_platforms
    width, height = board.width, board.height
    terrain = board.terrain

    i = 0
    while i < len(pending):
        pos, d, colour, eid = pending[i]
        i += 1
        last = pos
        seg_start, seg_colour = pos, colour

        def close_segment(end: Pos) -> None:
            if end != seg_start:
                result.segments.append(Segment(eid, seg_colour, seg_start, end, d))

        while True:
            steps += 1
            if steps > cap:
                raise TraceError(f"trace exceeded its step cap of {cap}")
            p = (pos[0] + d.dx, pos[1] + d.dy)
            if not (0 <= p[0] < width and 0 <= p[1] < height):
                close_segment(last)
                result.ends.append((last, "edge"))
                result.end_dirs.append(d)
                result.end_colours.append(colour)
                break
            if p in emitter_at:
                close_segment(last)
                result.ends.append((p, "emitter"))
                result.end_dirs.append(d)
                result.end_colours.append(colour)
                break
            cs = crystals_at.get(p)
            if cs is not None:
                close_segment(last)
                for cr in cs:
                    if d in cr.faces:
                        if cr.role == "trap":
                            result.triggered.add(cr.id)
                        elif cr.role == "decoy":
                            if cr.colour is None or cr.colour == colour:
                                result.decoys[cr.id] = colour
                        elif cr.colour is None or cr.colour == colour:
                            result.lit[cr.id] = colour
                        else:
                            result.wrong_colour.add(cr.id)
                result.ends.append((p, "crystal"))
                result.end_dirs.append(d)
                result.end_colours.append(colour)
                break
            t = terrain[p[1]][p[0]]
            reason = _STOPPING_TERRAIN.get(t)
            if reason is None and t is Terrain.PLATFORM and p in raised:
                reason = "platform"
            if reason is not None:
                close_segment(last)
                result.ends.append((p, reason))
                result.end_dirs.append(d)
                result.end_colours.append(colour)
                break

            key = (p, d, colour, eid)
            if key in visited:
                close_segment(last)
                result.looped = True
                result.ends.append((p, "loop"))
                result.end_dirs.append(d)
                result.end_colours.append(colour)
                break
            visited.add(key)

            m = mirror_at.get(p)
            if m is not None:
                out = _REFLECT[(m.facing, d)]
                if out is None:
                    close_segment(last)
                    result.ends.append((p, "mirror_back"))
                    result.end_dirs.append(d)
                    result.end_colours.append(colour)
                    break
                cells.setdefault(p, set()).add((eid, colour))
                close_segment(p)
                d, seg_start, seg_colour = out, p, colour
                pos = last = p
                continue

            if t is Terrain.FILTER:
                new_colour = filters[p]
                if new_colour != colour:
                    cells.setdefault(p, set()).add((eid, new_colour))
                    close_segment(p)
                    colour, seg_start, seg_colour = new_colour, p, new_colour
                    pos = last = p
                    continue

            cells.setdefault(p, set()).add((eid, colour))
            s = splitter_at.get(p)
            if s is not None:
                pending.append((p, _SPLIT[s.orient][d], colour, eid))
            pos = last = p

    for p, who in cells.items():
        if len({eid for eid, _ in who}) > 1:
            result.crossings.add(p)
    return result


def is_solved(board: Board, rules: Rules | None = None, plates_held: frozenset[str] = frozenset()) -> bool:
    """Does this layout win? `plates_held` are the plates a player stands on."""
    rules = rules or Rules()
    if len(plates_held) > rules.max_players_on_plates:
        return False
    result = trace(board.apply_plates(plates_held))
    if result.triggered:
        return False
    targets = [c.id for c in board.crystals if c.role == "target"]
    if any(t not in result.lit for t in targets):
        return False
    if rules.beam_crossing == "forbidden" and result.crossings:
        return False
    return True
