"""Black-and-white SVG battle maps (PLAN.md section 7).

Each piece is a <g> with a class (`mirror`, `pillar`, `crystal target`, `ghost`, ...)
so the output is easy to test and to restyle. Output is deterministic.
"""

from __future__ import annotations

import re
from xml.sax.saxutils import escape, quoteattr

from mirrorgen.beam import BeamResult, trace
from mirrorgen.board import Board, Crystal, Emitter, Mirror, Terrain
from dataclasses import replace

from mirrorgen.geometry import Diag, Dir, Pos, pos_to_label

CELL = 32
MARGIN = 40  # room for the grid labels, top and left
PAD = 12  # right and bottom
INSET = 3  # mirror triangles sit this far inside their cell
DASHES = ["", "8 4", "2 4", "10 3 2 3", "4 4"]  # one per beam colour; green (solid) first


def _n(v: float) -> str:
    return f"{v:g}" if v != int(v) else str(int(v))


def _xy(pos: Pos) -> tuple[float, float]:
    return MARGIN + pos[0] * CELL, MARGIN + pos[1] * CELL


def _centre(pos: Pos) -> tuple[float, float]:
    x, y = _xy(pos)
    return x + CELL / 2, y + CELL / 2


def _attrs(**kw) -> str:
    return "".join(f" {k.rstrip('_').replace('_', '-')}={quoteattr(_n(v) if isinstance(v, float | int) and not isinstance(v, bool) else str(v))}" for k, v in kw.items())


def _el(tag: str, **kw) -> str:
    return f"<{tag}{_attrs(**kw)}/>"


def _corners(pos: Pos, inset: float) -> dict[str, tuple[float, float]]:
    x, y = _xy(pos)
    a, b = inset, CELL - inset
    return {"NW": (x + a, y + a), "NE": (x + b, y + a), "SW": (x + a, y + b), "SE": (x + b, y + b)}


_OPPOSITE = {"N": "S", "S": "N", "E": "W", "W": "E"}


def _triangle(pos: Pos, facing: Diag) -> tuple[list[tuple[float, float]], tuple[tuple[float, float], tuple[float, float]]]:
    """Points of the pillar triangle and its mirror face (the long side), which looks
    toward `facing`. The right angle sits in the opposite corner."""
    v, h = facing.name[0], facing.name[1]
    c = _corners(pos, INSET)
    right = c[_OPPOSITE[v] + _OPPOSITE[h]]
    end1, end2 = c[_OPPOSITE[v] + h], c[v + _OPPOSITE[h]]
    face = tuple(sorted([end1, end2]))  # left end first, for stable output
    return [right, end1, end2], face


def _points(pts) -> str:
    return " ".join(f"{_n(x)},{_n(y)}" for x, y in pts)


def _star(cx: float, cy: float, r: float) -> str:
    import math

    pts = []
    for i in range(10):
        rad = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((round(cx + rad * math.cos(a), 2), round(cy + rad * math.sin(a), 2)))
    return _points(pts)


def _padlock(px: float, py: float) -> str:
    cx = px + CELL / 2
    return (_el("rect", x=cx - 6, y=py + CELL / 2 - 2, width=12, height=10, fill="#fff")
            + f'<path d="M{_n(cx - 4)},{_n(py + CELL / 2 - 2)} v-4 a4,4 0 0 1 8,0 v4" fill="none" stroke="#fff" stroke-width="2"/>')


def _abbr(colour: str) -> str:
    """Two letters for a colour (Gr green, Go gold, Re red, Bl blue): one letter would mix up gold and green."""
    return colour[:2].capitalize()


def _letter(px: float, py: float, colour: str | None, fill: str = "#000") -> str:
    """A colour's two letters, in a cell's bottom-right corner."""
    if not colour:
        return ""
    return (f'<text x="{_n(px + CELL - 3)}" y="{_n(py + CELL - 3)}" font-family="sans-serif" font-size="9" '
            f'font-weight="bold" text-anchor="end" fill="{fill}">{escape(_abbr(colour))}</text>')


