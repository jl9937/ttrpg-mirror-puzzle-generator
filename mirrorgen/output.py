"""Write a puzzle's files: JSON, ASCII and SVG maps, GM notes."""

from __future__ import annotations

from pathlib import Path

from mirrorgen.gm_notes import gm_notes
from mirrorgen.puzzle import Puzzle
from mirrorgen.puzzle_io import to_json
from mirrorgen.render_ascii import ascii_map
from mirrorgen.render_svg import svg_map


def folder_name(p: Puzzle) -> str:
    return f"{p.name}-{p.seed}" if p.seed is not None else p.name


def write_puzzle(p: Puzzle, out_dir: Path | str) -> Path:
    folder = Path(out_dir) / folder_name(p)
    folder.mkdir(parents=True, exist_ok=True)
    final = p.final_board()
    (folder / "puzzle.json").write_text(to_json(p))
    (folder / "initial.txt").write_text(ascii_map(p.board))
    (folder / "solution.txt").write_text(ascii_map(final))
    (folder / "initial.svg").write_text(svg_map(p.board, title=f"{folder.name}: start"))
    (folder / "solution.svg").write_text(svg_map(final, ghosts=p.moved_mirrors(), start=p.board, title=f"{folder.name}: solution"))
    (folder / "gm_notes.md").write_text(gm_notes(p))
    return folder
