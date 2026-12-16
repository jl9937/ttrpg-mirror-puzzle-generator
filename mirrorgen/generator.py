"""Random puzzle generator (PLAN.md section 6.4).

Each attempt:
1. builds a room from its template, with the beam source, the target and obstacles;
2. asks the goal search for layouts that light the target, and picks one where
   enough mirrors actually steer the beam;
3. scrambles that layout into a starting layout by undoing pushes (so the mirrors
   can be pushed back) and turning mirrors, keeping a few in place;
4. puts trap crystals where near-misses send the beam;
5. solves the result from scratch and keeps it if the cheapest plan is in range.
Everything random comes from one `random.Random(seed)`, so a seed always gives the
same puzzle.
"""

from __future__ import annotations

import random
from collections import Counter

from mirrorgen.beam import trace
from mirrorgen.board import Board, parse_ascii
from mirrorgen.config import GenConfig
from mirrorgen.geometry import Diag, Dir, Pos, pos_to_label
from mirrorgen.puzzle import NotSolvable, Puzzle, make_puzzle
from mirrorgen.solver import search_goal_configs
from mirrorgen.templates import Room, RoomError, build_room

GOAL_NODES = 100_000
PICK_NODES = 20_000  # picking a solution only needs some good layouts, not all of them
PLAN_NODES = 50_000
MIRROR_LETTERS = "ABCDEFGH"
FIXED_LETTERS = [c for c in "abcdefghijklmnpqrstuwxyz"]  # no 'o' (pillar) or 'v' (emitter)
EMITTER_CHAR = {Dir.N: "^", Dir.E: ">", Dir.S: "v", Dir.W: "<"}
DIRS = (Dir.N, Dir.E, Dir.S, Dir.W)


class GenerationFailed(RuntimeError):
    def __init__(self, message: str, reasons: Counter):
        super().__init__(message)
        self.reasons = reasons


class _Reject(Exception):
    pass


def generate(config: GenConfig, seed: int) -> Puzzle:
    rng = random.Random(seed)
    reasons: Counter = Counter()
    attempts = config.difficulty.max_attempts
    for _ in range(attempts):
        try:
            return _attempt(config, rng, seed)
        except _Reject as r:
            reasons[str(r)] += 1
    detail = ", ".join(f"{why} ×{n}" for why, n in reasons.most_common())
    raise GenerationFailed(f"no puzzle after {attempts} attempts ({detail})", reasons)


# --- building the room ---------------------------------------------------------------------


class _Layout:
    """A room being filled in, written out as an ASCII map plus pieces table."""

    def __init__(self, room: Room):
        self.room = room
        self.chars = [[t.value for t in row] for row in room.terrain]
        x, y = room.entry
        self.chars[y][x] = "@"
        self.pieces: dict = {"doors": {k: sorted(pos_to_label(p) for p in v) for k, v in sorted(room.doors.items())}}
        for letter, m in zip(FIXED_LETTERS, room.fixed_mirrors):
            self.chars[m.pos[1]][m.pos[0]] = letter
            self.pieces[letter] = {"facing": m.facing.name, "kind": m.kind}
        self.reserved: set[Pos] = {m.pos for m in room.fixed_mirrors}
        self.reserved |= _around(room.entry)
        for cells in room.doors.values():
            for p in cells:
                self.reserved |= _around(p)

    def char(self, p: Pos) -> str:
        return self.chars[p[1]][p[0]]

    def put(self, p: Pos, ch: str) -> None:
        self.chars[p[1]][p[0]] = ch

    def free_floor(self) -> list[Pos]:
        return [(x, y) for y in range(self.room.height) for x in range(self.room.width)
                if self.chars[y][x] == "." and (x, y) not in self.reserved]

    def board(self, mirrors: dict[str, tuple[Pos, Diag]] | None = None) -> Board:
        chars = [row[:] for row in self.chars]
        pieces = dict(self.pieces)
        for mid, (p, facing) in sorted((mirrors or {}).items()):
            chars[p[1]][p[0]] = mid
            pieces[mid] = {"facing": facing.name}
        return parse_ascii("\n".join("".join(r) for r in chars), pieces)


def _around(p: Pos) -> set[Pos]:
    x, y = p
    return {(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)}


def _step(p: Pos, d: Dir, n: int = 1) -> Pos:
    return (p[0] + d.dx * n, p[1] + d.dy * n)


