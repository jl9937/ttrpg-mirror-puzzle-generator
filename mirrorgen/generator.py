"""Random puzzle generator (PLAN.md section 6.4).

Each attempt:
1. builds a room from its template, with the beam source, the target and obstacles;
2. asks the goal search for layouts that light the target, and picks one where
   enough mirrors actually steer the beam;
3. scrambles that layout into a starting layout by undoing pushes (so the mirrors
   can be pushed back) and turning mirrors, keeping a few in place;
4. puts trap crystals where near-misses send the beam;
5. solves the result from scratch and keeps it if the cheapest plan is in range;
6. places enemies near the beam's path at the start, middle and end.

Extra pieces (milestone M8) start from the solved layout, so each one matters:
static mirrors and reflective walls are mirrors the solution uses, frozen in
place; a pressure plate turns a static mirror into its solved facing; a colour
filter sits on the solved beam and the target takes its colour (which also makes
the exit a coloured door); a decoy crystal of another colour sits where a near miss
sends the beam; a raised platform sits on the solved beam with a plate that lowers
it; a gate closes a gap in a wall that cuts the party off from a mirror it must
move, with a plate that opens it; a track mirror is scrambled along one line, which
becomes its track; a splitter sits in the source's first beam run.
Everything random comes from one `random.Random(seed)`, so a seed always gives the
same puzzle.
"""

from __future__ import annotations

import copy
import random
from collections import Counter, deque

from dataclasses import replace

from mirrorgen.beam import reflect, trace
from mirrorgen.board import Board, Enemy, Terrain, parse_ascii
from mirrorgen.config import FILTER_COLOURS, DifficultyConfig, GenConfig
from mirrorgen.geometry import Diag, Dir, Pos, pos_to_label
from mirrorgen.puzzle import NotSolvable, Puzzle, make_puzzle
from mirrorgen.solver import search_goal_configs
from mirrorgen.templates import Room, RoomError, build_room

GOAL_NODES = 100_000
PICK_NODES = 20_000  # picking a solution only needs some good layouts, not all of them
PLAN_LAYOUTS = 40  # goal layouts to plan before giving up on a room (each up to PLAN_NODES)
PLAN_UNKNOWN = 3  # layouts that may run out of nodes before a room is given up
PLAN_NODES = 5_000  # layouts that need more are rarely accepted; rejecting them early saves minutes
MIRROR_LETTERS = "ABCDEFGH"
SPLITTER_CHARS = ("/", "\\")
FIXED_LETTERS = [c for c in "abcdefghijklmnpqrstuwxyz"]  # no 'o' (pillar) or 'v' (emitter)
EMITTER_CHAR = {Dir.N: "^", Dir.E: ">", Dir.S: "v", Dir.W: "<"}
DIRS = (Dir.N, Dir.E, Dir.S, Dir.W)


class GenerationFailed(RuntimeError):
    def __init__(self, message: str, reasons: Counter):
        super().__init__(message)
        self.reasons = reasons


class _Reject(Exception):
    pass


def generate(config: GenConfig, seed: int, progress=None, relaxed: list | None = None) -> Puzzle:
    """`progress(attempt, attempts, top_reason)`, if given, is called after each rejected attempt.
    With a `relaxed` list, every `relax_after` failed attempts the setting behind the most common
    rejection since the last loosening is loosened one step (`_loosen`), and what changed is added
    to the list. Without one (the command line), settings are never changed."""
    rng = random.Random(seed)
    reasons: Counter = Counter()
    since: Counter = Counter()
    attempts = config.difficulty.max_attempts
    every = config.difficulty.relax_after
    for i in range(attempts):
        try:
            return _attempt(config, rng, seed)
        except _Reject as r:
            reasons[str(r)] += 1
            since[str(r)] += 1
            if progress is not None:
                progress(i + 1, attempts, reasons.most_common(1)[0][0])
            if relaxed is not None and every and i + 1 == attempts * 3 // 4:
                config, what = _last_resort(config)
                relaxed.append(what)
                since.clear()
            elif relaxed is not None and every and i + 1 == attempts // 2:
                config, what = _fall_back(config)
                relaxed.append(what)
                since.clear()
            elif relaxed is not None and every and (i + 1) % every == 0:
                for why, _n in since.most_common():
                    looser = _loosen(config, why)
                    if looser is not None:
                        config, what = looser
                        relaxed.append(what)
                        break
                since.clear()
    detail = ", ".join(f"{why} ×{n}" for why, n in reasons.most_common())
    raise GenerationFailed(f"no puzzle after {attempts} attempts ({detail})", reasons)


def _fall_back(config: GenConfig):
    """Halfway through the attempts with no room: loosen everything at once, to about the web
    page's Medium level and Normal encounter length in an emptier room."""
    r, p, d = config.room, config.pieces, config.difficulty
    looser = replace(
        config,
        room=replace(r, interior_walls=min(r.interior_walls, 1)),
        pieces=replace(p, pillars=min(p.pillars, 4), track_mirrors=0, movable_mirrors=p.movable_mirrors + p.track_mirrors,
                       trap_crystals=min(p.trap_crystals, 3)),
        difficulty=replace(d, step_by_step="any", min_near_misses=min(d.min_near_misses, 2), max_near_misses=max(d.max_near_misses, 3),
                           min_actions=min(d.min_actions, 8), min_rounds=min(d.min_rounds, 3), max_rounds=max(d.max_rounds, 8),
                           min_spread=min(d.min_spread, 0.4), min_bends=min(d.min_bends, 3)),
    )
    return looser, "halfway with no room: everything loosened to about Medium and Normal length (fewer walls, pillars and traps; no track mirrors)"


def _last_resort(config: GenConfig):
    """Three quarters through the attempts with no room: keep the room's shape and mirrors' number,
    drop what makes rooms hard to plan (pivots, mirrors that can't turn, platforms, pits, glass,
    decoys, walls) and ask only for an easy room."""
    r, p, d = config.room, config.pieces, config.difficulty
    movable = p.movable_mirrors + p.track_mirrors + p.pivot_mirrors
    looser = replace(
        config,
        room=replace(r, interior_walls=0),
        pieces=replace(p, movable_mirrors=movable, track_mirrors=0, pivot_mirrors=0, turnable_mirrors=movable,
                       pillars=min(p.pillars, 2), pits=0, glass=0, platforms=0, decoys=0, trap_crystals=min(p.trap_crystals, 2)),
        difficulty=replace(d, step_by_step="any", min_near_misses=0, max_near_misses=max(d.max_near_misses, 99),
                           min_actions=min(d.min_actions, 6), max_actions=max(d.max_actions, 30), min_rounds=1,
                           max_rounds=max(d.max_rounds, 8), min_spread=min(d.min_spread, 0.3), min_bends=min(d.min_bends, 3),
                           min_moved_mirrors=min(d.min_moved_mirrors, 3)),
    )
    return looser, ("three quarters with no room: last resort, an easy room of the same shape "
                    "(every mirror pushed and turned; no walls inside, platforms, pits, glass or decoys)")


