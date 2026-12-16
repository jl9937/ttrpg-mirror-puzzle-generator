"""Entry point for the browser page (web/, built by build_site.py).

The page runs this package in the browser with Pyodide. It sends the settings as
JSON (the same tables as a TOML config, plus `seed`) and gets back JSON: both maps
as SVG, the GM notes as Markdown, a few numbers, and puzzle.json. Problems come
back as {"error": message}, never as an exception.
"""

from __future__ import annotations

import json

from mirrorgen.config import ConfigError, parse_config
from mirrorgen.generator import GenerationFailed, generate
from mirrorgen.gm_notes import gm_notes
from mirrorgen.puzzle_io import to_json
from mirrorgen.render_svg import svg_map


def generate_json(settings: str) -> str:
    try:
        raw = json.loads(settings)
        if not isinstance(raw, dict):
            raise ValueError("settings must be a JSON object")
        raw = {k: v for k, v in raw.items() if k != "count"}
        config = parse_config(raw)
    except (ValueError, TypeError, ConfigError) as e:
        return json.dumps({"error": str(e)})
    try:
        p = generate(config, config.seed)
    except GenerationFailed as e:
        return json.dumps({"error": f"No puzzle with these settings: {e}. Try another seed, or loosen the difficulty."})
    name = f"{p.name}-{p.seed}"
    final = p.final_board()
    est = p.rounds()
    return json.dumps({
        "name": name,
        "seed": p.seed,
        "initial_svg": svg_map(p.board, title=f"{name}: start"),
        "solution_svg": svg_map(final.live(), ghosts=p.moved_mirrors(), start=p.board, title=f"{name}: solution", held=p.plates_held),
        "notes": gm_notes(p),
        "cost": p.cost,
        "pushes": p.pushes,
        "rounds": est.rounds,
        "party_size": est.party_size,
        "proven_cheapest": p.proven_cheapest,
        "puzzle": to_json(p),
    })