def _cell_svg(t: Terrain, pos: Pos, *, colour: str | None = None, raised: bool = False, door: tuple = ("plain",)) -> str:
    """One terrain square. `door` is ("exit", open, colour), ("gate", open) or ("plain",)."""
    px, py = _xy(pos)
    if t is Terrain.WALL:
        return _el("rect", x=px, y=py, width=CELL, height=CELL, fill="#000")
    if t is Terrain.DOOR and door[0] == "exit":
        _, opened, dcolour = door
        tag = f' data-colour="{escape(dcolour)}"' if dcolour else ""
        if opened:
            return (f'<g class="door exit open"{tag}>{_el("rect", x=px + 1, y=py + 1, width=CELL - 2, height=CELL - 2, fill="#fff", stroke="#000", stroke_dasharray="3 3")}'
                    f'{_letter(px, py, dcolour)}</g>')
        return f'<g class="door exit locked"{tag}>{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="#555")}{_padlock(px, py)}{_letter(px, py, dcolour, "#fff")}</g>'
    if t is Terrain.DOOR and door[0] == "gate":
        if door[1]:
            return (f'<g class="door gate open">{_el("rect", x=px + 1, y=py + 1, width=CELL - 2, height=CELL - 2, fill="#fff", stroke="#000", stroke_dasharray="3 3")}'
                    f'{_el("line", x1=px + 4, y1=py + 4, x2=px + CELL - 4, y2=py + 4, stroke="#000", stroke_width=2)}</g>')
        bars = "".join(_el("line", x1=px + k, y1=py + 2, x2=px + k, y2=py + CELL - 2, stroke="#fff", stroke_width=2) for k in (8, 16, 24))
        return f'<g class="door gate closed">{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="#555")}{bars}</g>'
    if t is Terrain.DOOR:
        return (f'<g class="door">{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="#888")}'
                f'{_el("line", x1=px + 4, y1=py + CELL / 2, x2=px + CELL - 4, y2=py + CELL / 2, stroke="#fff", stroke_width=2)}</g>')
    if t is Terrain.PIT:
        return f'<g class="pit">{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="url(#hatch)", stroke="#000")}</g>'
    if t is Terrain.GLASS:
        return (f'<g class="glass">{_el("rect", x=px + 5, y=py + 5, width=CELL - 10, height=CELL - 10, fill="#f2f2f2", stroke="#000")}'
                f'{_el("rect", x=px + 9, y=py + 9, width=CELL - 18, height=CELL - 18, fill="none", stroke="#000")}</g>')
    if t is Terrain.FILTER:
        colour = colour or "?"
        return (f'<g class="filter" data-colour={quoteattr(colour)}>'
                f'{_el("rect", x=px + 4, y=py + 4, width=CELL - 8, height=CELL - 8, fill="#fff", stroke="#000", stroke_dasharray="2 2")}'
                f'<text x="{_n(px + CELL / 2)}" y="{_n(py + CELL / 2 + 4)}" font-family="sans-serif" font-size="10" text-anchor="middle">{escape(_abbr(colour))}</text></g>')
    if t is Terrain.PLATE:
        return f'<g class="plate">{_el("rect", x=px + 8, y=py + 8, width=CELL - 16, height=CELL - 16, fill="#fff", stroke="#000", stroke_width=1.5)}</g>'
    if t is Terrain.PLATFORM:
        return (f'<g class="platform{" raised" if raised else ""}">'
                f'{_el("rect", x=px + 3, y=py + 3, width=CELL - 6, height=CELL - 6, fill="#999" if raised else "#fff", stroke="#000", stroke_dasharray="4 2")}</g>')
    if t is Terrain.PILLAR:  # a stone pillar is drawn like a wall square: it blocks the same things
        return f'<g class="pillar">{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="#000")}</g>'
    return ""