def _border_cells(lay: _Layout) -> list[tuple[Pos, Dir]]:
    """Outer-wall cells next to floor, with the direction pointing into the room."""
    room = lay.room
    out = []
    for y in range(room.height):
        for x in range(room.width):
            if lay.chars[y][x] != "#":
                continue
            for d in DIRS:
                edge = (d is Dir.E and x == 0) or (d is Dir.W and x == room.width - 1) or \
                       (d is Dir.S and y == 0) or (d is Dir.N and y == room.height - 1)
                if edge and room.is_floor(_step((x, y), d)) and _step((x, y), d) not in lay.reserved:
                    out.append(((x, y), d))
    return out


def _place_source_and_target(lay: _Layout, rng: random.Random) -> None:
    room = lay.room
    border = _border_cells(lay)
    opens = {"opens": room.exit} if room.exit else {}  # an open room: lighting the target is the goal itself
    if room.statue is not None:
        sx, sy = room.statue
        face = room.statue_face
        lay.put(room.statue, "*")
        lay.pieces[pos_to_label(room.statue)] = {"crystals": [
            {"role": "target", "faces": face.name, **opens}, {"role": "trap", "faces": face.reverse.name}]}
        target, target_front = room.statue, _step(room.statue, face.reverse)
    else:
        tpos, inward = rng.choice(border)
        lay.put(tpos, "*")
        lay.pieces[pos_to_label(tpos)] = {"crystals": [{"role": "target", "faces": inward.reverse.name, **opens}]}
        target, target_front = tpos, _step(tpos, inward)
    lay.reserved |= {target_front}
    far = [(p, d) for p, d in border if lay.char(p) == "#" and abs(p[0] - target[0]) + abs(p[1] - target[1]) >= (room.width + room.height) // 3]
    if not far:
        raise _Reject("no place for the beam source")
    epos, edir = rng.choice(far)
    lay.put(epos, EMITTER_CHAR[edir])
    lay.reserved |= {_step(epos, edir)}


def _scatter(lay: _Layout, rng: random.Random, ch: str, count: int) -> None:
    cells = lay.free_floor()
    if len(cells) < count:
        raise _Reject("room too crowded")
    for p in rng.sample(cells, count):
        lay.put(p, ch)


# --- solution and scramble -----------------------------------------------------------------


def _pick_solution(lay: _Layout, board0: Board, config: GenConfig, rng: random.Random) -> tuple[dict[str, tuple[Pos, Diag]], set[str]]:
    search = search_goal_configs(board0, config.rules, max_nodes=PICK_NODES)
    layouts: dict[frozenset, dict[str, tuple[Pos, Diag]]] = {}
    for cfg in search.configs:
        if any(pos == lay.room.entry for pos, _ in cfg.placements.values()):
            continue  # a mirror parked on the entry square would shut the party out
        key = frozenset(cfg.placements.values())
        layouts.setdefault(key, cfg.placements)
    good = []
    for key in sorted(layouts, key=lambda k: sorted((p[1], p[0], f.name) for p, f in k)):
        placements = layouts[key]
        beam = trace(lay.board(placements))
        used = {mid for mid, (p, _) in placements.items() if p in beam.cells}
        if len(used) >= config.difficulty.min_mirrors_in_solution:
            good.append((placements, used))
    if not good:
        raise _Reject("no solution steers the beam with enough mirrors")
    return rng.choice(good)


def _unpush(lay: _Layout, mirrors: dict[str, tuple[Pos, Diag]], mid: str, rng: random.Random, steps: int) -> None:
    """Move a mirror backwards along pushes, so pushing can bring it back."""
    taken = lambda: {p for p, _ in mirrors.values()}  # noqa: E731
    for _ in range(steps):
        p, facing = mirrors[mid]
        options = []
        for d in DIRS:
            back, stand = _step(p, d.reverse), _step(p, d.reverse, 2)
            # undoing a push in direction d: the mirror was at `back`, the pusher behind it at `stand`
            if lay.char(back) == "." and back not in taken() and lay.char(stand) in ".@" and stand not in taken():
                options.append(back)
        if not options:
            return
        mirrors[mid] = (rng.choice(options), facing)


def _scramble(lay: _Layout, solution: dict[str, tuple[Pos, Diag]], used: set[str], config: GenConfig, rng: random.Random) -> dict[str, tuple[Pos, Diag]]:
    start = dict(solution)
    keep = set(rng.sample(sorted(used), min(config.difficulty.keep_in_place, len(used) - 1)))
    for mid in sorted(start):
        if mid in keep:
            continue
        before = start[mid]
        _unpush(lay, start, mid, rng, rng.randint(2, 6))
        p, facing = start[mid]
        for _ in range(rng.choice([0, 1, 1, 2, 3])):
            facing = facing.cw
        start[mid] = (p, facing)
        if start[mid] == before:  # make sure it changed
            start[mid] = (p, facing.cw)
    return start


# --- traps -----------------------------------------------------------------------------------


def _near_miss_walls(lay: _Layout, layouts: list[dict[str, tuple[Pos, Diag]]]) -> Counter:
    """Where the beam hits a wall when one mirror is turned or pushed one square."""
    hits: Counter = Counter()
    for placements in layouts:
        taken = {p for p, _ in placements.values()}
        for mid in sorted(placements):
            p, facing = placements[mid]
            variants = []
            f = facing
            for _ in range(3):
                f = f.cw
                variants.append({**placements, mid: (p, f)})
            for d in DIRS:
                q = _step(p, d)
                if lay.char(q) == "." and q not in taken:
                    variants.append({**placements, mid: (q, facing)})
            for v in variants:
                for end, why in trace(lay.board(v)).ends:
                    if why == "wall":
                        hits[end] += 1
    return hits


def _place_traps(lay: _Layout, start: dict, solution: dict, count: int, rng: random.Random) -> None:
    if not count:
        return
    start_beam = trace(lay.board(start))
    final_beam = trace(lay.board(solution))
    banned = {p for p, _ in start_beam.ends} | {p for p, _ in final_beam.ends}
    hits = _near_miss_walls(lay, [start, solution])
    room = lay.room

    def ok(p: Pos) -> bool:
        return lay.char(p) == "#" and p not in banned and any(room.is_floor(_step(p, d)) for d in DIRS)

    ranked = sorted((p for p in hits if ok(p)), key=lambda p: (-hits[p], p[1], p[0]))
    chosen = ranked[:count]
    if len(chosen) < count:
        spare = sorted(p for p in ((x, y) for y in range(room.height) for x in range(room.width)) if ok(p) and p not in chosen)
        chosen += rng.sample(spare, min(count - len(chosen), len(spare)))
    if len(chosen) < count:
        raise _Reject("no room for the trap crystals")
    for p in chosen:
        lay.put(p, "!")


# --- one attempt ---------------------------------------------------------------------------


def _attempt(config: GenConfig, rng: random.Random, seed: int) -> Puzzle:
    try:
        room = build_room(config, rng)
    except RoomError as e:
        raise _Reject(str(e)) from None
    lay = _Layout(room)
    _place_source_and_target(lay, rng)
    p = config.pieces
    _scatter(lay, rng, "o", p.pillars)
    _scatter(lay, rng, "_", p.pits)
    _scatter(lay, rng, "=", p.glass)

    cells = lay.free_floor()
    if len(cells) < p.movable_mirrors:
        raise _Reject("room too crowded")
    temp = {mid: (cell, rng.choice(list(Diag))) for mid, cell in zip(MIRROR_LETTERS, rng.sample(cells, p.movable_mirrors))}
    solution, used = _pick_solution(lay, lay.board(temp), config, rng)
    start = _scramble(lay, solution, used, config, rng)

    beam = trace(lay.board(start))
    if beam.lit:
        raise _Reject("the start already lights the target")
    _place_traps(lay, start, solution, p.trap_crystals, rng)
    board = lay.board(start)
    beam = trace(board)
    if beam.triggered or beam.lit:
        raise _Reject("the start sets off a trap")

    try:
        puzzle = make_puzzle(board, config.rules, name=config.name, seed=seed, max_nodes=PLAN_NODES, goal_max_nodes=GOAL_NODES)
    except NotSolvable:
        raise _Reject("the planner found no plan") from None
    if not puzzle.proven_cheapest:
        raise _Reject("cheapest plan not proven")
    d = config.difficulty
    if puzzle.cost < d.min_actions:
        raise _Reject("too easy")
    if puzzle.cost > d.max_actions:
        raise _Reject("too hard")
    final = puzzle.final_board()
    end = trace(final)
    on_beam = [m for m in final.mirrors.values() if m.kind == "movable" and m.pos in end.cells]
    if len(on_beam) < d.min_mirrors_in_solution:
        raise _Reject("the cheapest solution uses too few mirrors")
    return puzzle