def _loosen(config: GenConfig, why: str):
    """One step looser for a rejection reason: (new config, what changed), or None if nothing
    behind that reason can be loosened. Names match the web page's labels."""
    r, p, d = config.room, config.pieces, config.difficulty

    def room(label, **kw):
        k, v = next(iter(kw.items()))
        return replace(config, room=replace(r, **kw)), f"{label} {getattr(r, k)} → {v}"

    def pieces(label, **kw):
        k, v = next(iter(kw.items()))
        return replace(config, pieces=replace(p, **kw)), f"{label} {getattr(p, k)} → {v}"

    def diff(label, **kw):
        k, v = next(iter(kw.items()))
        return replace(config, difficulty=replace(d, **kw)), f"{label} {getattr(d, k)} → {v}"

    def crowd():  # a less crowded room
        if p.pillars > 2:
            return pieces("Stone pillars", pillars=p.pillars // 2)
        if r.interior_walls > 0:
            return room("Walls inside the room", interior_walls=r.interior_walls - 1)
        return None

    if "shortcut" in why:
        if r.interior_walls > 0:
            return room("Walls inside the room", interior_walls=r.interior_walls - 1)
        if p.pillars > 2:
            return pieces("Stone pillars", pillars=p.pillars // 2)
        if d.min_bends > 3:
            return diff("Fewest mirrors any answer needs", min_bends=d.min_bends - 1)
        return None
    if "track mirror" in why:
        if p.track_mirrors > 0:
            c = replace(config, pieces=replace(p, track_mirrors=p.track_mirrors - 1, movable_mirrors=p.movable_mirrors + 1))
            return c, "one track mirror became a mirror pillar"
        return crowd()
    if "can't turn" in why:
        if p.turnable_mirrors < p.movable_mirrors + p.track_mirrors:
            return pieces("Mirrors that can turn", turnable_mirrors=p.turnable_mirrors + 1)
        return crowd()
    if "too few near misses" in why and d.min_near_misses > 0:
        return diff("Near misses", min_near_misses=d.min_near_misses - 1)
    if "too many near misses" in why:
        return diff("Most near misses", max_near_misses=d.max_near_misses + 1)
    if "first idea" in why or "step by step" in why:
        return diff("Step by step from the light source", step_by_step="any")
    if "sets off a trap" in why or "trap crystals" in why:
        if p.trap_crystals > 0:
            return pieces("Trap crystals", trap_crystals=p.trap_crystals - 1)
        return None
    if "too few combat rounds" in why and d.min_rounds > 1:
        return diff("Fewest combat rounds", min_rounds=d.min_rounds - 1)
    if "too easy" in why and d.min_actions > 0:
        return diff("Fewest pushes and turns", min_actions=max(0, d.min_actions - max(2, d.min_actions // 4)))
    if "too many combat rounds" in why:
        return diff("Most combat rounds", max_rounds=d.max_rounds + 2)
    if "too hard" in why:
        return diff("Most pushes and turns", max_actions=d.max_actions + 5)
    if "spread" in why and d.min_spread > 0:
        return diff("Beam spread", min_spread=round(max(0.0, d.min_spread - 0.1), 2))
    if any(k in why for k in ("planner", "not proven", "crowded", "nowhere")):
        return crowd()
    return None


# --- building the room ---------------------------------------------------------------------


class _Layout:
    """A room being filled in, written out as an ASCII map plus pieces table."""

    def __init__(self, room: Room):
        self.room = room
        self.chars = [[t.value for t in row] for row in room.terrain]
        x, y = room.entry
        self.chars[y][x] = "@"
        self.pieces: dict = {"doors": {k: sorted(pos_to_label(p) for p in v) for k, v in sorted(room.doors.items())}}
        self.specs: dict[str, dict] = {}  # extra pieces-table entries for movable ids (track mirrors)
        self.targets: list[dict] = []  # the target crystals' pieces entries, to colour them later
        self.fixed_letters = iter(FIXED_LETTERS[len(room.fixed_mirrors):])
        for letter, m in zip(FIXED_LETTERS, room.fixed_mirrors):
            self.chars[m.pos[1]][m.pos[0]] = letter
            self.pieces[letter] = {"facing": m.facing.name, "kind": m.kind}
        self.reserved: set[Pos] = {m.pos for m in room.fixed_mirrors}
        self.reserved |= _around(room.entry)
        for cells in room.doors.values():
            for p in cells:
                self.reserved |= _around(p)

    def __deepcopy__(self, memo) -> "_Layout":
        """Copy what changes while a room is filled in; share the room shape, which doesn't."""
        new = object.__new__(_Layout)
        new.room = self.room
        new.chars = [row[:] for row in self.chars]
        new.pieces = copy.deepcopy(self.pieces, memo)
        new.specs = copy.deepcopy(self.specs, memo)
        new.targets = copy.deepcopy(self.targets, memo)
        new.fixed_letters = copy.copy(self.fixed_letters)
        new.reserved = set(self.reserved)
        return new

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
            pieces[mid] = {"facing": facing.name, **self.specs.get(mid, {})}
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


def _target_spec(lay: _Layout, faces: Dir) -> dict:
    spec = {"role": "target", "faces": faces.name}
    if lay.room.exit:
        spec["opens"] = lay.room.exit  # an open room: lighting the target is the goal itself
    lay.targets.append(spec)
    return spec


def beam_spread(board: Board, cells) -> float:
    """How far the beam reaches across the room: the share of the room's rows it crosses, or of
    its columns, whichever is smaller. A beam that runs along one wall scores low; one that
    crosses the room both ways scores near 1. Cells in the wall (beam source, crystals) don't count."""
    inside = [(x, y) for y in range(board.height) for x in range(board.width) if board.terrain[y][x] is not Terrain.WALL]
    hit = [p for p in cells if board.in_bounds(p) and board.terrain[p[1]][p[0]] is not Terrain.WALL]
    if not inside or not hit:
        return 0.0

    def share(axis: int) -> float:
        span = max(p[axis] for p in inside) - min(p[axis] for p in inside) + 1
        return (max(p[axis] for p in hit) - min(p[axis] for p in hit) + 1) / span

    return min(share(0), share(1))


def fewest_mirrors(board: Board) -> int | None:
    """The fewest movable mirrors that could light the target, put anywhere a mirror can stand,
    with every pressure plate held (gates open, platforms down). Movable mirrors already in the
    room don't count: they can be moved. Fixed mirrors turn the beam for free. None if no
    placement lights it; only for rooms with one beam source and one target."""
    targets = [c for c in board.crystals if c.role == "target"]
    if len(board.emitters) != 1 or len(targets) != 1:
        return None
    board = board.apply_plates(frozenset(pl.id for pl in board.plates))
    target = targets[0]
    fixed = {m.pos: m.facing for m in board.mirrors.values() if m.kind in ("static", "reflective_wall")}
    blocked = {Terrain.WALL, Terrain.PILLAR, Terrain.DOOR}
    raised = board.raised_platforms
    others = set(board.crystals_at) | set(board.emitter_at)
    e = board.emitters[0]
    dist = {(e.pos, e.dir): 0}
    queue = deque([(0, e.pos, e.dir)])
    while queue:  # 0-1 breadth-first search: going straight is free, a mirror costs 1
        cost, pos, d = queue.popleft()
        if dist.get((pos, d)) != cost:
            continue
        p = (pos[0] + d.dx, pos[1] + d.dy)
        if not board.in_bounds(p):
            continue
        if p == target.pos:
            if d in target.faces:
                return cost
            continue
        t = board.terrain_at(p)
        if p in others or t in blocked or p in raised:
            continue
        moves = []
        if p in fixed:
            out = reflect(fixed[p], d)
            if out is not None:
                moves.append((cost, out))
        else:
            moves.append((cost, d))
            if t in (Terrain.FLOOR, Terrain.PLATE) and p not in board.splitter_at:
                moves += [(cost + 1, d.cw), (cost + 1, d.ccw)]
        for c, nd in moves:
            if c < dist.get((p, nd), 99):
                dist[(p, nd)] = c
                (queue.appendleft if c == cost else queue.append)((c, p, nd))
    return None


IDLE_KINDS = (Terrain.PIT, Terrain.GLASS, Terrain.PILLAR)


def idle_cells(board: Board, plan, kinds=None) -> list[Pos]:
    """Pits, glass walls and pillars that play no part: not on or next to any beam the party
    sees (at the start, after each move of `plan`), not next to a square a mirror stands on along
    the way, and (pillars) not blocking a shortcut, so that removing them would let fewer mirrors
    light the target."""
    from mirrorgen.safety import _apply

    busy: set[Pos] = set()

    def note(b: Board) -> None:
        beam = trace(b)
        busy.update(beam.cells)
        busy.update(p for p, _ in beam.ends)
        busy.update(m.pos for m in b.mirrors.values())

    b, pusher = board, board.entry
    note(b)
    for a in plan:
        b, pusher = _apply(b, a, pusher)
        note(b)
    near = {(x + dx, y + dy) for x, y in busy for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))}
    fewest = fewest_mirrors(board)
    idle = []
    for y in range(board.height):
        for x in range(board.width):
            if board.terrain[y][x] not in (kinds or IDLE_KINDS) or (x, y) in near:
                continue
            if board.terrain[y][x] in (Terrain.PIT, Terrain.GLASS) and _blocks_a_route(board, (x, y)):
                continue  # it turns a working route into a near miss
            if board.terrain[y][x] is Terrain.PILLAR and fewest is not None:
                rows = [list(r) for r in board.terrain]
                rows[y][x] = Terrain.FLOOR
                without = fewest_mirrors(replace(board, terrain=tuple(tuple(r) for r in rows)))
                if without is not None and without < fewest:
                    continue  # it blocks a shortcut
            idle.append((x, y))
    return idle


def _blocks_a_route(board: Board, cell: Pos) -> bool:
    from mirrorgen.near_miss import real_routes

    rows = [list(r) for r in board.terrain]
    rows[cell[1]][cell[0]] = Terrain.FLOOR
    return len(real_routes(replace(board, terrain=tuple(tuple(r) for r in rows)))) > len(real_routes(board))


def idle_terrain(p: Puzzle) -> list[Pos]:
    """idle_cells for a puzzle, with the plates its solution holds down."""
    return idle_cells(p.board.apply_plates(p.plates_held), p.plan)


BEAM_PASSES = set(".@_=+")  # floor, entry, pit, glass, plate
ROUTE_TRIES = 300


def _diag(into: Dir, out: Dir) -> Diag:
    """The mirror facing that turns a beam travelling `into` so it leaves travelling `out`."""
    return next(f for f in Diag if f.components == frozenset({into.reverse, out}))


def _walk(lay: _Layout, rng: random.Random, pos: Pos, d: Dir, bends: int):
    """A beam route from `pos` travelling `d`, with a mirror at each of `bends` turns. Returns
    (turns, end cell, last direction, cells crossed) or None. Turn cells are free floor, and the
    route never crosses a turn cell or puts a turn on a cell it has already crossed."""
    room = lay.room
    turns: list[tuple[Pos, Dir, Dir]] = []
    path: list[Pos] = []
    for i in range(bends + 1):
        run: list[Pos] = []
        p = pos
        while True:
            p = _step(p, d)
            if not (0 <= p[0] < room.width and 0 <= p[1] < room.height):
                return None
            if any(p == q for q, _, _ in turns):
                return None
            if lay.char(p) in BEAM_PASSES:
                run.append(p)
                continue
            break
        if i == bends:
            return turns, p, d, path + run
        crossed = set(path)
        spots = [q for q in run if lay.char(q) == "." and q not in lay.reserved and q not in crossed]
        if not spots:
            return None
        # favour long runs, so the beam reaches across the room
        q = rng.choices(spots, weights=[run.index(s) + 1 for s in spots])[0]
        path += run[: run.index(q) + 1]
        nd = rng.choice([d.cw, d.ccw])
        turns.append((q, d, nd))
        pos, d = q, nd
    return None


def _route_solution(lay: _Layout, rng: random.Random, n_pick: int, need: int, diff: DifficultyConfig, n_fixed: int = 0):
    """Build the solution on purpose: walk a winding beam route, a mirror at each turn, and put
    the target where it ends (or, with a statue target, walk back from the statue and put the
    beam source there). Keep it only if no shortcut with fewer mirrors lights the target and the
    beam spreads across the room. Returns the filled-in layout and the mirror placements."""
    room = lay.room
    border = _border_cells(lay)
    if not border:
        raise _Reject("no wall for the beam source")
    entries = set(border)
    low = min(max(need, n_fixed + diff.min_bends, n_fixed + diff.min_moved_mirrors), n_pick)  # fixed mirrors turn the beam for free
    for _ in range(ROUTE_TRIES):
        trial = copy.deepcopy(lay)
        if room.statue is not None:
            start, d = room.statue, room.statue_face.reverse  # walk back from the statue
        else:
            start, d = rng.choice(border)
        k = rng.randint(low, n_pick)
        got = _walk(trial, rng, start, d, k)
        if got is None:
            continue
        turns, end, last, _ = got
        if trial.char(end) != "#" or end in trial.reserved:
            continue
        if room.statue is not None:
            if (end, last.reverse) not in entries:
                continue
            trial.put(end, EMITTER_CHAR[last.reverse])
            trial.reserved |= {_step(end, last.reverse)}
            placements = {mid: (q, _diag(b.reverse, a.reverse)) for mid, (q, a, b) in zip(MIRROR_LETTERS, reversed(turns))}
        else:
            trial.put(start, EMITTER_CHAR[d])
            trial.reserved |= {_step(start, d)}
            trial.put(end, "*")
            trial.pieces[pos_to_label(end)] = {"crystals": [_target_spec(trial, last)]}
            trial.reserved |= {_step(end, last.reverse)}
            placements = {mid: (q, _diag(a, b)) for mid, (q, a, b) in zip(MIRROR_LETTERS, turns)}
        bare = trial.board()
        fewest = fewest_mirrors(bare)
        if fewest is None or fewest < diff.min_bends:
            continue  # a shortcut: the party wouldn't need the winding route
        board = trial.board(placements)
        beam = trace(board)
        if not _targets_lit(board) or beam_spread(board, beam.cells) < diff.min_spread:
            continue
        spare = [c for c in trial.free_floor() if c not in beam.cells and c not in {p for p, _ in placements.values()}]
        if len(spare) < n_pick - k:
            raise _Reject("room too crowded")
        for mid, cell in zip(MIRROR_LETTERS[k:n_pick], rng.sample(spare, n_pick - k)):
            placements[mid] = (cell, rng.choice(list(Diag)))
        return trial, placements
    raise _Reject("no winding route without a shortcut")


def _far(a: Pos, b: Pos, room: Room) -> bool:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) >= (room.width + room.height) // 3


def _place_sources_and_targets(lay: _Layout, rng: random.Random, emitters: int, targets: int) -> list[tuple[Pos, Dir]]:
    """Targets first (a statue, or the outer wall), then beam sources far from them."""
    room = lay.room
    placed: list[Pos] = []
    if room.statue is not None:
        face = room.statue_face
        lay.put(room.statue, "*")
        lay.pieces[pos_to_label(room.statue)] = {"crystals": [_target_spec(lay, face), {"role": "trap", "faces": face.reverse.name}]}
        placed.append(room.statue)
        lay.reserved |= {_step(room.statue, face.reverse)}
    while len(placed) < targets:
        border = [(p, d) for p, d in _border_cells(lay) if all(_far(p, q, room) for q in placed)]
        if not border:
            raise _Reject("no place for a target")
        tpos, inward = rng.choice(border)
        lay.put(tpos, "*")
        lay.pieces[pos_to_label(tpos)] = {"crystals": [_target_spec(lay, inward.reverse)]}
        placed.append(tpos)
        lay.reserved |= {_step(tpos, inward)}
    sources: list[tuple[Pos, Dir]] = []
    for _ in range(emitters):
        far = [(p, d) for p, d in _border_cells(lay) if all(_far(p, q, room) for q in placed + [e for e, _ in sources])]
        if not far:
            raise _Reject("no place for the beam source")
        epos, edir = rng.choice(far)
        lay.put(epos, EMITTER_CHAR[edir])
        lay.reserved |= {_step(epos, edir)}
        sources.append((epos, edir))
    return sources


def _place_splitters(lay: _Layout, rng: random.Random, sources: list[tuple[Pos, Dir]], count: int) -> None:
    """The first splitter sits in the first source's opening run, so the beam always meets it."""
    for i in range(count):
        if i == 0:
            epos, edir = sources[0]
            run, p = [], _step(epos, edir)
            while lay.char(p) == ".":
                run.append(p)
                p = _step(p, edir)
            if len(run) < 3:
                raise _Reject("no room for the splitter")
            k = rng.randint(1, min(len(run) - 2, 6))
            cell = run[k]
            lay.reserved |= set(run[: k + 2])  # keep its approach clear of pillars
        else:
            cells = lay.free_floor()
            if not cells:
                raise _Reject("room too crowded")
            cell = rng.choice(cells)
        lay.put(cell, rng.choice(SPLITTER_CHARS))
        lay.reserved |= _around(cell)


def _scatter(lay: _Layout, rng: random.Random, ch: str, count: int) -> None:
    cells = lay.free_floor()
    if len(cells) < count:
        raise _Reject("room too crowded")
    for p in rng.sample(cells, count):
        lay.put(p, ch)


def _beside(cells: set[Pos]) -> set[Pos]:
    return {(x + dx, y + dy) for x, y in cells for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))}