def _door_states(board: Board, beam: BeamResult) -> dict[str, tuple]:
    """Exit doors (open once a target crystal that opens them is lit) and gates (open while their plate is held)."""
    states: dict[str, tuple] = {}
    for c in board.crystals:
        if c.role == "target" and c.opens:
            _, was_open, _ = states.get(c.opens, ("exit", False, None))
            states[c.opens] = ("exit", was_open or c.id in beam.lit, c.colour)
    for did in board.doors:
        if did not in states and did.startswith("gate"):
            states[did] = ("gate", did in board.open_doors)
    return states


def _terrain(board: Board, out: list[str], beam: BeamResult) -> None:
    states = _door_states(board, beam)
    door_at = board.door_at
    for y in range(board.height):
        for x in range(board.width):
            pos = (x, y)
            svg = _cell_svg(board.terrain[y][x], pos, colour=board.filters.get(pos), raised=pos in board.raised_platforms,
                            door=states.get(door_at.get(pos), ("plain",)))
            if svg:
                out.append(svg)


def _grid(board: Board, out: list[str]) -> None:
    w, h = board.width * CELL, board.height * CELL
    lines = []
    for x in range(board.width + 1):
        lines.append(_el("line", x1=MARGIN + x * CELL, y1=MARGIN, x2=MARGIN + x * CELL, y2=MARGIN + h))
    for y in range(board.height + 1):
        lines.append(_el("line", x1=MARGIN, y1=MARGIN + y * CELL, x2=MARGIN + w, y2=MARGIN + y * CELL))
    out.append(f'<g class="grid" stroke="#bbb" stroke-width="0.5">{"".join(lines)}</g>')
    labels = []
    for x in range(board.width):
        labels.append(f'<text x="{_n(MARGIN + x * CELL + CELL / 2)}" y="{_n(MARGIN - 10)}" text-anchor="middle">{pos_to_label((x, 0))[:-1]}</text>')
    for y in range(board.height):
        labels.append(f'<text x="{_n(MARGIN - 8)}" y="{_n(MARGIN + y * CELL + CELL / 2 + 4)}" text-anchor="end">{y + 1}</text>')
    out.append(f'<g class="labels" font-family="sans-serif" font-size="11">{"".join(labels)}</g>')


def _tracks(board: Board, out: list[str]) -> None:
    for m in sorted(board.mirrors.values(), key=lambda m: m.id):
        if m.track:
            rects = "".join(_el("rect", x=_xy(p)[0] + 1.5, y=_xy(p)[1] + 1.5, width=CELL - 3, height=CELL - 3, fill="none", stroke="#000", stroke_dasharray="1 3")
                            for p in sorted(m.track, key=lambda p: (p[1], p[0])))
            out.append(f'<g class="track" data-id={quoteattr(m.id)}>{rects}</g>')


def _beam(board: Board, beam: BeamResult, out: list[str]) -> list[str]:
    colours = sorted({s.colour for s in beam.segments} | {e.colour for e in board.emitters}, key=lambda c: (c != "green", c))
    dash = {c: DASHES[i % len(DASHES)] for i, c in enumerate(colours)}
    lines = []
    for s in beam.segments:
        (x1, y1), (x2, y2) = _centre(s.start), _centre(s.end)
        extra = {"stroke_dasharray": dash[s.colour]} if dash[s.colour] else {}
        lines.append(_el("line", x1=x1, y1=y1, x2=x2, y2=y2, **extra))
    for (pos, _why), d in zip(beam.ends, beam.end_dirs):
        prev = (pos[0] - d.dx, pos[1] - d.dy)
        (x1, y1) = _centre(prev)
        x2, y2 = x1 + d.dx * CELL / 2, y1 + d.dy * CELL / 2
        lines.append(_el("line", x1=x1, y1=y1, x2=x2, y2=y2))
    out.append(f'<g class="beam" stroke="#000" stroke-width="3" stroke-linecap="round">{"".join(lines)}</g>')
    return dash  # colour -> dash pattern ("" = solid), for the legend


