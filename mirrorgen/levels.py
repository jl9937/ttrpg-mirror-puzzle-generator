"""Random rooms by difficulty, length and party size: what the page's Generate button makes.

Difficulty is how much working out the room takes (PLAN section 6.4, 8a). The user dropped the
old Easy and moved the rest down one (2026-12-17): Easy is the old Medium, Medium the old Hard,
Hard the old Brutal. Length is how long carrying out the answer takes, in combat rounds.
Each draw picks a room shape, size and a mix of features that suit the difficulty, so two
rooms at the same difficulty look different.
"""

from __future__ import annotations

import random
from dataclasses import fields

from mirrorgen.config import DifficultyConfig, PieceConfig, RoomConfig, parse_config
from mirrorgen.generator import GenerationFailed, generate
from mirrorgen.rules import Rules

LEVELS = {
    # 2-3 routes look right until a few mirrors are in place
    "Easy": {"step_by_step": "any", "min_near_misses": 2, "max_near_misses": 3, "near_miss_depth": 2,
             "min_bends": 4, "min_moved_mirrors": 3, "order_traps": 0},
    # 3+ such routes, and the first idea from the light source is one of them
    "Medium": {"step_by_step": "fails", "min_near_misses": 3, "max_near_misses": 99, "near_miss_depth": 2,
               "min_bends": 4, "min_moved_mirrors": 3, "order_traps": 0},
    # 3+ that hold up for 3 mirrors, and the right mirrors in a wrong order set off a trap
    "Hard": {"step_by_step": "fails", "min_near_misses": 3, "max_near_misses": 99, "near_miss_depth": 3,
             "min_bends": 4, "min_moved_mirrors": 4, "order_traps": 2, "design": True,
             # review of room 196 (2026-12-18): an answer mirror already in place makes it easier
             "keep_in_place": 0},
}

LENGTHS = {
    "Short": {"min_rounds": 1, "max_rounds": 5, "min_actions": 6, "max_actions": 20},
    "Normal": {"min_rounds": 3, "max_rounds": 8, "min_actions": 8, "max_actions": 30},
    "Long": {"min_rounds": 5, "max_rounds": 10, "min_actions": 12, "max_actions": 40},
}

# Too slow to find (over 100 s a room): a short encounter leaves too little for Hard's long answer.
# The user was fine without it (2026-12-17).
BLOCKED = {("Hard", "Short")}

SHAPES = ("rectangle", "octagon", "partition", "l_shape", "cross", "notched", "two_rooms")
GAP_SHAPES = ("two_rooms", "partition")  # a gate needs a gap in a wall
FEATURES = ("colour", "platform", "gate", "windows", "pits", "track")
FEATURE_COUNT = {"Easy": 1, "Medium": 2, "Hard": 3}  # how many of FEATURES a room gets
TRAPS = {"Easy": 2, "Medium": 3, "Hard": 4}  # trap crystals, give or take one
ATTEMPTS = 200  # per draw: a draw that finds nothing is replaced by a new one
DRAWS = 8  # draws before giving up


def level_settings(level: str, length: str, party_size: int, seed: int) -> dict:
    """Settings (the TOML tables, plus `seed`) for one random room."""
    if (level, length) in BLOCKED:
        raise ValueError(f"{level} rooms can't be {length}: pick a longer length")
    rng = random.Random(f"{level}/{length}/{party_size}/{seed}")
    features = set(rng.sample(FEATURES, FEATURE_COUNT[level]))
    for plated in ("gate", "platform"):  # every plate needs a PC to spare
        if plated in features and len(features & {"gate", "platform"}) > party_size - 1:
            features.discard(plated)
            features.add(rng.choice(sorted(set(FEATURES) - features - {"gate", "platform"})))
    template = rng.choice(GAP_SHAPES) if "gate" in features else rng.choice(SHAPES)
    pieces = {
        "emitters": 1, "targets": 1,
        "movable_mirrors": 4, "track_mirrors": 1 if "track" in features else 0, "turnable_mirrors": 0,
        "pivot_mirrors": 1 if level != "Easy" or rng.random() < 0.5 else 0,
        "static_mirrors": 1 if level == "Hard" else 0,  # a fixed mirror the answer uses ...
        "decoy_mirrors": 1 if level == "Hard" else 0,  # ... and one it doesn't
        # Hard: a mirror the answer leaves alone, turning in place: one more option to rule out
        # (review of room 50344 and the user, 2026-12-17). A spare on a track was tried too: the
        # near-miss count treats a track mirror as free to stand anywhere, so it found few rooms.
        "spare_track_mirrors": 0, "spare_pivot_mirrors": 1 if level == "Hard" else 0,
        "splitters": 0, "plates": 0,
        "filters": 1 if "colour" in features else 0,
        "decoys": 1 if "colour" in features and level != "Easy" else 0,
        "platforms": 1 if "platform" in features else 0,
        "gates": 1 if "gate" in features else 0,
        "pits": rng.randint(1, 2) if "pits" in features else 0,
        "glass": 1 if "windows" in features else 0,
        "pillars": rng.randint(3, 8),
        "trap_crystals": max(2, TRAPS[level] + rng.choice([-1, 0, 0, 1])),
    }
    plates = pieces["plates"] + pieces["platforms"] + pieces["gates"]
    return _complete({
        "name": "room",
        "seed": rng.randint(1, 99999),
        "room": {
            "template": template,
            "width": rng.randint(21, 25),
            "height": rng.randint(13, 15),
            "interior_walls": rng.randint(4, 6) if level == "Hard" and "gate" not in features else rng.randint(1, 4),  # Hard: walls make wrong routes easier to close off (gates need the gaps)
            "exit_door": rng.choice(["either", "locked", "open"]),
        },
        "pieces": pieces,
        "rules": {"max_players_on_plates": max(1, min(party_size - 1, plates))},
        "difficulty": {**LEVELS[level], **LENGTHS[length], "party_size": party_size, "max_attempts": ATTEMPTS,
                       "relax_after": 0},  # a random room is never loosened: a new draw replaces it
    })


def _complete(raw: dict) -> dict:
    """Every setting spelt out, defaults included, so the page's custom form shows exactly what
    made the room (a setting left out would keep whatever the form had)."""
    for section, cls in (("room", RoomConfig), ("pieces", PieceConfig), ("rules", Rules), ("difficulty", DifficultyConfig)):
        default = cls()
        for f in fields(cls):
            value = getattr(default, f.name)
            raw[section].setdefault(f.name, list(value) if isinstance(value, tuple) else value)
    return raw


def generate_level(level: str, length: str, party_size: int, seed: int, progress=None):
    """A room at this difficulty, length and party size: (puzzle, the settings that made it).
    Draws new random settings when a draw finds no room; raises GenerationFailed after DRAWS."""
    reasons = {}
    for draw in range(DRAWS):
        raw = level_settings(level, length, party_size, seed * 100 + draw)
        # count attempts across draws, so the page's "attempt x of y" doesn't start again each draw
        step = (lambda i, n, top, d=draw: progress(d * n + i, DRAWS * n, top)) if progress else None
        try:
            return generate(parse_config(raw), raw["seed"], step), raw
        except GenerationFailed as e:
            for why, n in e.reasons.items():
                reasons[why] = reasons.get(why, 0) + n
    raise GenerationFailed(f"no {level} room after {DRAWS} random draws", reasons)