def _scatter_near(lay: _Layout, rng: random.Random, ch: str, count: int, beam_cells: set[Pos], taken: set[Pos]) -> None:
    """Put `count` pits or glass walls on or beside the solved beam (off the mirrors), so they
    are in the party's way; anywhere free if there isn't room near it."""
    if not count:
        return
    openings = {c for o in _gaps(lay, widest=8) for c in o}  # leave the ways between parts of the room open
    free = [c for c in lay.free_floor() if c not in taken and c not in openings]
    near = [c for c in free if c in beam_cells or c in _beside(beam_cells)]
    picks = rng.sample(near, min(count, len(near)))
    rest = [c for c in free if c not in picks]
    if len(picks) + len(rest) < count:
        raise _Reject("room too crowded")
    picks += rng.sample(rest, count - len(picks))
    for c in picks:
        lay.put(c, ch)


def _plant_lures(lay: _Layout, solution: dict, taken: set[Pos], want: int, rng: random.Random, most: int = 6) -> None:
    """Pits on the last turn of other routes that would work, so they look right until the
    last mirror has nowhere to stand (near_miss.plant_lures)."""
    from mirrorgen.near_miss import plant_lures

    openings = {c for o in _gaps(lay, widest=8) for c in o}
    keep = taken | openings | lay.reserved | {lay.room.entry}
    keep |= {c for c in _beside({lay.room.entry})}
    board = lay.board(solution)
    for c in plant_lures(board, keep, want, rng, most):
        if lay.char(c) == ".":
            lay.put(c, "_")


