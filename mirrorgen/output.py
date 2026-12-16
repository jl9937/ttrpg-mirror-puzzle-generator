"""Write a puzzle's files: JSON, ASCII and SVG maps, GM notes."""

from __future__ import annotations

import html
import json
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
    (folder / "solution.svg").write_text(svg_map(final.live(), ghosts=p.moved_mirrors(), start=p.board, title=f"{folder.name}: solution", held=p.plates_held))
    (folder / "gm_notes.md").write_text(gm_notes(p))
    return folder


_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Mirror puzzles</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 2rem; color: #111; max-width: 1700px; }}
h1 {{ font-size: 1.5rem; }} h2 {{ font-size: 1.2rem; margin: 0 0 .3rem; }}
section {{ border-top: 2px solid #111; padding: 1.2rem 0 2rem; }}
.meta {{ color: #444; margin: 0 0 1rem; }}
.maps {{ display: flex; flex-wrap: wrap; gap: 1.5rem; }}
figure {{ margin: 0; }} figcaption {{ font-weight: 600; margin-bottom: .3rem; }}
img {{ width: 100%; max-width: 780px; border: 1px solid #ccc; }}
details {{ margin-top: 1rem; }} summary {{ cursor: pointer; font-weight: 600; }}
pre {{ white-space: pre-wrap; background: #f6f6f6; padding: 1rem; font-size: .85rem; max-width: 1100px; }}
</style></head><body>
<h1>Mirror puzzles ({count})</h1>
{sections}
</body></html>
"""

_SECTION = """<section id="{folder}">
<h2>{title}</h2>
<p class="meta">Cheapest solution: {cost} actions ({pushes} pushes){proof}; about {rounds} rounds for {party} PCs in combat.</p>
<div class="maps">
<figure><figcaption>Start</figcaption><img src="{folder}/initial.svg" alt="Starting layout of {folder}"></figure>
<figure><figcaption>Solution</figcaption><img src="{folder}/solution.svg" alt="Solved layout of {folder}"></figure>
</div>
<details><summary>GM notes</summary><pre>{notes}</pre></details>
</section>"""


def write_index(out_dir: Path | str) -> Path:
    """Write out_dir/index.html showing every puzzle folder in out_dir."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sections = []
    for folder in sorted(p for p in out.iterdir() if (p / "puzzle.json").is_file()):
        data = json.loads((folder / "puzzle.json").read_text())
        pushes = sum(a["kind"] != "rotate" for a in data["plan"])
        title = data["name"] + (f" (seed {data['seed']})" if data["seed"] is not None else "")
        notes = (folder / "gm_notes.md").read_text() if (folder / "gm_notes.md").exists() else ""
        sections.append(_SECTION.format(
            folder=html.escape(folder.name), title=html.escape(title), cost=data["cost"], pushes=pushes,
            proof="" if data["proven_cheapest"] else ", best found", notes=html.escape(notes),
            rounds=data.get("rounds", "?"), party=data.get("party_size", 4)))
    page = out / "index.html"
    page.write_text(_PAGE.format(count=len(sections), sections="\n".join(sections)))
    return page
