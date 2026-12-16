"""Black-and-white SVG battle maps (PLAN.md section 7).

Each piece is a <g> with a class (`mirror`, `pillar`, `crystal target`, `ghost`, ...)
so the output is easy to test and to restyle. Output is deterministic.
"""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from mirrorgen.beam import BeamResult, trace
from mirrorgen.board import Board, Terrain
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


def _terrain(board: Board, out: list[str], beam: BeamResult) -> None:
    # exit doors: door id -> open? (open once a target crystal that opens it is lit)
    exits: dict[str, bool] = {}
    for c in board.crystals:
        if c.role == "target" and c.opens:
            exits[c.opens] = exits.get(c.opens, False) or c.id in beam.lit
    door_at = board.door_at
    for y in range(board.height):
        for x in range(board.width):
            pos = (x, y)
            t = board.terrain[y][x]
            px, py = _xy(pos)
            if t is Terrain.WALL:
                out.append(_el("rect", x=px, y=py, width=CELL, height=CELL, fill="#000"))
            elif t is Terrain.DOOR and door_at.get(pos) in exits:
                if exits[door_at[pos]]:
                    out.append(f'<g class="door exit open">{_el("rect", x=px + 1, y=py + 1, width=CELL - 2, height=CELL - 2, fill="#fff", stroke="#000", stroke_dasharray="3 3")}</g>')
                else:
                    out.append(f'<g class="door exit locked">{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="#555")}{_padlock(px, py)}</g>')
            elif t is Terrain.DOOR:
                out.append(f'<g class="door">{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="#888")}'
                           f'{_el("line", x1=px + 4, y1=py + CELL / 2, x2=px + CELL - 4, y2=py + CELL / 2, stroke="#fff", stroke_width=2)}</g>')
            elif t is Terrain.PIT:
                out.append(f'<g class="pit">{_el("rect", x=px, y=py, width=CELL, height=CELL, fill="url(#hatch)", stroke="#000")}</g>')
            elif t is Terrain.GLASS:
                out.append(f'<g class="glass">{_el("rect", x=px + 5, y=py + 5, width=CELL - 10, height=CELL - 10, fill="#f2f2f2", stroke="#000")}'
                           f'{_el("rect", x=px + 9, y=py + 9, width=CELL - 18, height=CELL - 18, fill="none", stroke="#000")}</g>')
            elif t is Terrain.FILTER:
                colour = board.filters.get(pos, "?")
                out.append(f'<g class="filter" data-colour={quoteattr(colour)}>'
                           f'{_el("rect", x=px + 4, y=py + 4, width=CELL - 8, height=CELL - 8, fill="#fff", stroke="#000", stroke_dasharray="2 2")}'
                           f'<text x="{_n(px + CELL / 2)}" y="{_n(py + CELL / 2 + 4)}" font-size="11" text-anchor="middle">{escape(colour[:1].upper())}</text></g>')
            elif t is Terrain.PLATE:
                out.append(f'<g class="plate">{_el("rect", x=px + 8, y=py + 8, width=CELL - 16, height=CELL - 16, fill="#fff", stroke="#000", stroke_width=1.5)}</g>')
            elif t is Terrain.PLATFORM:
                raised = pos in board.raised_platforms
                out.append(f'<g class="platform{" raised" if raised else ""}">'
                           f'{_el("rect", x=px + 3, y=py + 3, width=CELL - 6, height=CELL - 6, fill="#999" if raised else "#fff", stroke="#000", stroke_dasharray="4 2")}</g>')
            elif t is Terrain.PILLAR:
                cx, cy = _centre(pos)
                out.append(f'<g class="pillar">{_el("circle", cx=cx, cy=cy, r=CELL * 0.36, fill="#ddd", stroke="#000", stroke_width=1.5)}</g>')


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
    return [f"{c}: {'solid' if not dash[c] else 'dashed ' + dash[c]}" for c in colours] if len(colours) > 1 else []