def _move_idle_pillars(lay: _Layout, start: dict, solution: dict, rng: random.Random) -> None:
    """Move each pillar that plays no part (idle_cells, before the plan is known) to a square
    beside the start or solved beam, off both beams and the mirrors."""
    board = lay.board(start)
    solved = lay.board(solution)
    only = (Terrain.PILLAR,)
    idle = set(idle_cells(board, [], only)) & set(idle_cells(solved, [], only))
    pillars = [c for c in idle if lay.char(c) == "o"]
    if not pillars:
        return
    beams = set(trace(board).cells) | set(trace(solved).cells)
    mirrors = {q for q, _ in start.values()} | {q for q, _ in solution.values()}
    spots = [c for c in lay.free_floor() if c in _beside(beams) and c not in beams and c not in mirrors]
    rng.shuffle(spots)
    for old, new in zip(pillars, spots):
        lay.put(old, ".")
        lay.put(new, "o")


# --- solution and scramble -----------------------------------------------------------------


def _good_solutions(lay: _Layout, board0: Board, config: GenConfig, rng: random.Random, need: int) -> list[tuple[dict[str, tuple[Pos, Diag]], set[str]]]:
    """Winning layouts where at least `need` mirrors steer the beam, in random order."""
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
        if len(used) >= need and beam_spread(lay.board(placements), beam.cells) >= config.difficulty.min_spread:
            good.append((placements, used))
    if not good:
        raise _Reject("no solution steers the beam with enough mirrors and spread")
    rng.shuffle(good)
    return good


def _unpush(lay: _Layout, mirrors: dict[str, tuple[Pos, Diag]], mid: str, rng: random.Random, steps: int,
            dirs: tuple[Dir, ...] = DIRS) -> None:
    """Move a mirror backwards along pushes, so pushing can bring it back."""
    taken = lambda: {p for p, _ in mirrors.values()}  # noqa: E731
    for _ in range(steps):
        p, facing = mirrors[mid]
        options = []
        for d in dirs:
            back, stand = _step(p, d.reverse), _step(p, d.reverse, 2)
            # undoing a push in direction d: the mirror was at `back`, the pusher behind it at `stand`
            if lay.char(back) == "." and back not in taken() and lay.char(stand) in ".@" and stand not in taken():
                options.append(back)
        if not options:
            return
        mirrors[mid] = (rng.choice(options), facing)