def _fallen(m) -> str:
    """A mirror that fell into a pit: a broken outline and a cross, lost for good."""
    pts, _ = _triangle(m.pos, m.facing)
    cx, cy = _centre(m.pos)
    body = _el("polygon", points=_points(pts), fill="none", stroke="#000", stroke_dasharray="2 2")
    cross = (_el("line", x1=cx - 7, y1=cy - 7, x2=cx + 7, y2=cy + 7, stroke="#000", stroke_width=2)
             + _el("line", x1=cx - 7, y1=cy + 7, x2=cx + 7, y2=cy - 7, stroke="#000", stroke_width=2))
    text = f'<text x="{_n(cx + 9)}" y="{_n(cy - 6)}" font-family="sans-serif" font-size="10" font-weight="bold">{escape(m.id)}</text>'
    return f'<g class="mirror fallen" data-id={quoteattr(m.id)}>{body}{cross}{text}</g>'


def _splitter_svg(pos: Pos, orient: str) -> str:
    c = _corners(pos, 5)
    a, b = (c["SW"], c["NE"]) if orient == "/" else (c["NW"], c["SE"])
    return _el("line", x1=a[0], y1=a[1], x2=b[0], y2=b[1], stroke="#000", stroke_width=1.5, stroke_dasharray="5 2")


def _mirror(board: Board, m, out: list[str], cls: str = "mirror", **style) -> None:
    pts, (a, b) = _triangle(m.pos, m.facing)
    kind = m.kind
    if cls != "ghost" and board.is_pit(m.pos):
        out.append(_fallen(m))
        return
    if cls == "ghost":
        body = _el("polygon", points=_points(pts), fill="none", stroke="#777", stroke_dasharray="3 3")
        face = _el("line", class_="face", x1=a[0], y1=a[1], x2=b[0], y2=b[1], stroke="#777", stroke_width=2, stroke_dasharray="3 3")
        out.append(f'<g class="ghost" data-id={quoteattr(m.id)}>{body}{face}</g>')
        return
    if kind == "reflective_wall":
        # a wall with a mirrored face: black body (the triangle) and a thick mirror line
        body = _el("polygon", points=_points(pts), fill="#000")
        face = _el("line", class_="face", x1=a[0], y1=a[1], x2=b[0], y2=b[1], stroke="#000", stroke_width=4, stroke_linecap="round")
        out.append(f'<g class="reflective-wall" data-id={quoteattr(m.id)} data-facing="{m.facing.name}">{body}{face}</g>')
        return
    fill = "#bbb" if kind == "static" else "#fff"
    body = _el("polygon", points=_points(pts), fill=fill, stroke="#000", stroke_width=1)
    face = _el("line", class_="face", x1=a[0], y1=a[1], x2=b[0], y2=b[1], stroke="#000", stroke_width=4, stroke_linecap="round")
    tx = (pts[0][0] * 2 + pts[1][0] + pts[2][0]) / 4  # towards the right-angle corner
    ty = (pts[0][1] * 2 + pts[1][1] + pts[2][1]) / 4 + 4
    text = f'<text x="{_n(round(tx, 2))}" y="{_n(round(ty, 2))}" font-family="sans-serif" font-size="11" font-weight="bold" text-anchor="middle">{escape(m.id)}</text>'
    extra = _turn_mark(m) if kind in ("movable", "track", "pivot") and m.turnable else ""
    turn_cls = " turnable" if extra else ""
    out.append(f'<g class="mirror {kind}{turn_cls}" data-id={quoteattr(m.id)} data-facing="{m.facing.name}">{body}{face}{text}{extra}</g>')


