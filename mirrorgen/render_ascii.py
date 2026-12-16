"""ASCII maps with grid labels and the beam drawn in box-drawing characters."""

from __future__ import annotations

from mirrorgen.beam import BeamResult, trace
from mirrorgen.board import Board, to_ascii
from mirrorgen.geometry import Dir, pos_to_label

H_BEAM, V_BEAM, CROSS = "─", "│", "┼"


def ascii_map(board: Board, beam: BeamResult | None = None) -> str:
    """The room in the ASCII format, with column letters, row numbers and the beam."""
    beam = beam if beam is not None else trace(board)
    grid = [list(row) for row in to_ascii(board).split("\n")]
    for seg in beam.segments:
        mark = H_BEAM if seg.dir in (Dir.E, Dir.W) else V_BEAM
        x, y = seg.start
        while True:
            ch = grid[y][x]
            if ch == ".":
                grid[y][x] = mark
            elif ch in (H_BEAM, V_BEAM) and ch != mark:
                grid[y][x] = CROSS
            if (x, y) == seg.end:
                break
            x, y = x + seg.dir.dx, y + seg.dir.dy

    letters = [pos_to_label((x, 0))[:-1] for x in range(board.width)]
    depth = max(len(s) for s in letters)
    header = ["    " + "".join(s.rjust(depth)[i] for s in letters) for i in range(depth)]
    rows = [f"{y + 1:>3} " + "".join(row) for y, row in enumerate(grid)]
    return "\n".join(header + rows) + "\n"