def _scramble(lay: _Layout, solution: dict[str, tuple[Pos, Diag]], used: set[str], tracks: set[str], config: GenConfig,
             rng: random.Random, turnable: set[str] | None = None, pivots: set[str] = frozenset()) -> dict[str, tuple[Pos, Diag]]:
    """Move mirrors away from the solution, and turn the ones that can turn. Pivot mirrors stay
    where they are and are only turned; mirrors that can't turn keep their facing. `turnable`
    None means every mirror can turn."""
    start = dict(solution)
    can_turn = (lambda mid: True) if turnable is None else (lambda mid: mid in turnable or mid in pivots)
    keepable = sorted(used - tracks - pivots)
    spare = len(used) - max(1, config.difficulty.min_moved_mirrors)  # leave enough mirrors to move
    keep = set(rng.sample(keepable, max(0, min(config.difficulty.keep_in_place, spare, len(keepable)))))
    for mid in sorted(start):
        if mid in keep:
            continue
        before = start[mid]
        if mid in pivots:
            p, facing = start[mid]
            for _ in range(rng.choice([1, 1, 2, 3])):
                facing = facing.cw
            start[mid] = (p, facing)
            continue
        if mid in tracks:  # slide along one line only: that line becomes its track
            axis = rng.choice([(Dir.N, Dir.S), (Dir.E, Dir.W)])
            _unpush(lay, start, mid, rng, rng.randint(2, 5), axis)
            if start[mid][0] == before[0]:
                _unpush(lay, start, mid, rng, rng.randint(2, 5), (Dir.E, Dir.W) if axis[0] is Dir.N else (Dir.N, Dir.S))
            if start[mid][0] == before[0]:
                raise _Reject("a track mirror has nowhere to slide")
        else:
            _unpush(lay, start, mid, rng, rng.randint(2, 6))
            for _ in range(5):  # a random walk can end where it began; a mirror that can't turn must move
                if can_turn(mid) or start[mid][0] != before[0]:
                    break
                start[mid] = before
                _unpush(lay, start, mid, rng, rng.randint(2, 6))
        p, facing = start[mid]
        if can_turn(mid):
            for _ in range(rng.choice([0, 1, 1, 2, 3])):
                facing = facing.cw
        start[mid] = (p, facing)
        if start[mid] == before:  # make sure it changed
            if not can_turn(mid):
                if mid not in used:
                    continue  # a spare mirror, not part of the answer: it can stay put
                raise _Reject("a mirror that can't turn has nowhere to go")
            start[mid] = (p, facing.cw)
    return start


SCRAMBLE_TRIES = 12
SCRAMBLE_SLACK = 3


def push_estimate(board: Board, solution: dict[str, tuple[Pos, Diag]]) -> int | None:
    """A quick estimate of the actions to undo a scramble: for each mirror, the fewest pushes to
    bring it back on its own (ignoring the others) plus the quarter turns. None if a mirror can't
    get back at all."""
    from mirrorgen.pushing import PushMap, rotation_steps

    pm = PushMap(board, allow_pull=False)
    total = 0
    for mid, (pos, facing) in solution.items():
        m = board.mirrors[mid]
        if m.kind in ("static", "reflective_wall"):
            continue
        dist = pm.distances(m).get(pos)
        if dist is None:
            return None
        total += dist + rotation_steps(m.facing, facing)
    return total


def _scramble_enough(lay: _Layout, solution: dict, used: set[str], tracks: set[str], config: GenConfig,
                     rng: random.Random, turnable: set[str] | None = None, pivots: set[str] = frozenset()) -> dict:
    """Scramble until undoing it looks like at least min_actions, so that the expensive planner
    isn't run on rooms that are bound to be too easy; but not far beyond it, since a scramble
    much harder than needed is slow to plan, and the planner often gives up on it. Takes the
    first one within SCRAMBLE_SLACK of the minimum, else the closest one above it."""
    want = config.difficulty.min_actions
    above, above_est = None, None
    for _ in range(SCRAMBLE_TRIES):
        start = _scramble(lay, solution, used, tracks, config, rng, turnable, pivots)
        est = push_estimate(lay.board(start), solution)
        if est is None or est < want:
            continue
        if est <= want + SCRAMBLE_SLACK:
            return start
        if above_est is None or est < above_est:
            above, above_est = start, est
    if above is None:
        raise _Reject("too easy")
    return above


def _track(lay: _Layout, a: Pos, b: Pos, rng: random.Random) -> list[Pos]:
    """A straight run of floor through a and b, reaching a little past both."""
    d = Dir.E if a[1] == b[1] else Dir.S
    lo, hi = min(a, b), max(a, b)
    cells = []
    p = lo
    while p != hi:
        cells.append(p)
        p = _step(p, d)
    cells.append(hi)
    for end, step in ((lo, d.reverse), (hi, d)):
        p = end
        for _ in range(rng.randint(0, 3)):
            p = _step(p, step)
            if lay.char(p) != ".":
                break
            cells.append(p)
    return sorted(cells, key=lambda q: (q[1], q[0]))


def _wall_backed(lay: _Layout, pos: Pos, facing: Diag) -> bool:
    return any(lay.char(_step(pos, d.reverse)) == "#" for d in facing.components)


def _beam_cells_with_dirs(beam) -> list[tuple[Pos, Dir]]:
    out = []
    for seg in beam.segments:
        p = seg.start
        while p != seg.end:
            p = _step(p, seg.dir)
            out.append((p, seg.dir))
    return out


def _construct_solution(lay: _Layout, rng: random.Random, n_pick: int, need: int, targets: int,
                        rules, min_spread: float) -> dict[str, tuple[Pos, Diag]]:
    """Build a winning layout directly (used when there are two targets, where random layouts
    almost never light both): put mirrors one at a time on the live beam, each turning it, then
    put the targets where the finished beams meet the outer wall."""
    room = lay.room
    border = {p for p, _ in _border_cells(lay)}
    for _ in range(40):
        placements: dict[str, tuple[Pos, Diag]] = {}
        k = rng.randint(need, n_pick)
        for mid in MIRROR_LETTERS[:k]:
            taken = {p for p, _ in placements.values()}
            spots = [(c, d) for c, d in _beam_cells_with_dirs(trace(lay.board(placements)))
                     if lay.char(c) == "." and c not in lay.reserved and c not in taken]
            if not spots:
                break
            cell, d = rng.choice(spots)
            placements[mid] = (cell, rng.choice([f for f in Diag if d.reverse in f.components]))
        if len(placements) < k:
            continue
        beam = trace(lay.board(placements))
        if beam.looped or (rules.beam_crossing == "forbidden" and beam.crossings):
            continue
        ends = [(p, d) for (p, why), d in zip(beam.ends, beam.end_dirs) if why == "wall" and p in border]
        if len(beam.ends) != targets or len(ends) != targets or len({p for p, _ in ends}) != targets:
            continue
        used = {m for m, (p, _) in placements.items() if p in beam.cells}
        if len(used) < need or beam_spread(lay.board(placements), beam.cells) < min_spread:
            continue
        for pos, d in ends:
            lay.put(pos, "*")
            lay.pieces[pos_to_label(pos)] = {"crystals": [_target_spec(lay, d)]}
            lay.reserved |= {_step(pos, d.reverse)}
        # spare mirrors anywhere off the beam
        spare = [c for c in lay.free_floor() if c not in beam.cells and c not in {p for p, _ in placements.values()}]
        if len(spare) < n_pick - k:
            raise _Reject("room too crowded")
        for mid, cell in zip(MIRROR_LETTERS[k:n_pick], rng.sample(spare, n_pick - k)):
            placements[mid] = (cell, rng.choice(list(Diag)))
        if not _targets_lit(lay.board(placements)):
            continue
        return placements
    raise _Reject("could not build a layout that lights both targets")


def _assign_roles(lay: _Layout, placements, used: set[str], config: GenConfig, rng: random.Random):
    """Choose which used mirrors become reflective walls, static mirrors and track mirrors."""
    p = config.pieces
    pool = sorted(used)
    backed = [m for m in pool if _wall_backed(lay, *placements[m])]
    if len(backed) < p.reflective_walls:
        return None
    walls = rng.sample(backed, p.reflective_walls)
    rest = [m for m in pool if m not in walls]
    statics = rng.sample(rest, p.static_mirrors)
    rest = [m for m in rest if m not in statics]
    if len(rest) < p.pivot_mirrors:
        return None
    pivots = rng.sample(rest, p.pivot_mirrors)
    rest = [m for m in rest if m not in pivots]
    if len(rest) < max(p.track_mirrors, config.difficulty.min_mirrors_in_solution - p.pivot_mirrors):
        return None
    tracks = rng.sample(rest, p.track_mirrors)
    return walls, statics, tracks, pivots


