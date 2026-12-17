"""Entry point for the browser page (web/, built by build_site.py).

The page runs this package in the browser with Pyodide. It sends the settings as
JSON (the same tables as a TOML config, plus `seed`) and gets back JSON: both maps
as SVG, the GM notes as Markdown, a few numbers, and puzzle.json. Problems come
back as {"error": message}, never as an exception.
"""

from __future__ import annotations

import copy
import json
import random

from mirrorgen.config import ConfigError, parse_config
from mirrorgen.generator import GenerationFailed, generate
from mirrorgen.gm_notes import gm_notes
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
        "relaxed": relaxed,
        "puzzle": to_json(p),
    })


ALL_SHAPES = ("rectangle", "octagon", "partition", "l_shape", "cross", "notched", "two_rooms")
GAP_SHAPES = ("two_rooms", "partition")  # shapes with a gap in a wall, where a gate fits
FEATURES = ("fixed mirror", "platform", "gate", "colour", "pits", "glass", "track")


def random_settings(base: dict, seed: int) -> dict:
    """A random mix of room shapes and pieces on top of `base` (the form's settings). The room
    size, rules and difficulty stay as they are; the mix is always valid, and the same seed
    gives the same mix."""
    rng = random.Random(seed)
    raw = copy.deepcopy(base)
    room, pieces = raw.setdefault("room", {}), raw.setdefault("pieces", {})
    rules = raw.setdefault("rules", {})
    diff = raw.setdefault("difficulty", {})
    party = diff.get("party_size", 4)
    diff["max_rounds"] = max(diff.get("max_rounds", 10), 10)  # a mix of features takes a little longer
    # random mixes are slow to solve when they must also be long: keep them at the old bar
    diff["min_rounds"] = min(diff.get("min_rounds", 3), 3)
    diff["min_actions"] = min(diff.get("min_actions", 8), 8)
    diff["min_near_misses"] = 0  # too slow with a random mix of features (lures are planted only when asked)
    features = set(rng.sample(FEATURES, rng.randint(1, 2)))
    if not features & {"track", "colour"}:
        features.add(rng.choice(["track", "colour"]))  # every random room gets a mirror on a track or stained glass
    if party < 2:
        features -= {"fixed mirror", "platform", "gate"}  # every plate needs a PC to spare
    if "gate" in features:
        room["template"] = rng.choice(GAP_SHAPES)
    else:
        room["template"] = sorted(rng.sample(ALL_SHAPES, rng.randint(1, 2)), key=ALL_SHAPES.index)
    room["interior_walls"] = rng.randint(1, 4)
    room["exit_door"] = rng.choice(["either", "locked", "open"])
    for key in ("track_mirrors", "static_mirrors", "reflective_walls", "splitters", "filters", "plates",
                "platforms", "gates", "decoys", "pits", "glass"):
        pieces[key] = 0
    pieces.pop("mirror_types", None)  # random rooms use the plain counts; the page shows them as types
    pieces.update(emitters=1, targets=1, movable_mirrors=rng.randint(4, 5), turnable_mirrors=1, pivot_mirrors=0, pillars=rng.randint(3, 8),
                  trap_crystals=rng.randint(2, 6), enemies=rng.randint(0, 3))
    if "fixed mirror" in features:
        pieces.update(static_mirrors=1, plates=1)
    if "platform" in features:
        pieces["platforms"] = 1
    if "gate" in features:
        pieces["gates"] = 1
    if "colour" in features:
        pieces["filters"] = 1  # no decoys: in review they sat in corners and fooled nobody
    if "pits" in features:
        pieces["pits"] = rng.randint(2, 4)
    if "glass" in features:
        pieces["glass"] = rng.randint(1, 2)
    if "track" in features:
        pieces["track_mirrors"] = 1
    plates = pieces["plates"] + pieces["platforms"] + pieces["gates"]
    rules["max_players_on_plates"] = min(party - 1, max(plates, rules.get("max_players_on_plates", 1)))
    return raw


def random_settings_json(base: str, seed: int) -> str:
    """random_settings for the page: JSON in, JSON out, {"error": message} on bad input."""
    try:
        raw = json.loads(base)
        if not isinstance(raw, dict):
            raise ValueError("settings must be a JSON object")
        return json.dumps(random_settings(raw, int(seed)))
    except (ValueError, TypeError) as e:
        return json.dumps({"error": str(e)})