def _turn_mark(m) -> str:
    """A small turning arrow in the mirror's square: the party can turn this one. A pivot
    mirror (turns in place, never pushed) also gets a pin at its centre."""
    px, py = _xy(m.pos)
    (rx, ry), _, _ = _triangle(m.pos, m.facing)[0]
    # the empty half of the square: the corner across from the triangle's right angle
    cx, cy = 2 * px + CELL - rx, 2 * py + CELL - ry
    x = cx + (9 if cx < px + CELL / 2 else -9)
    y = cy + (9 if cy < py + CELL / 2 else -9)
    arrow = f'<text class="turn-mark" x="{_n(round(x, 2))}" y="{_n(round(y + 5, 2))}" font-family="sans-serif" font-size="15" font-weight="bold" text-anchor="middle">\u21bb</text>'
    if m.kind != "pivot":
        return arrow
    return arrow + _el("circle", class_="pin", cx=round(x, 2), cy=round(y, 2), r=2, fill="#000")


def _crystals(board: Board, out: list[str]) -> None:
    for pos, crystals in sorted(board.crystals_at.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        px, py = _xy(pos)
        out.append(_el("rect", x=px + 1, y=py + 1, width=CELL - 2, height=CELL - 2, fill="#fff"))
        scale = 1.0 if len(crystals) == 1 else 0.7
        for cr in crystals:
            cx, cy = _centre(pos)
            sides = [d.reverse for d in sorted(cr.faces, key=lambda d: d.name)]  # the sides it is hit from
            if len(sides) < 4:
                cx += sum(d.dx for d in sides) * CELL * 0.22
                cy += sum(d.dy for d in sides) * CELL * 0.22
            if cr.role in ("target", "decoy"):
                decoy = cr.role == "decoy"
                shape = _el("polygon", points=_star(cx, cy, 10 * scale), fill="#fff" if decoy else "#000", stroke="#000", stroke_width=1.5)
                shape += _letter(px, py, cr.colour)
                ticks = ""
                for d in sides:
                    x0, y0 = _centre(pos)
                    ex, ey = x0 + d.dx * (CELL / 2 - 1.5), y0 + d.dy * (CELL / 2 - 1.5)
                    hx, hy = (CELL / 2 - 4) * abs(d.dy), (CELL / 2 - 4) * abs(d.dx)
                    ticks += _el("line", class_="accept", x1=ex - hx, y1=ey - hy, x2=ex + hx, y2=ey + hy, stroke="#000", stroke_width=3)
                out.append(f'<g class="crystal {cr.role}" data-id={quoteattr(cr.id)}>{shape}{ticks}</g>')
            else:
                r = 8 * scale
                shape = _el("polygon", points=_points([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]), fill="#fff", stroke="#000", stroke_width=2)
                out.append(f'<g class="crystal trap" data-id={quoteattr(cr.id)}>{shape}</g>')


def _emitters(board: Board, out: list[str]) -> None:
    for e in board.emitters:
        cx, cy = _centre(e.pos)
        d = e.dir
        tip = (cx + d.dx * 14, cy + d.dy * 14)
        side = (d.dy * 5, d.dx * 5)
        base = (cx + d.dx * 7, cy + d.dy * 7)
        arrow = _points([tip, (base[0] + side[0], base[1] + side[1]), (base[0] - side[0], base[1] - side[1])])
        out.append(f'<g class="emitter" data-id={quoteattr(e.id)}>'
                   f'{_el("circle", cx=cx, cy=cy, r=10, fill="#fff", stroke="#000", stroke_width=2)}'
                   f'{_el("circle", cx=cx, cy=cy, r=3.5, fill="#000")}{_el("polygon", points=arrow, fill="#000")}</g>')


def _others(board: Board, out: list[str]) -> None:
    for s in board.splitters:
        out.append(f'<g class="splitter" data-id={quoteattr(s.id)}>{_splitter_svg(s.pos, s.orient)}</g>')
    ex, ey = _centre(board.entry)
    out.append(f'<g class="entry"><text x="{_n(ex)}" y="{_n(ey + 5)}" font-family="sans-serif" font-size="14" font-weight="bold" text-anchor="middle">@</text></g>')
    # Enemies are not drawn: the GM notes say where they start.


def plate_numbers(board: Board) -> dict[str, int]:
    """Each pressure plate's number on the map, the key and the GM notes."""
    return {pl.id: i + 1 for i, pl in enumerate(board.plates)}


def plate_summary(board: Board, plate) -> str:
    """What a plate does, short enough for the key."""
    parts = []
    for e in plate.effects:
        if e.kind == "rotate_mirror":
            parts.append(f"turns fixed mirror {e.target}")
        elif e.kind == "open_door":
            parts.append(f"opens the {e.target}" if e.target.startswith("gate") else f"opens the {e.target} door")
        elif e.kind == "raise_platform":
            parts.append(f"raises the platform at {e.target}")
        elif e.kind == "lower_platform":
            parts.append(f"lowers the platform at {e.target}")
    return " and ".join(parts) or "does nothing"


def _plate_label(pos: Pos, n: int) -> str:
    x, y = _xy(pos)
    return f'<text class="plate-number" x="{_n(x + 4)}" y="{_n(y + 11)}" font-family="sans-serif" font-size="9" font-weight="bold">{n}</text>'


def _plate_numbers(board: Board, out: list[str]) -> None:
    numbers = plate_numbers(board)
    for pl in board.plates:
        out.append(_plate_label(pl.pos, numbers[pl.id]))


def _held(board: Board, held: frozenset[str], out: list[str]) -> None:
    """A creature standing on each held pressure plate."""
    for pl in board.plates:
        if pl.id in held:
            cx, cy = _centre(pl.pos)
            out.append(f'<g class="plate-held">{_el("circle", cx=cx, cy=cy, r=10, fill="#fff", stroke="#000", stroke_width=1.5)}'
                       f'<text x="{_n(cx)}" y="{_n(cy + 4)}" font-family="sans-serif" font-size="10" text-anchor="middle">PC</text></g>')


# --- legend ------------------------------------------------------------------------------

LEGEND_COLUMN = 245  # px per legend entry
_ORIGIN = (0, 0)


def _plain(fragment: str) -> str:
    """A symbol for the legend: the map's drawing without its classes and ids, so the legend
    never counts as a piece on the map."""
    return re.sub(r' (class|data-[a-z-]+)="[^"]*"', "", fragment)


def _legend_entries(board: Board, beam: BeamResult, dash: dict[str, str], held: frozenset[str], ghosts: bool) -> list[tuple[str, str]]:
    """(symbol drawn in the cell at _ORIGIN, label) for each kind of thing on this map."""
    o = _ORIGIN
    entries: list[tuple[str, str]] = []
    kinds = {m.kind for m in board.mirrors.values() if not board.is_pit(m.pos)}
    terrain = {t for row in board.terrain for t in row}
    roles = {c.role for c in board.crystals}

    def one(draw) -> str:
        out: list[str] = []
        draw(out)
        return "".join(out)

    if board.emitters:
        entries.append((one(lambda out: _emitters(replace(board, emitters=(Emitter("e", o, Dir.E),)), out)), "Beam source (fires along the arrow)"))
    colours = [c for c in sorted(dash, key=lambda c: (c != "green", c)) if any(s.colour == c for s in beam.segments)]
    for c in colours:
        (x1, y1), (x2, y2) = _xy(o), _xy((1, 1))
        extra = {"stroke_dasharray": dash[c]} if dash[c] else {}
        line = _el("line", x1=x1 + 2, y1=y1 + CELL / 2, x2=x2 - 2, y2=y1 + CELL / 2, stroke="#000", stroke_width=3, stroke_linecap="round", **extra)
        entries.append((line, f"Beam ({c})" if len(colours) > 1 else "Beam"))
    shown = {(m.kind, m.turnable and m.kind in ("movable", "track", "pivot")) for m in board.mirrors.values() if not board.is_pit(m.pos)}
    names = {("movable", False): "Mirror pillar (push only)",
             ("movable", True): "Turning mirror (push or turn)",
             ("track", False): "Track mirror (can't turn)",
             ("track", True): "Turning track mirror",
             ("pivot", True): "Pivot mirror (turns; can't move)",
             ("static", False): "Fixed mirror (never moves)", ("reflective_wall", False): "Mirrored wall"}
    for key in names:
        if key in shown:
            k, turn = key
            entries.append((one(lambda out, k=k, turn=turn: _mirror(board, Mirror("A" if k in ("movable", "track", "pivot") else "a", o, Diag.NE, k, None, turn), out)), names[key]))
    if "track" in kinds:
        track = _el("rect", x=_xy(o)[0] + 1.5, y=_xy(o)[1] + 1.5, width=CELL - 3, height=CELL - 3, fill="none", stroke="#000", stroke_dasharray="1 3")
        entries.append((track, "Track (its mirror slides only here)"))
    if board.fallen_mirrors:
        entries.append((_cell_svg(Terrain.PIT, o) + _fallen(Mirror("A", o, Diag.NE)), "Mirror lost in a pit"))
    crystal_names = {"target": "Target crystal (ticked side lights it)", "decoy": "Decoy crystal (does nothing)",
                     "trap": "Trap crystal (explodes)"}
    for role in ("target", "decoy", "trap"):
        if role in roles:
            cr = Crystal("c", o, role, frozenset({Dir.E}) if role != "trap" else frozenset(Dir))
            entries.append((one(lambda out, cr=cr: _crystals(replace(board, crystals=(cr,)), out)), crystal_names[role]))
    used = sorted({c.colour for c in board.crystals if c.colour} | set(board.filters.values()))
    if used:
        names = ", ".join(f"{_abbr(c)} {c}" for c in used)
        entries.append((f'<text x="{_n(_centre(o)[0])}" y="{_n(_centre(o)[1] + 4)}" font-family="sans-serif" font-size="11" font-weight="bold" text-anchor="middle">{escape(_abbr(used[0]))}</text>',
                        f"Colours: {names}"))
    if board.splitters:
        entries.append((_splitter_svg(o, "/"), "Beam splitter"))
    simple = [(Terrain.PIT, "Pit (beam passes over)"),
              (Terrain.GLASS, "Glass wall (beam passes)")]
    for t, label in simple:
        if t in terrain:
            entries.append((_cell_svg(t, o), label))
    numbers = plate_numbers(board)
    for pl in board.plates:
        entries.append((_cell_svg(Terrain.PLATE, o) + _plate_label(o, numbers[pl.id]),
                        f"Plate {numbers[pl.id]}: {plate_summary(board, pl)}"))
    for colour in sorted(set(board.filters.values())):
        entries.append((_cell_svg(Terrain.FILTER, o, colour=colour), f"Stained glass: the beam turns {colour}"))
    if Terrain.PLATFORM in terrain:
        cells = [(x, y) for y in range(board.height) for x in range(board.width) if board.terrain[y][x] is Terrain.PLATFORM]
        if any(c in board.raised_platforms for c in cells):
            entries.append((_cell_svg(Terrain.PLATFORM, o, raised=True), "Platform, raised (blocks everything)"))
        if any(c not in board.raised_platforms for c in cells):
            entries.append((_cell_svg(Terrain.PLATFORM, o), "Platform, lowered"))
    states = _door_states(board, beam)
    for state in sorted(set(states.values()), key=str):
        if state[0] == "exit":
            label = ("Exit door, open" if state[1] else "Exit door, locked") + (f" ({state[2]})" if state[2] else "")
        else:
            label = "Gate, open" if state[1] else "Gate, shut (blocks everything)"
        entries.append((_cell_svg(Terrain.DOOR, o, door=state), label))
    entries.append((f'<text x="{_n(_centre(o)[0])}" y="{_n(_centre(o)[1] + 5)}" font-family="sans-serif" font-size="14" font-weight="bold" text-anchor="middle">@</text>', "Party entry"))
    if held & {p.id for p in board.plates}:
        entries.append((one(lambda out: _held(replace(board, plates=(type(board.plates[0])("p", o),)), frozenset({"p"}), out)), "PC standing on a plate"))
    if ghosts:
        ghost = one(lambda out: _mirror(board, Mirror("A", o, Diag.NE), out, cls="ghost"))
        entries.append((ghost, "Mirror's start (arrow: its move)"))
    return entries


def _legend(board: Board, beam: BeamResult, dash: dict[str, str], held: frozenset[str], ghosts: bool, width: float) -> tuple[str, float]:
    entries = _legend_entries(board, beam, dash, held, ghosts)
    cols = max(1, int(width // LEGEND_COLUMN))
    top = MARGIN + board.height * CELL + 14
    row_h = CELL + 6
    parts = [f'<text x="{MARGIN}" y="{_n(top + 10)}" font-family="sans-serif" font-size="12" font-weight="bold">Key</text>']
    ox, oy = _xy(_ORIGIN)
    for i, (symbol, label) in enumerate(entries):
        x = MARGIN + (i % cols) * LEGEND_COLUMN
        y = top + 18 + (i // cols) * row_h
        parts.append(f'<g class="legend-item" transform="translate({_n(x - ox)},{_n(y - oy)})">{_plain(symbol)}'
                     f'<text x="{_n(ox + CELL + 8)}" y="{_n(oy + CELL / 2 + 4)}" font-family="sans-serif" font-size="11">{escape(label)}</text></g>')
    rows = -(-len(entries) // cols)
    return f'<g class="legend">{"".join(parts)}</g>', 18 + rows * row_h + 14


def svg_map(board: Board, beam: BeamResult | None = None, *, ghosts: dict[str, Pos] | None = None,
            start: Board | None = None, title: str | None = None, held: frozenset[str] = frozenset(),
            legend: bool = True) -> str:
    """The room as SVG, with a legend of the symbols it uses underneath. For a solution
    map pass `ghosts` (mirror id -> start cell) and `start` (the starting board, for the
    ghosts' facings)."""
    beam = beam if beam is not None else trace(board)
    width = MARGIN + board.width * CELL + PAD
    height = MARGIN + board.height * CELL + PAD
    out: list[str] = []
    _terrain(board, out, beam)
    _grid(board, out)
    _tracks(board, out)
    dash = _beam(board, beam, out)
    for m in sorted(board.mirrors.values(), key=lambda m: m.id):
        _mirror(board, m, out)
    _crystals(board, out)
    _emitters(board, out)
    _others(board, out)
    _held(board, held, out)
    _plate_numbers(board, out)
    for mid, pos in sorted((ghosts or {}).items()):
        m0 = (start or board).mirrors[mid]
        _mirror(board, type(m0)(m0.id, pos, m0.facing, m0.kind, m0.track), out, cls="ghost")
        (x1, y1), (x2, y2) = _centre(pos), _centre(board.mirrors[mid].pos)
        length = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        if length:
            k = 9 / length
            out.append(_el("line", class_="move-arrow", x1=round(x1 + (x2 - x1) * k, 2), y1=round(y1 + (y2 - y1) * k, 2),
                           x2=round(x2 - (x2 - x1) * k, 2), y2=round(y2 - (y2 - y1) * k, 2),
                           stroke="#555", stroke_width=1.5, stroke_dasharray="4 3", marker_end="url(#arrow)"))
    if legend:
        key, key_height = _legend(board, beam, dash, held, bool(ghosts), max(width - MARGIN - PAD, 230))
        out.append(key)
        height += key_height
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            + (f"<title>{escape(title)}</title>" if title else "")
            + '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
              '<line x1="0" y1="0" x2="0" y2="6" stroke="#000" stroke-width="1.5"/></pattern>'
              '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
              '<path d="M0,0 L10,5 L0,10 z" fill="#555"/></marker></defs>'
            + _el("rect", x=0, y=0, width=width, height=height, fill="#fff"))
    return head + "\n" + "\n".join(out) + "\n</svg>\n"