def _freeze(lay: _Layout, placements, walls, statics, plates: int, beam_cells, rng: random.Random) -> None:
    """Turn chosen mirrors into fixed pieces on the map; the first `plates` static mirrors start
    turned away and get a pressure plate that turns them back."""
    for i, mid in enumerate(sorted(walls) + sorted(statics)):
        pos, facing = placements[mid]
        letter = next(lay.fixed_letters)
        kind = "reflective_wall" if mid in walls else "static"
        start_facing = facing
        if kind == "static" and i - len(walls) < plates:
            steps = rng.randint(1, 3)
            for _ in range(steps):
                start_facing = start_facing.ccw
            cells = [c for c in lay.free_floor() if c not in beam_cells]
            if not cells:
                raise _Reject("no room for the pressure plate")
            plate = rng.choice(cells)
            lay.put(plate, "+")
            lay.pieces[pos_to_label(plate)] = {"plate": [{"rotate_mirror": letter, "steps": steps}]}
            lay.reserved |= {plate}
        lay.put(pos, letter)
        lay.pieces[letter] = {"facing": start_facing.name, "kind": kind}
        lay.reserved |= {pos}


def _targets_lit(board: Board) -> bool:
    """All targets lit and no trap hit, with every pressure plate held (as in the solution)."""
    beam = trace(board.apply_plates(frozenset(pl.id for pl in board.plates)))
    wanted = {c.id for c in board.crystals if c.role == "target"}
    return set(beam.lit) == wanted and not beam.triggered


def _place_filters(lay: _Layout, solution, count: int, beam_cells, rng: random.Random) -> None:
    """One filter on the solved beam, with the first target taking its colour; the rest are decoys."""
    if not count:
        return
    colours = rng.sample(FILTER_COLOURS, count)
    mirror_cells = {p for p, _ in solution.values()}
    candidates = sorted(c for c in beam_cells if lay.char(c) == "." and c not in mirror_cells and c not in lay.reserved)
    rng.shuffle(candidates)
    target = lay.targets[0]
    for cell in candidates[:30]:
        lay.put(cell, "$")
        lay.pieces[pos_to_label(cell)] = {"filter": colours[0]}
        target["colour"] = colours[0]
        if _targets_lit(lay.board(solution)):
            lay.reserved |= {cell}
            break
        lay.put(cell, ".")
        del lay.pieces[pos_to_label(cell)]
        del target["colour"]
    else:
        raise _Reject("no place for the colour filter")
    for colour in colours[1:]:
        cells = [c for c in lay.free_floor() if c not in beam_cells]
        if not cells:
            raise _Reject("room too crowded")
        cell = rng.choice(cells)
        lay.put(cell, "$")
        lay.pieces[pos_to_label(cell)] = {"filter": colour}


