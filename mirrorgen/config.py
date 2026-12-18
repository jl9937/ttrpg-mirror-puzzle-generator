"""Generator settings from a TOML file (PLAN.md section 7), validated with clear errors."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from mirrorgen.rules import Rules

TEMPLATES = ("rectangle", "octagon", "partition", "l_shape", "cross", "notched", "two_rooms")
SIDES = ("N", "E", "S", "W")
EXIT_DOORS = ("locked", "open", "either")
FILTER_COLOURS = ("red", "blue", "gold")  # never the beam's own green
MAX_MIRRORS = 8  # all kinds together: the goal search slows down fast beyond this


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class RoomConfig:
    template: str | tuple[str, ...] = "octagon"  # one shape, or a list to pick from per puzzle
    width: int = 23
    height: int = 15
    corner_cut: int = 3
    doors: tuple[str, ...] = ("N", "S")
    entry: str = "N"
    exit_door: str = "either"  # locked (the target opens it) | open | either (chosen per puzzle)
    interior_walls: int = 0  # straight wall segments inside the room
    wall_length: tuple[int, int] = (3, 6)  # shortest and longest segment


@dataclass(frozen=True)
class PieceConfig:
    emitters: int = 1
    targets: int = 1
    movable_mirrors: int = 4  # pushed; they can't turn unless counted in turnable_mirrors
    track_mirrors: int = 0
    static_mirrors: int = 0
    turnable_mirrors: int = 0  # of the movable and track mirrors, how many the party can also turn (push-and-turn: off by default)
    pivot_mirrors: int = 0  # turned where they stand, never pushed
    spare_track_mirrors: int = 0  # track mirrors the answer leaves where they start (Hard: options to rule out)
    spare_pivot_mirrors: int = 0  # pivot mirrors the answer leaves as they start
    decoy_mirrors: int = 0  # fixed mirrors the answer doesn't use, where a wrong idea sends the beam
    mirror_types: tuple = ()  # named types (the web page's editor); they set the counts above
    reflective_walls: int = 0
    splitters: int = 0
    filters: int = 0
    plates: int = 0  # each turns a static mirror into place
    platforms: int = 0  # each: a raised platform on the solved beam, lowered by its own plate
    gates: int = 0  # each: a door inside the room, opened by its own plate
    decoys: int = 0  # crystals of another colour that light up and do nothing (needs filters)
    pillars: int = 6
    pits: int = 0
    glass: int = 0
    trap_crystals: int = 4
    enemies: int = 0


@dataclass(frozen=True)
class DifficultyConfig:
    min_actions: int = 6
    max_actions: int = 20
    min_mirrors_in_solution: int = 3
    keep_in_place: int = 1
    max_attempts: int = 500
    party_size: int = 4  # PCs, for the combat rounds estimate
    speed: int = 6  # squares a PC moves a turn (30 ft)
    min_rounds: int = 1  # rounds for the party to carry out the cheapest plan
    max_rounds: int = 99
    min_spread: float = 0.5  # share of the room's rows, and of its columns, the solved beam must cross
    min_bends: int = 4  # no shortcut: the target needs at least this many mirrors, however they are placed
    min_moved_mirrors: int = 3  # mirrors the party must push or turn
    min_near_misses: int = 3  # first moves that lead to a route that almost works (one beam, one target)
    max_near_misses: int = 99
    near_miss_depth: int = 1  # count only near misses that fail after this many mirrors or more
    relax_after: int = 100  # web page: after this many failed attempts, loosen what blocks it most (0: never)
    step_by_step: str = "any"  # works | fails | any: does turning the beam one mirror at a time from the source solve it?
    order_traps: int = 0  # at least this many part-built answers (the right mirrors, some still to place) set off a trap
    design: bool = False  # prototype (2026-12-17): every piece placed for a job, and working back from the target is checked too


@dataclass(frozen=True)
class GenConfig:
    name: str = "puzzle"
    seed: int = 1
    count: int = 1
    room: RoomConfig = field(default_factory=RoomConfig)
    pieces: PieceConfig = field(default_factory=PieceConfig)
    rules: Rules = field(default_factory=Rules)
    difficulty: DifficultyConfig = field(default_factory=DifficultyConfig)


def _build(cls, raw: dict[str, Any], section: str):
    known = {f.name: f for f in fields(cls)}
    unknown = sorted(set(raw) - set(known))
    if unknown:
        raise ConfigError(f"[{section}] unknown setting(s): {', '.join(unknown)}")
    values = {}
    for k, v in raw.items():
        if isinstance(v, list):
            v = tuple(v)
        values[k] = v
    return cls(**values)


MIRROR_TYPE_KEYS = {"name", "push", "turn", "track", "plate", "count"}


def _apply_mirror_types(pieces: dict) -> dict:
    """Turn a list of mirror types ({name, push, turn, track, count}) into the piece counts."""
    types = pieces.get("mirror_types")
    if types is None or (isinstance(types, (list, tuple)) and not types):  # none given: the plain counts stand
        return {**pieces, "mirror_types": ()}
    if not isinstance(types, list):
        raise ConfigError("[pieces] mirror_types must be a list of types")
    counts = dict(movable_mirrors=0, track_mirrors=0, static_mirrors=0, turnable_mirrors=0, pivot_mirrors=0)
    plates = 0
    for i, t in enumerate(types):
        where = f"[pieces] mirror type {i + 1} ({t.get('name', '?') if isinstance(t, dict) else t!r})"
        if not isinstance(t, dict) or set(t) - MIRROR_TYPE_KEYS:
            raise ConfigError(f"{where}: give name, push, turn, track and count only")
        push, turn, track, plate = (t.get(k, False) for k in ("push", "turn", "track", "plate"))
        count = t.get("count", 0)
        if not all(isinstance(v, bool) for v in (push, turn, track, plate)):
            raise ConfigError(f"{where}: push, turn, track and plate must be true or false")
        if plate and (push or turn or track):
            raise ConfigError(f"{where}: only a fixed mirror (no push, turn or track) can be turned by a pressure plate")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ConfigError(f"{where}: count must be a whole number, 0 or more")
        if track:
            counts["track_mirrors"] += count
        elif push:
            counts["movable_mirrors"] += count
        elif turn:
            counts["pivot_mirrors"] += count
        else:
            counts["static_mirrors"] += count
        if turn and (push or track):
            counts["turnable_mirrors"] += count
        if plate:
            plates += count
    if any(isinstance(t, dict) and "plate" in t for t in types):
        counts["plates"] = plates  # the types say which fixed mirrors have a plate
    return {**pieces, **counts, "mirror_types": tuple(tuple(sorted(t.items())) for t in types)}


def parse_config(raw: dict[str, Any]) -> GenConfig:
    top = {k: v for k, v in raw.items() if not isinstance(v, dict)}
    unknown = sorted(set(raw) - {"name", "seed", "count", "room", "pieces", "rules", "difficulty"})
    if unknown:
        raise ConfigError(f"unknown section or setting(s): {', '.join(unknown)}")
    config = GenConfig(
        **top,
        room=_build(RoomConfig, raw.get("room", {}), "room"),
        pieces=_build(PieceConfig, _apply_mirror_types(raw.get("pieces", {})), "pieces"),
        rules=_build(Rules, raw.get("rules", {}), "rules"),
        difficulty=_build(DifficultyConfig, raw.get("difficulty", {}), "difficulty"),
    )
    validate(config)
    return config


def load_config(path: Path | str) -> GenConfig:
    with open(path, "rb") as f:
        try:
            raw = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: {e}") from e
    return parse_config(raw)


def validate(c: GenConfig) -> None:
    r, p, d, rules = c.room, c.pieces, c.difficulty, c.rules
    shapes = (r.template,) if isinstance(r.template, str) else r.template
    if not shapes:
        raise ConfigError(f"[room] template list is empty: name one or more of {', '.join(TEMPLATES)}")
    for shape in shapes:
        if shape not in TEMPLATES:
            raise ConfigError(f"[room] template must be one of {', '.join(TEMPLATES)}, not {shape!r}")
    if not (9 <= r.width <= 60 and 9 <= r.height <= 40):
        raise ConfigError("[room] width must be 9–60 and height 9–40")
    if "partition" in shapes and r.height < 13:
        raise ConfigError("[room] the partition template needs height >= 13")
    if not 0 <= r.corner_cut <= min(r.width, r.height) // 3:
        raise ConfigError(f"[room] corner_cut must be between 0 and {min(r.width, r.height) // 3}")
    if not r.doors or any(s not in SIDES for s in r.doors) or len(set(r.doors)) != len(r.doors):
        raise ConfigError("[room] doors must list distinct sides from N, E, S, W")
    if r.entry not in r.doors:
        raise ConfigError(f"[room] entry {r.entry!r} must be one of the doors {list(r.doors)}")
    if r.exit_door not in EXIT_DOORS:
        raise ConfigError(f"[room] exit_door must be one of {', '.join(EXIT_DOORS)}, not {r.exit_door!r}")
    if r.exit_door != "open" and len(r.doors) < 2:
        raise ConfigError(f"[room] exit_door = {r.exit_door!r} needs an exit door besides the entry: list at least two doors, or use exit_door = \"open\"")
    if not isinstance(r.interior_walls, int) or not 0 <= r.interior_walls <= 12:
        raise ConfigError(f"[room] interior_walls must be a whole number 0–12, not {r.interior_walls!r}")
    longest = min(r.width, r.height) - 4 if r.interior_walls else 99  # only matters when there are walls
    wl = r.wall_length
    if not (isinstance(wl, tuple) and len(wl) == 2 and all(isinstance(v, int) for v in wl) and 2 <= wl[0] <= wl[1] <= longest):
        raise ConfigError(f"[room] wall_length must be [shortest, longest] with 2 <= shortest <= longest <= {longest}, not {list(wl) if isinstance(wl, tuple) else wl!r}")
    for f in fields(PieceConfig):
        v = getattr(p, f.name)
        if f.name == "mirror_types":
            continue  # checked when parsed
        if not isinstance(v, int) or v < 0:
            raise ConfigError(f"[pieces] {f.name} must be a whole number >= 0, not {v!r}")
    if not 1 <= p.emitters <= 2:
        raise ConfigError("[pieces] emitters must be 1 or 2")
    if not 1 <= p.targets <= 2:
        raise ConfigError("[pieces] targets must be 1 or 2")
    if p.targets == 2 and p.emitters == 1 and p.splitters == 0:
        raise ConfigError("[pieces] a second target needs a second beam: set emitters = 2 or splitters >= 1")
    if p.splitters > 2:
        raise ConfigError("[pieces] splitters must be 0–2")
    mirrors = p.movable_mirrors + p.track_mirrors + p.pivot_mirrors + p.static_mirrors + p.reflective_walls \
        + p.spare_track_mirrors + p.spare_pivot_mirrors
    if not 0 <= p.spare_track_mirrors + p.spare_pivot_mirrors <= 2:
        raise ConfigError("[pieces] spare track and pivot mirrors: 0–2 in all")
    if p.movable_mirrors + p.track_mirrors < 1:
        raise ConfigError("[pieces] there must be at least one movable or track mirror")
    if p.turnable_mirrors > p.movable_mirrors + p.track_mirrors:
        raise ConfigError(f"[pieces] turnable_mirrors ({p.turnable_mirrors}) can't be more than the movable and track mirrors ({p.movable_mirrors + p.track_mirrors})")
    if mirrors > MAX_MIRRORS:
        raise ConfigError(f"[pieces] at most {MAX_MIRRORS} mirrors in all (movable, track, static and reflective walls), not {mirrors}")
    if p.plates > p.static_mirrors:
        raise ConfigError("[pieces] each pressure plate turns a static mirror: plates must be <= static_mirrors")
    all_plates = p.plates + p.platforms + p.gates
    if all_plates > rules.max_players_on_plates:
        raise ConfigError(f"[pieces] plates + platforms + gates ({all_plates}) is more than [rules] max_players_on_plates "
                          f"({rules.max_players_on_plates}): each comes with a pressure plate")
    if p.platforms > 2 or p.gates > 2:
        raise ConfigError("[pieces] platforms and gates must each be 0–2")
    if p.decoys > 2:
        raise ConfigError("[pieces] decoys must be 0–2")
    if not 0 <= p.decoy_mirrors <= 2:
        raise ConfigError("[pieces] decoy_mirrors must be 0–2")
    if p.decoys and not p.filters:
        raise ConfigError("[pieces] decoys are crystals of another colour than the target: set filters >= 1")
    if p.filters > len(FILTER_COLOURS):
        raise ConfigError(f"[pieces] filters must be 0–{len(FILTER_COLOURS)} (one per colour: {', '.join(FILTER_COLOURS)})")
    if p.enemies > 12:
        raise ConfigError("[pieces] enemies must be 0–12")
    interior = (r.width - 2) * (r.height - 2) - 4 * r.corner_cut * (r.corner_cut + 1) // 2 - r.interior_walls * wl[1]
    needed = p.pillars + p.pits + p.glass + mirrors + p.splitters + p.filters + p.plates + 2 * (p.platforms + p.gates)
    if needed * 2 > interior:
        raise ConfigError(f"[room] too small for its pieces: {needed} pieces need at least {needed * 2} floor squares, the room has about {interior}")
    if rules.beam_crossing not in ("allowed", "forbidden"):
        raise ConfigError(f"[rules] beam_crossing must be 'allowed' or 'forbidden', not {rules.beam_crossing!r}")
    movable = p.movable_mirrors + p.track_mirrors + p.pivot_mirrors
    if isinstance(d.min_bends, int) and d.min_bends > movable:
        raise ConfigError(f"[difficulty] min_bends ({d.min_bends}) can't be more than the mirrors the party can move ({movable}): fixed mirrors turn the beam for free")
    if isinstance(d.min_moved_mirrors, int) and d.min_moved_mirrors > movable:
        raise ConfigError(f"[difficulty] min_moved_mirrors ({d.min_moved_mirrors}) can't be more than the mirrors the party can move or turn ({movable})")
    if isinstance(d.min_spread, bool) or not isinstance(d.min_spread, (int, float)) or not 0 <= d.min_spread <= 1:
        raise ConfigError(f"[difficulty] min_spread must be a number between 0 and 1, not {d.min_spread!r}")
    if d.step_by_step not in ("works", "fails", "any"):
        raise ConfigError(f"[difficulty] step_by_step must be 'works', 'fails' or 'any', not {d.step_by_step!r}")
    for f in fields(DifficultyConfig):
        v = getattr(d, f.name)
        if f.name in ("min_spread", "step_by_step"):
            continue
        if not isinstance(v, int) or v < 0:
            raise ConfigError(f"[difficulty] {f.name} must be a whole number >= 0, not {v!r}")
    if d.min_near_misses > d.max_near_misses:
        raise ConfigError(f"[difficulty] min_near_misses ({d.min_near_misses}) is more than max_near_misses ({d.max_near_misses})")
    if d.near_miss_depth < 1:
        raise ConfigError("[difficulty] near_miss_depth must be at least 1")
    if d.min_actions > d.max_actions:
        raise ConfigError(f"[difficulty] min_actions ({d.min_actions}) is more than max_actions ({d.max_actions})")
    if not 1 <= d.min_mirrors_in_solution <= p.movable_mirrors + p.track_mirrors:
        raise ConfigError(f"[difficulty] min_mirrors_in_solution must be 1–{p.movable_mirrors + p.track_mirrors} (the number of movable and track mirrors)")
    if d.keep_in_place >= d.min_mirrors_in_solution:
        raise ConfigError("[difficulty] keep_in_place must be less than min_mirrors_in_solution, or the start is already solved")
    if d.max_attempts < 1:
        raise ConfigError("[difficulty] max_attempts must be at least 1")
    if not 1 <= d.party_size <= 8:
        raise ConfigError("[difficulty] party_size must be 1–8")
    if all_plates >= d.party_size:
        raise ConfigError(f"[difficulty] party_size ({d.party_size}) must be more than the pressure plates ({all_plates}): someone has to move the mirrors")
    if not 2 <= d.speed <= 12:
        raise ConfigError("[difficulty] speed must be 2–12 squares (30 ft = 6)")
    if not 1 <= d.min_rounds <= d.max_rounds:
        raise ConfigError(f"[difficulty] min_rounds ({d.min_rounds}) must be at least 1 and no more than max_rounds ({d.max_rounds})")