def _mirror(board: Board, m, out: list[str], cls: str = "mirror", **style) -> None:
    pts, (a, b) = _triangle(m.pos, m.facing)
    kind = m.kind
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
    out.append(f'<g class="mirror {kind}" data-id={quoteattr(m.id)} data-facing="{m.facing.name}">{body}{face}{text}</g>')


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
            if cr.role == "target":
                shape = _el("polygon", points=_star(cx, cy, 10 * scale), fill="#000")
                ticks = ""
                for d in sides:
                    x0, y0 = _centre(pos)
                    ex, ey = x0 + d.dx * (CELL / 2 - 1.5), y0 + d.dy * (CELL / 2 - 1.5)
                    hx, hy = (CELL / 2 - 4) * abs(d.dy), (CELL / 2 - 4) * abs(d.dx)
                    ticks += _el("line", class_="accept", x1=ex - hx, y1=ey - hy, x2=ex + hx, y2=ey + hy, stroke="#000", stroke_width=3)
                out.append(f'<g class="crystal target" data-id={quoteattr(cr.id)}>{shape}{ticks}</g>')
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
        c = _corners(s.pos, 5)
        a, b = (c["SW"], c["NE"]) if s.orient == "/" else (c["NW"], c["SE"])
        out.append(f'<g class="splitter" data-id={quoteattr(s.id)}>{_el("line", x1=a[0], y1=a[1], x2=b[0], y2=b[1], stroke="#000", stroke_width=1.5, stroke_dasharray="5 2")}</g>')
    ex, ey = _centre(board.entry)
    out.append(f'<g class="entry"><text x="{_n(ex)}" y="{_n(ey + 5)}" font-family="sans-serif" font-size="14" font-weight="bold" text-anchor="middle">@</text></g>')
    for e in board.enemies:
        cx, cy = _centre(e.pos)
        out.append(f'<g class="enemy" data-id={quoteattr(e.id)}>{_el("circle", cx=cx, cy=cy, r=11, fill="#fff", stroke="#000", stroke_width=1.5, stroke_dasharray="3 2")}'
                   f'<text x="{_n(cx)}" y="{_n(cy + 4)}" font-family="sans-serif" font-size="9" text-anchor="middle">{escape(e.id)}</text></g>')


def _held(board: Board, held: frozenset[str], out: list[str]) -> None:
    """A creature standing on each held pressure plate."""
    for pl in board.plates:
        if pl.id in held:
            cx, cy = _centre(pl.pos)
            out.append(f'<g class="plate-held">{_el("circle", cx=cx, cy=cy, r=10, fill="#fff", stroke="#000", stroke_width=1.5)}'
                       f'<text x="{_n(cx)}" y="{_n(cy + 4)}" font-family="sans-serif" font-size="10" text-anchor="middle">PC</text></g>')


def svg_map(board: Board, beam: BeamResult | None = None, *, ghosts: dict[str, Pos] | None = None,
            start: Board | None = None, title: str | None = None, held: frozenset[str] = frozenset()) -> str:
    """The room as SVG. For a solution map pass `ghosts` (mirror id -> start cell) and
    `start` (the starting board, for the ghosts' facings)."""
    beam = beam if beam is not None else trace(board)
    width = MARGIN + board.width * CELL + PAD
    height = MARGIN + board.height * CELL + PAD
    out: list[str] = []
    _terrain(board, out, beam)
    _grid(board, out)
    _tracks(board, out)
    legend = _beam(board, beam, out)
    for m in sorted(board.mirrors.values(), key=lambda m: m.id):
        _mirror(board, m, out)
    _crystals(board, out)
    _emitters(board, out)
    _others(board, out)
    _held(board, held, out)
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
        height += 16 * len(legend) + 8
        for i, line in enumerate(legend):
            out.append(f'<text x="{MARGIN}" y="{_n(MARGIN + board.height * CELL + 20 + 16 * i)}" font-family="sans-serif" font-size="11">Beam {escape(line)}</text>')
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            + (f"<title>{escape(title)}</title>" if title else "")
            + '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
              '<line x1="0" y1="0" x2="0" y2="6" stroke="#000" stroke-width="1.5"/></pattern>'
              '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
              '<path d="M0,0 L10,5 L0,10 z" fill="#555"/></marker></defs>'
            + _el("rect", x=0, y=0, width=width, height=height, fill="#fff"))
    return head + "\n" + "\n".join(out) + "\n</svg>\n"