def _place_enemies(puzzle: Puzzle, count: int, rng: random.Random) -> Puzzle:
    """Enemies wait near the beam's path at the start, half way and at the end, never in the start beam."""
    if not count:
        return puzzle
    board = puzzle.board
    report = puzzle.safety()
    beams = [report.start, report.steps[len(report.steps) // 2].beam if report.steps else report.start, report.final]
    start_cells = set(report.start.cells)
    mirror_cells = {m.pos for m in board.mirrors.values()} | {m.pos for m in puzzle.final_board().mirrors.values()}
    blocked = start_cells | mirror_cells | _around(board.entry)
    floor = [(x, y) for y in range(board.height) for x in range(board.width)
             if board.is_walkable((x, y)) and (x, y) not in blocked]
    chosen: list[Pos] = []
    for i in range(count):
        cells = set(beams[i % 3].cells)
        near = [q for q in floor if q not in chosen and any(max(abs(q[0] - x), abs(q[1] - y)) <= 2 for x, y in cells)]
        if not near:
            raise _Reject("no room for the enemies")
        chosen.append(rng.choice(near))
    enemies = tuple(Enemy(f"E{i + 1}", pos, "") for i, pos in enumerate(chosen))
    return replace(puzzle, board=replace(board, enemies=enemies))


# --- how much reasoning the room takes (difficulty levels, agreed 2026-12-17) ------------------


def _check_reasoning(lay: _Layout, board: Board, start: dict, solution: dict, d) -> None:
    """Near misses between min and max (counting those that fail after `near_miss_depth`+
    mirrors), and the plain step-by-step approach working or failing as `step_by_step` asks.
    "works" also means building the real route from the source, one mirror at a time in beam
    order, never sets off a trap."""
    from mirrorgen.near_miss import deception_score, first_idea

    if d.min_near_misses or d.max_near_misses < 99:
        score = deception_score(board, min_depth=d.near_miss_depth)
        if score is not None and score < d.min_near_misses:
            raise _Reject("too few near misses")
        if score is not None and score > d.max_near_misses:
            raise _Reject("too many near misses")
    if d.step_by_step == "any":
        return
    idea = first_idea(board, d.near_miss_depth)
    if idea is None:
        return  # more than one beam: no single path from the source to follow
    if d.step_by_step == "fails" and idea != "near miss":
        raise _Reject("the first idea is the answer")
    if d.step_by_step == "works":
        if idea != "real":
            raise _Reject("step by step from the source doesn't work")
        order = list(trace(lay.board(solution)).cells)
        on_route = sorted((m for m in solution if solution[m][0] in order), key=lambda m: order.index(solution[m][0]))
        layout = dict(start)
        for mid in on_route:
            layout[mid] = solution[mid]
            if trace(lay.board(layout)).triggered:
                raise _Reject("building the route from the source sets off a trap")


# --- traps -----------------------------------------------------------------------------------


def _near_miss_walls(lay: _Layout, layouts: list[dict[str, tuple[Pos, Diag]]]) -> Counter:
    """Where the beam hits a wall when one mirror is turned or pushed one square."""
    return Counter(end for end, _d, _colour in _near_miss_ends(lay, layouts))


def _near_miss_ends(lay: _Layout, layouts: list[dict[str, tuple[Pos, Diag]]]) -> list[tuple[Pos, Dir, str]]:
    """(wall square, travel direction, beam colour) for every beam that hits a wall when
    one mirror is turned or pushed one square."""
    out: list[tuple[Pos, Dir, str]] = []
    for placements in layouts:
        taken = {p for p, _ in placements.values()}
        for mid in sorted(placements):
            p, facing = placements[mid]
            variants = []
            f = facing
            for _ in range(3):
                f = f.cw
                variants.append({**placements, mid: (p, f)})
            track = lay.specs.get(mid, {}).get("track")
            for d in DIRS:
                q = _step(p, d)
                if lay.char(q) == "." and q not in taken and (track is None or pos_to_label(q) in track):
                    variants.append({**placements, mid: (q, facing)})
            for v in variants:
                beam = trace(lay.board(v))
                for (end, why), d, colour in zip(beam.ends, beam.end_dirs, beam.end_colours):
                    if why == "wall":
                        out.append((end, d, colour))
    return out


def _place_decoys(lay: _Layout, start: dict, solution: dict, count: int, rng: random.Random) -> None:
    """Decoy crystals where near misses send a beam of another colour than the target needs:
    they light up, and nothing happens."""
    if not count:
        return
    target_colour = lay.targets[0].get("colour")
    banned = {p for p, _ in trace(lay.board(start)).ends} | {p for p, _ in trace(lay.board(solution)).ends}
    room = lay.room

    def ok(p: Pos, d: Dir) -> bool:
        return lay.char(p) == "#" and p not in banned and room.is_floor(_step(p, d.reverse))

    hits = Counter((p, d, colour) for p, d, colour in _near_miss_ends(lay, [start, solution]) if colour != target_colour and ok(p, d))
    chosen: list[tuple[Pos, Dir, str]] = []
    for p, d, colour in sorted(hits, key=lambda k: (-hits[k], k[0][1], k[0][0], k[1].name, k[2])):
        if len(chosen) < count and all(max(abs(p[0] - q[0]), abs(p[1] - q[1])) > 2 for q, _, _ in chosen):
            chosen.append((p, d, colour))
    if len(chosen) < count:  # no near miss of another colour: any wall square, in the beam's own colour
        colour = next(c for c in ("green", *FILTER_COLOURS) if c != target_colour)
        spare = sorted((p, d) for p, d in _border_cells(lay) if ok(p, d.reverse) and all(p != q for q, _, _ in chosen))
        if len(spare) < count - len(chosen):
            raise _Reject("no place for the decoy crystal")
        chosen += [(p, d.reverse, colour) for p, d in rng.sample(spare, count - len(chosen))]
    for p, d, colour in chosen:
        lay.put(p, "*")
        lay.pieces[pos_to_label(p)] = {"crystals": [{"role": "decoy", "faces": d.name, "colour": colour}]}


def _place_platforms(lay: _Layout, solution, count: int, beam_cells, rng: random.Random) -> None:
    """A raised platform on the solved beam, and a pressure plate (off the beam) that lowers it."""
    mirror_cells = {p for p, _ in solution.values()}
    for _ in range(count):
        candidates = sorted(c for c in beam_cells if lay.char(c) == "." and c not in mirror_cells and c not in lay.reserved)
        rng.shuffle(candidates)
        for cell in candidates[:30]:
            plates = [c for c in lay.free_floor() if c not in beam_cells and c != cell]
            if not plates:
                raise _Reject("no room for the platform's pressure plate")
            plate = rng.choice(plates)
            label = pos_to_label(cell)
            lay.put(cell, "&")
            lay.pieces[label] = {"platform": "raised"}
            lay.put(plate, "+")
            lay.pieces[pos_to_label(plate)] = {"plate": [{"lower_platform": label}]}
            if _targets_lit(lay.board(solution)):
                lay.reserved |= _around(cell) | {plate}
                break
            for c in (cell, plate):
                lay.put(c, ".")
                del lay.pieces[pos_to_label(c)]
        else:
            raise _Reject("no place for the platform")


def _gaps(lay: _Layout, widest: int = 3) -> list[list[Pos]]:
    """Gaps 1–`widest` squares wide in a wall: straight runs of floor with wall at both ends."""
    room = lay.room

    def inside(p: Pos) -> bool:
        return 0 <= p[0] < room.width and 0 <= p[1] < room.height

    out = []
    for d in (Dir.E, Dir.S):
        for y in range(room.height):
            for x in range(room.width):
                p = (x, y)
                if lay.char(p) != "." or not inside(_step(p, d.reverse)) or lay.char(_step(p, d.reverse)) != "#":
                    continue
                run, q = [p], _step(p, d)
                while len(run) <= widest and inside(q) and lay.char(q) == ".":
                    run.append(q)
                    q = _step(q, d)
                if len(run) <= widest and inside(q) and lay.char(q) == "#":
                    out.append(run)
    return out


def _flood(cells: set[Pos], start: Pos) -> set[Pos]:
    if start not in cells:
        return set()
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q in cells and q not in seen:
                seen.add(q)
                todo.append(q)
    return seen


def _place_gates(lay: _Layout, start: dict, solution: dict, count: int, rng: random.Random) -> None:
    """Close a gap in a wall with a door, so the party cannot reach a mirror it has to move, and
    put a pressure plate on the party's side that opens it."""
    room = lay.room
    for i in range(count):
        gid = "gate" if count == 1 else f"gate {i + 1}"
        beams = set(trace(lay.board(start)).cells) | set(trace(lay.board(solution)).cells)
        mirror_cells = {p for p, _ in start.values()} | {p for p, _ in solution.values()}
        moved = [mid for mid in sorted(start) if start[mid] != solution[mid]]
        walk = {(x, y) for y in range(room.height) for x in range(room.width) if lay.char((x, y)) in ".@+"}
        options = []
        for run in _gaps(lay):
            if any(c in beams or c in mirror_cells or c in lay.reserved for c in run):
                continue
            region = _flood(walk - set(run), room.entry)
            cut_off = [m for m in moved if not _around(start[m][0]) & region]
            if not cut_off:
                continue
            plates = [c for c in lay.free_floor() if c in region and c not in beams]
            if plates:
                options.append((len(run), run, plates))
        if not options:
            options = _gate_split(lay, start, solution, moved, beams, mirror_cells, walk, rng)
        if not options:
            raise _Reject("no place for a gate")
        narrowest = min(n for n, _, _ in options)
        _, run, plates = rng.choice([o for o in options if o[0] == narrowest])
        for c in run:
            lay.put(c, "%")
        lay.pieces["doors"][gid] = sorted(pos_to_label(c) for c in run)
        plate = rng.choice(plates)
        lay.put(plate, "+")
        lay.pieces[pos_to_label(plate)] = {"plate": [{"open_door": gid}]}
        lay.reserved |= {c for r in run for c in _around(r)} | {plate}


def _gate_split(lay: _Layout, start: dict, solution: dict, moved: list[str], beams: set, mirror_cells: set,
                walk: set, rng: random.Random) -> list:
    """When no gap shuts a moved mirror away on its own: make 1-2 squares of an opening the
    gate, and close the room's other openings one at a time until, with the gate shut, the
    party can't reach some moved mirror's start or end square. A closed square the beam crosses
    becomes a glass window (the beam passes, people don't); the rest become wall. Mirrors can't
    cross doors (PLAN.md 2), so the mirror must start and end on the far side. Every square must
    still be reachable once the gate opens. Changes the layout; returns one option or none."""
    if not moved:
        return []
    room = lay.room
    openings = [o for o in _gaps(lay, widest=8)
                if not any(c in mirror_cells or c in lay.reserved for c in o)]
    rng.shuffle(openings)

    def near(c: Pos, region: set) -> bool:
        return bool(_around(c) & region)

    for o in openings[:8]:
        subs = [o[k:k + w] for w in (1, 2) for k in range(len(o) - w + 1)]
        subs = [r for r in subs if not any(c in beams for c in r)]
        if not subs:
            continue
        gate = rng.choice(subs)
        closed: set[Pos] = set(o) - set(gate)
        others = [h for h in openings if h is not o]
        rng.shuffle(others)
        found = None
        for h in [None] + others:
            if h is not None:
                closed |= set(h)
            shut = _flood(walk - closed - set(gate), room.entry)
            cut = [m for m in moved if not near(start[m][0], shut) and not near(solution[m][0], shut)]
            if cut:
                found = shut
                break
        if found is None:
            continue
        reachable = _flood(walk - closed, room.entry)
        if reachable != walk - closed:
            continue  # something got sealed off for good
        plates = [c for c in lay.free_floor() if c in found and c not in beams and c not in closed]
        if not plates:
            continue
        for c in closed:
            lay.put(c, "=" if c in beams else "#")
        return [(len(gate), gate, plates)]
    return []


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
    p = config.pieces
    route = p.emitters == 1 and p.targets == 1 and p.splitters == 0  # one beam: build a winding route
    build = p.targets > 1 and room.statue is None  # build the solution, then put the targets at the beam ends
    sources = _place_sources_and_targets(lay, rng, 0 if route else p.emitters, 0 if build or route else p.targets)
    _place_splitters(lay, rng, sources, p.splitters)
    _scatter(lay, rng, "o", p.pillars)
    # pits and glass come later, near the solved beam, where they get in the way

    n_fixed = p.static_mirrors + p.reflective_walls
    n_pick = p.movable_mirrors + p.track_mirrors + p.pivot_mirrors + n_fixed
    need = max(config.difficulty.min_mirrors_in_solution + n_fixed, n_fixed + p.track_mirrors)
    if route:
        lay, built = _route_solution(lay, rng, n_pick, need, config.difficulty, n_fixed)
        beam = trace(lay.board(built))
        candidates = [(built, {m for m, (q, _) in built.items() if q in beam.cells})]
    elif build:
        built = _construct_solution(lay, rng, n_pick, need, p.targets, config.rules, config.difficulty.min_spread)
        beam = trace(lay.board(built))
        candidates = [(built, {m for m, (q, _) in built.items() if q in beam.cells})]
    else:
        cells = lay.free_floor()
        if len(cells) < n_pick:
            raise _Reject("room too crowded")
        temp = {mid: (cell, rng.choice(list(Diag))) for mid, cell in zip(MIRROR_LETTERS, rng.sample(cells, n_pick))}
        candidates = _good_solutions(lay, lay.board(temp), config, rng, need)
    for placements, used in candidates:
        roles = _assign_roles(lay, placements, used, config, rng)
        if roles:
            break
    else:
        raise _Reject("no solution fits the fixed and track mirrors")
    walls, statics, tracks, pivots = roles
    solved_cells = set(trace(lay.board(placements)).cells)
    _freeze(lay, placements, walls, statics, p.plates, solved_cells, rng)
    # the remaining mirrors, relabelled A, B, C...
    rename = dict(zip(sorted(m for m in placements if m not in walls and m not in statics), MIRROR_LETTERS))
    solution = {rename[m]: v for m, v in placements.items() if m in rename}
    used = {rename[m] for m in used if m in rename}
    tracks = {rename[m] for m in tracks}
    pivots = {rename[m] for m in pivots}
    # which pushed mirrors can also turn (PLAN section 2: by default they can't)
    turnable = set(rng.sample(sorted(set(solution) - pivots), p.turnable_mirrors))
    for mid in solution:
        lay.specs[mid] = {"kind": "pivot"} if mid in pivots else {"turnable": mid in turnable}
    _place_filters(lay, solution, p.filters, solved_cells, rng)
    _place_platforms(lay, solution, p.platforms, solved_cells, rng)
    taken = {q for q, _ in solution.values()}
    _scatter_near(lay, rng, "_", p.pits, solved_cells, taken)
    _scatter_near(lay, rng, "=", p.glass, solved_cells, taken)
    if route and config.difficulty.min_near_misses:
        _plant_lures(lay, solution, taken, config.difficulty.min_near_misses, rng, most=2 if p.gates else 6)

    start = _scramble_enough(lay, solution, used, tracks, config, rng, turnable, pivots)
    for mid in sorted(tracks):
        lay.specs[mid] = {**lay.specs[mid], "kind": "track", "track": [pos_to_label(c) for c in _track(lay, start[mid][0], solution[mid][0], rng)]}
    _move_idle_pillars(lay, start, solution, rng)

    beam = trace(lay.board(start))
    if beam.lit:
        raise _Reject("the start already lights the target")
    if room.entry in beam.cells:
        raise _Reject("the start beam crosses the entry")
    _place_decoys(lay, start, solution, p.decoys, rng)
    _place_traps(lay, start, solution, p.trap_crystals, rng)
    _place_gates(lay, start, solution, p.gates, rng)
    board = lay.board(start)
    beam = trace(board)
    if beam.triggered or beam.lit:
        raise _Reject("the start sets off a trap")

    _check_reasoning(lay, board, start, solution, config.difficulty)  # cheap: before the planner runs
    try:
        puzzle = make_puzzle(board, config.rules, name=config.name, seed=seed, max_nodes=PLAN_NODES, goal_max_nodes=GOAL_NODES, max_layouts=PLAN_LAYOUTS, max_unknown=PLAN_UNKNOWN)
    except NotSolvable:
        raise _Reject("the planner found no plan") from None
    if not puzzle.proven_cheapest:
        raise _Reject("cheapest plan not proven")
    d = config.difficulty
    if puzzle.cost < d.min_actions:
        raise _Reject("too easy")
    if puzzle.cost > d.max_actions:
        raise _Reject("too hard")
    puzzle = replace(puzzle, party_size=d.party_size, speed=d.speed)
    try:
        rounds = puzzle.rounds().rounds
    except ValueError:  # the estimate's PCs can't follow this plan (a gate shut them out)
        raise _Reject("no combat-rounds estimate") from None
    if rounds < d.min_rounds:
        raise _Reject("too few combat rounds")
    if rounds > d.max_rounds:
        raise _Reject("too many combat rounds")
    final = puzzle.final_board()
    end = trace(final)
    on_beam = [m for m in final.mirrors.values() if m.kind in ("movable", "track", "pivot") and m.pos in end.cells]
    if len(on_beam) < d.min_mirrors_in_solution:
        raise _Reject("the cheapest solution uses too few mirrors")
    if beam_spread(final, end.cells) < d.min_spread:
        raise _Reject("the solved beam doesn't spread across the room")
    if idle_terrain(puzzle):
        raise _Reject("a pit, glass wall or pillar plays no part")
    if len({a.mirror_id for a in puzzle.plan}) < d.min_moved_mirrors:
        raise _Reject("the cheapest solution moves too few mirrors")
    if route and (fewest_mirrors(board) or 0) < d.min_bends:
        raise _Reject("a shortcut needs fewer mirrors")
    fixed_ids = {m.id for m in board.mirrors.values() if m.kind in ("static", "reflective_wall")} - {m.id for m in board.mirrors.values() if m.pos in {f.pos for f in room.fixed_mirrors}}
    if any(final.mirrors[m].pos not in end.cells for m in fixed_ids):
        raise _Reject("the cheapest solution skips a fixed mirror")
    if any(final.mirrors[m].pos == board.mirrors[m].pos for m in tracks):
        raise _Reject("the cheapest solution leaves a track mirror where it is")
    if any(pl.pos in end.cells for pl in board.plates if any(e.kind == "rotate_mirror" for e in pl.effects)):
        raise _Reject("the solved beam crosses a pressure plate")
    if {pl.id for pl in board.plates} - (puzzle.plates_held | final.pressed_plates):
        raise _Reject("the cheapest solution does not need the pressure plate")
    if any(sp.pos not in end.cells for sp in board.splitters[:1]):
        raise _Reject("the cheapest solution skips the splitter")
    return _place_enemies(puzzle, p.enemies, rng)
