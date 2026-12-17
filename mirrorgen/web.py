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
from mirrorgen.levels import BLOCKED, LENGTHS, LEVELS, generate_level
from mirrorgen.puzzle_io import to_json
from mirrorgen.render_svg import svg_map


def _field(message: str) -> str | None:
    """The form field a config error is about: '[pieces] decoys are ...' -> 'pieces.decoys'."""
    import re

    m = re.match(r"\[(\w+)\] (?:mirror type|(\w+))", message)
    if not m:
        return None
    return "pieces.mirror_types" if m.group(2) is None else f"{m.group(1)}.{m.group(2)}"


def check_json(settings: str) -> str:
    """Check settings without generating: {"ok": true} or {"error", "field"}."""
    try:
        raw = json.loads(settings)
        if not isinstance(raw, dict):
            raise ValueError("settings must be a JSON object")
        parse_config({k: v for k, v in raw.items() if k != "count"})
    except (ValueError, TypeError, ConfigError) as e:
        return json.dumps({"error": str(e), "field": _field(str(e))})
    return json.dumps({"ok": True})


def generate_json(settings: str, progress=None) -> str:
    try:
        raw = json.loads(settings)
        if not isinstance(raw, dict):
            raise ValueError("settings must be a JSON object")
        raw = {k: v for k, v in raw.items() if k != "count"}
        config = parse_config(raw)
    except (ValueError, TypeError, ConfigError) as e:
        return json.dumps({"error": str(e)})
    try:
        relaxed: list[str] = []
        p = generate(config, config.seed, progress, relaxed=relaxed)
    except GenerationFailed as e:
        return json.dumps({"error": f"No puzzle with these settings: {e}.", "reasons": dict(e.reasons), "relaxed": relaxed})
    return json.dumps(_result(p, relaxed))


def generate_level_json(level: str, length: str, party_size: int, seed: int, progress=None) -> str:
    """A new random room at this difficulty, length and party size (the page's Generate), with
    the settings that made it under "settings", so the custom form can show and repeat them."""
    if level not in LEVELS or length not in LENGTHS or not 1 <= int(party_size) <= 8:
        return json.dumps({"error": f"Pick a difficulty ({', '.join(LEVELS)}), a length ({', '.join(LENGTHS)}) and a party of 1–8."})
    if (level, length) in BLOCKED:
        return json.dumps({"error": f"{level} rooms can't be {length}: pick a longer length."})
    try:
        p, raw = generate_level(level, length, int(party_size), int(seed), progress)
    except GenerationFailed as e:
        return json.dumps({"error": f"No {level} room this time ({e}). Press Generate again.", "reasons": dict(e.reasons), "relaxed": []})
    return json.dumps({**_result(p, []), "settings": raw})


def _result(p, relaxed: list[str]) -> dict:
    name = f"{p.name}-{p.seed}"
    final = p.final_board()
    est = p.rounds()
    return {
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
        "relaxed": relaxed,
        "puzzle": to_json(p),
    }
