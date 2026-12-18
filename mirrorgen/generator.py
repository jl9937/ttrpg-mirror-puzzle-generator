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
import itertools
import random
from collections import Counter, deque

from dataclasses import replace

from mirrorgen.beam import reflect, trace
from mirrorgen.board import Board, Enemy, Mirror, Terrain, parse_ascii
from mirrorgen.config import FILTER_COLOURS, DifficultyConfig, GenConfig
from mirrorgen.geometry import Diag, Dir, Pos, label_to_pos, pos_to_label
from mirrorgen.puzzle import NotSolvable, Puzzle, make_puzzle
from mirrorgen.near_miss import backward_idea, near_misses, reversed_boards, deception_score, first_idea, plant_lures, real_routes
from mirrorgen.pushing import PushMap, rotation_steps
from mirrorgen.safety import _apply
from mirrorgen.solver import search_goal_configs
from mirrorgen.templates import Room, RoomError, build_room

CHECK_BOARDS = False  # tests: compare every fast board with a full parse
EARLY_MARGIN = 1  # near misses later pieces may add after the scramble
EARLY_MARGIN_GATES = 3  # a gate shuts routes off, which can turn more of them into near misses: a wider margin
SCRAMBLE_FLOOR = 12  # scramble at least this deep (pushes + turns) even when fewer are accepted: measured 2026-12-17, near misses halve below it
GOAL_NODES = 1_000_000  # rooms with fixed or pivot mirrors need up to ~10x the old 100k (measured 2026-12-17)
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
            if relaxed is not None and every and (i + 1) % every == 0:
                for why, _n in since.most_common():
                    looser = _loosen(config, why)
                    if looser is not None:
                        config, what = looser
                        relaxed.append(what)
                        break
                since.clear()
    detail = ", ".join(f"{why} ×{n}" for why, n in reasons.most_common())
    raise GenerationFailed(f"no puzzle after {attempts} attempts ({detail})", reasons)


def _loosen(config: GenConfig, why: str):
    """One optional element fewer (user, 2026-12-17: strip back optional elements, but never
    lower the difficulty asked for; after that, fail). Returns (new config, what changed), or
    None when nothing optional is left. Never touched: the level's settings (near misses, step by
    step, fewest mirrors), the encounter length, trap crystals, decoys, mirrors that turn.
    The reason picks what goes first; names match the web page's labels."""
    r, p, d = config.room, config.pieces, config.difficulty

    def walls():
        if r.interior_walls > 0:
            return replace(config, room=replace(r, interior_walls=r.interior_walls - 1)), f"Walls inside the room {r.interior_walls} → {r.interior_walls - 1}"

    def pillars():
        if p.pillars > 0:
            n = p.pillars // 2
            return replace(config, pieces=replace(p, pillars=n)), f"Stone pillars {p.pillars} → {n}"

    def tracks():
        if p.track_mirrors > 0:
            return (replace(config, pieces=replace(p, track_mirrors=p.track_mirrors - 1, movable_mirrors=p.movable_mirrors + 1)),
                    "one track mirror became a mirror pillar")

    def pits():
        if p.pits > 0:
            return replace(config, pieces=replace(p, pits=p.pits - 1)), f"Pits {p.pits} → {p.pits - 1}"

    def glass():
        if p.glass > 0:
            return replace(config, pieces=replace(p, glass=p.glass - 1)), f"Glass walls {p.glass} → {p.glass - 1}"

    def platforms():
        if p.platforms > 0:
            return replace(config, pieces=replace(p, platforms=p.platforms - 1)), f"Platforms {p.platforms} → {p.platforms - 1}"

    def spread():
        if d.min_spread > 0:
            v = round(max(0.0, d.min_spread - 0.1), 2)
            return replace(config, difficulty=replace(d, min_spread=v)), f"Beam spread {d.min_spread} → {v}"

    order = [walls, pillars, tracks, pits, glass, platforms]
    if "track mirror" in why:
        order = [tracks, pillars, walls, pits, glass, platforms]
    elif "spread" in why:
        order = [spread] + order
    elif any(k in why for k in ("planner", "not proven", "nowhere", "crowded")):
        order = [pillars, tracks, walls, pits, glass, platforms]
    for step in order:
        got = step()
        if got is not None:
            return got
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
        self.false_ends: list[Pos] = []  # walls where planted false routes send the beam (designed rooms)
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
        new.false_ends = list(self.false_ends)
        new.fixed_letters = copy.copy(self.fixed_letters)
        new.reserved = set(self.reserved)
        return new  # (the board cache isn't copied: it is rebuilt on first use)

    def char(self, p: Pos) -> str:
        return self.chars[p[1]][p[0]]

    def put(self, p: Pos, ch: str) -> None:
        self.chars[p[1]][p[0]] = ch

    def free_floor(self) -> list[Pos]:
        return [(x, y) for y in range(self.room.height) for x in range(self.room.width)
                if self.chars[y][x] == "." and (x, y) not in self.reserved]

    def board(self, mirrors: dict[str, tuple[Pos, Diag]] | None = None) -> Board:
        """The board with `mirrors` placed (ids left out are off the board). Parses the room once
        per change to the layout, then swaps mirrors in: parsing every layout took a third of
        the time (measured 2026-12-17)."""
        mirrors = mirrors or {}
        key = ("".join("".join(r) for r in self.chars), repr(self.pieces), repr(self.specs))
        cache = self.__dict__.setdefault("_boards", {})
        if cache.get("key") != key:
            cache.clear()
            cache["key"] = key
            cache["base"] = self._parse({})
            cache["kinds"] = {}
        kinds = cache["kinds"]
        spots = [p for p, _ in mirrors.values()]
        if any(self.char(p) not in ".+@" for p in spots) or len(set(spots)) < len(spots):
            return self._parse(mirrors)  # a mirror on a piece, or two on one square: as the parser makes it
        if any(mid not in kinds for mid in mirrors):
            # learn each mirror's kind, track and turning once (they don't depend on where it stands;
            # one on the entry square, which the map can't show, is learnt on a free square)
            free = iter(q for q in self.free_floor() if q not in spots)
            learn = {mid: (next(free) if self.char(p) == "@" else p, f) for mid, (p, f) in mirrors.items()}
            full = self._parse(learn)
            for mid in mirrors:
                m = full.mirrors[mid]
                kinds[mid] = (m.kind, m.track, m.turnable)
            if learn == mirrors:
                return full
        base = cache["base"]
        made = {}
        for mid, (p, f) in mirrors.items():
            kind, track, turnable = kinds[mid]
            made[mid] = Mirror(mid, p, f, kind, frozenset({p}) if kind == "pivot" else track, turnable)  # a pivot's track is its square
        board = replace(base, mirrors={**base.mirrors, **made})
        if CHECK_BOARDS and all(self.char(p) != "@" for p in spots):  # (the map can't show a mirror on the entry)
            assert board == self._parse(mirrors), f"fast board differs from a full parse: {mirrors}"
        return board

    def _parse(self, mirrors: dict[str, tuple[Pos, Diag]]) -> Board:
        chars = [row[:] for row in self.chars]
        pieces = dict(self.pieces)
        for mid, (p, facing) in sorted((mirrors or {}).items()):
            chars[p[1]][p[0]] = mid
            pieces[mid] = {"facing": facing.name, **self.specs.get(mid, {})}
        return parse_ascii("\n".join("".join(r) for r in chars), pieces)


def _held(board: Board) -> Board:
    """The board with every pressure plate stood on."""
    return board.apply_plates(frozenset(pl.id for pl in board.plates))


def _part_built(start: dict, solution: dict, *, ends: bool = True):
    """Layouts on the way from `start` to `solution`: some of the moved mirrors where the answer
    puts them, the rest where they start (every order of work). `ends`: include the start and
    the solution themselves."""
    moved = sorted(m for m in solution if start.get(m) != solution[m])
    sizes = range(len(moved) + 1) if ends else range(1, len(moved))
    for k in sizes:
        for subset in itertools.combinations(moved, k):
            yield {**start, **{m: solution[m] for m in subset}}


def _plan(board: Board, config: GenConfig, seed: int) -> Puzzle:
    """The planner with the generator's budgets (raises NotSolvable)."""
    return make_puzzle(board, config.rules, name=config.name, seed=seed, max_nodes=PLAN_NODES, goal_max_nodes=GOAL_NODES,
                       max_layouts=PLAN_LAYOUTS, max_unknown=PLAN_UNKNOWN)


def _build_order_safe(config: GenConfig) -> bool:
    """Easy: building the answer from the source in beam order must set off no trap."""
    return config.difficulty.step_by_step == "works"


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


def _open_faces(lay: _Layout, pos: Pos) -> str:
    """Every travel direction that reaches `pos` from a square a beam can cross (user, 2026-12-17:
    a target lights from any open side)."""
    room = lay.room

    def opens(q: Pos) -> bool:
        return 0 <= q[0] < room.width and 0 <= q[1] < room.height and lay.char(q) in OPEN_CHARS

    return "".join(d.name for d in DIRS if opens(_step(pos, d.reverse)))


def _target_spec(lay: _Layout, faces) -> dict:
    spec = {"role": "target", "faces": faces if isinstance(faces, str) else faces.name}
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
    e, target = board.emitters[0], targets[0]
    return _mirror_costs(_held(board), e.pos, e.dir, target)[1]


def _mirror_costs(board: Board, pos: Pos, d: Dir, target=None) -> tuple[dict, int | None]:
    """0-1 breadth-first search of a beam leaving `pos` travelling `d`: going straight is free,
    a mirror on free floor costs 1, fixed mirrors turn it for free. Returns the cost of every
    (square, travel direction) reached and, with a `target` crystal, the cost of lighting it
    (None if it can't be lit; the search stops there)."""
    fixed = {m.pos: m.facing for m in board.mirrors.values() if m.kind in ("static", "reflective_wall")}
    blocked = {Terrain.WALL, Terrain.PILLAR, Terrain.DOOR}
    raised = board.raised_platforms
    others = set(board.crystals_at) | set(board.emitter_at)
    dist = {(pos, d): 0}
    queue = deque([(0, pos, d)])
    while queue:
        cost, pos, d = queue.popleft()
        if dist.get((pos, d)) != cost:
            continue
        p = (pos[0] + d.dx, pos[1] + d.dy)
        if not board.in_bounds(p):
            continue
        if target is not None and p == target.pos:
            if d in target.faces:
                return dist, cost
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
    return dist, None


IDLE_KINDS = (Terrain.PIT, Terrain.GLASS, Terrain.PILLAR)


def _in_a_wall(board: Board, pos: Pos) -> bool:
    """Glass with wall or glass on both sides along one axis: part of a wall, not a lone square."""
    def solid(q: Pos) -> bool:
        return not board.in_bounds(q) or board.terrain_at(q) in (Terrain.WALL, Terrain.GLASS) or q in board.crystals_at

    return any(solid(_step(pos, d)) and solid(_step(pos, d.reverse)) for d in (Dir.E, Dir.S))


def idle_cells(board: Board, plan, kinds=None) -> list[Pos]:
    """Pits, glass walls and pillars that play no part: not on or next to any beam the party
    sees (at the start, after each move of `plan`), not next to a square a mirror stands on along
    the way, and (pillars) not blocking a shortcut, so that removing them would let fewer mirrors
    light the target."""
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
            if board.terrain[y][x] is Terrain.GLASS and _in_a_wall(board, (x, y)):
                continue  # a window in a wall (user, 2026-12-17: it needn't be used, like a decoy)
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
    rows = [list(r) for r in board.terrain]
    rows[cell[1]][cell[0]] = Terrain.FLOOR
    return len(real_routes(replace(board, terrain=tuple(tuple(r) for r in rows)))) > len(real_routes(board))


def idle_terrain(p: Puzzle) -> list[Pos]:
    """idle_cells for a puzzle, with the plates its solution holds down."""
    return idle_cells(p.board.apply_plates(p.plates_held), p.plan)


BEAM_PASSES = set(".@_=+")  # floor, entry, pit, glass, plate
OPEN_CHARS = set(".@_=+$&o")  # what a target can face: those, stained glass, platforms, pillars
FREE_TARGET_SHARE = 0.3  # how often a route's target stands free mid-room (user, 2026-12-17)
ROUTE_TRIES = 300


def _diag(into: Dir, out: Dir) -> Diag:
    """The mirror facing that turns a beam travelling `into` so it leaves travelling `out`."""
    return next(f for f in Diag if f.components == frozenset({into.reverse, out}))


def _walk(lay: _Layout, rng: random.Random, pos: Pos, d: Dir, bends: int, reach: dict | None = None, need: int = 0,
          most: int | None = None):
    """A beam route from `pos` travelling `d`, with a mirror at each of `bends` turns. Returns
    (turns, end cell, last direction, cells crossed) or None. Turn cells are free floor, and the
    route never crosses a turn cell or puts a turn on a cell it has already crossed.
    `reach` (from _mirror_costs): the last turn only goes where the route ends on a wall that
    no beam reaches with fewer than `need` mirrors, so the target there has no shortcut (most
    random routes had one: measured 2026-12-17). If no turn leads to such a wall, the route
    turns again, up to `most` turns."""
    room = lay.room
    most = bends if most is None else most

    def inside(p: Pos) -> bool:
        return 0 <= p[0] < room.width and 0 <= p[1] < room.height

    def deep_end(q: Pos, nd: Dir) -> bool:
        p = _step(q, nd)
        while inside(p) and lay.char(p) in BEAM_PASSES:
            p = _step(p, nd)
        if not inside(p) or lay.char(p) != "#":
            return False
        return min((reach.get((_step(p, f.reverse), f), 99) for f in DIRS), default=99) >= need

    turns: list[tuple[Pos, Dir, Dir]] = []
    path: list[Pos] = []
    last = False
    while True:
        run: list[Pos] = []
        p = pos
        while True:
            p = _step(p, d)
            if not inside(p):
                return None
            if any(p == q for q, _, _ in turns):
                return None
            if lay.char(p) in BEAM_PASSES:
                run.append(p)
                continue
            break
        if last or (reach is None and len(turns) == bends):
            return turns, p, d, path + run
        crossed = set(path)
        spots = [q for q in run if lay.char(q) == "." and q not in lay.reserved and q not in crossed]
        options = [(q, nd) for q in spots for nd in (d.cw, d.ccw)]
        if not options:
            return None
        if reach is not None and len(turns) >= bends - 1:
            deep = [(q, nd) for q, nd in options if deep_end(q, nd)]
            if deep:
                options, last = deep, True
            elif len(turns) + 1 >= most:
                return None
        if not last:  # look one run ahead: a turn into a wall leaves nowhere for the next mirror
            ahead = [(q, nd) for q, nd in options if _free_ahead(lay, q, nd, crossed | {q})]
            options = ahead or options
        # favour long runs, so the beam reaches across the room
        q, nd = rng.choices(options, weights=[run.index(q) + 1 for q, _ in options])[0]
        path += run[: run.index(q) + 1]
        turns.append((q, d, nd))
        pos, d = q, nd


def _free_ahead(lay: _Layout, q: Pos, d: Dir, crossed: set) -> bool:
    """Whether a beam leaving `q` travelling `d` passes a free floor square a mirror could take."""
    room = lay.room
    p = _step(q, d)
    while 0 <= p[0] < room.width and 0 <= p[1] < room.height and lay.char(p) in BEAM_PASSES:
        if lay.char(p) == "." and p not in lay.reserved and p not in crossed:
            return True
        p = _step(p, d)
    return False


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
    reaches: dict = {}  # per beam source: what it reaches with how many mirrors
    for _ in range(ROUTE_TRIES):
        trial = copy.deepcopy(lay)
        if room.statue is not None:
            start, d = room.statue, room.statue_face.reverse  # walk back from the statue
        else:
            start, d = rng.choice(border)
        k = rng.randint(low, n_pick)
        # (a beam's path reverses, so from a statue this is what reaches the statue, and how cheaply)
        if (start, d) not in reaches:
            reaches[(start, d)] = _mirror_costs(_held(lay.board()), start, d)[0]
        reach = reaches[(start, d)]
        got = _walk(trial, rng, start, d, k, reach, diff.min_bends, most=n_pick)
        if got is None:
            continue
        turns, end, last, _ = got
        k = len(turns)  # the walk may have turned more than asked, to end on a wall with no shortcut
        if trial.char(end) != "#" or end in trial.reserved:
            continue
        if room.statue is None and rng.random() < FREE_TARGET_SHARE:
            # stop the last leg mid-room: the target stands free there, like a pillar
            back = turns[-1][0] if turns else start
            leg = []
            q = _step(back, last)
            while q != end:
                leg.append(q)
                q = _step(q, last)
            spots = [c for c in leg[2:-2] if trial.char(c) == "." and c not in trial.reserved
                     and all(trial.char(_step(c, d)) in OPEN_CHARS for d in DIRS)]
            if spots:  # keep it only if it gives no shortcut; else the wall target stays
                c = rng.choice(spots)
                t2 = copy.deepcopy(trial)
                t2.put(c, "*")
                t2.pieces[pos_to_label(c)] = {"crystals": [{"role": "target", "faces": _open_faces(t2, c)}]}
                if (fewest_mirrors(t2.board()) or 0) >= diff.min_bends:
                    end = c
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
            trial.pieces[pos_to_label(end)] = {"crystals": [_target_spec(trial, _open_faces(trial, end))]}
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


def _place_windows(lay: _Layout, rng: random.Random, count: int) -> None:
    """`count` glass windows (user, 2026-12-17: glass is part of a wall): runs of 2–4 squares of a
    one-square-thick wall with floor on both sides and wall at both ends. The beam passes through
    them; people and mirrors don't."""
    if not count:
        return
    room = lay.room

    def open_floor(q: Pos) -> bool:
        return 0 <= q[0] < room.width and 0 <= q[1] < room.height and lay.char(q) == "." and q not in lay.reserved

    options = []
    for along, across in ((Dir.E, Dir.S), (Dir.S, Dir.E)):
        for y in range(room.height):
            for x in range(room.width):
                for n in (2, 3, 4):
                    run = [_step((x, y), along, i) for i in range(n)]
                    ends = [_step((x, y), along.reverse), _step((x, y), along, n)]
                    if all(0 <= q[0] < room.width and 0 <= q[1] < room.height for q in run + ends) \
                            and all(lay.char(q) == "#" for q in run + ends) \
                            and all(open_floor(_step(q, across)) and open_floor(_step(q, across.reverse)) for q in run):
                        options.append(run)
    rng.shuffle(options)
    used: set[Pos] = set()
    placed = 0
    for run in options:
        if placed == count:
            break
        if any(q in used or _step(q, d) in used for q in run for d in DIRS):
            continue  # windows apart
        for q in run:
            lay.put(q, "=")
        used |= set(run)
        placed += 1
    if placed < count:
        raise _Reject("no wall for a glass window")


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


def _plant_lures(lay: _Layout, solution: dict, taken: set[Pos], want: int, rng: random.Random, most: int = 6,
                 backward: bool = False, min_depth: int = 1) -> None:
    """Pits on the last turn of other routes that would work, so they look right until the
    last mirror has nowhere to stand (near_miss.plant_lures). With `backward`, also for a party
    working back from the target: false routes planted in the room run backwards."""
    openings = {c for o in _gaps(lay, widest=8) for c in o}
    keep = taken | openings | lay.reserved | {lay.room.entry}
    keep |= {c for c in _beside({lay.room.entry})}
    board = lay.board(solution)
    routes: list = []
    planted = [c for c in plant_lures(board, keep, want, rng, most, min_depth, routes_out=routes) if lay.char(c) == "."]
    for c in planted:
        lay.put(c, "_")
    if backward:  # designed rooms: a party testing a false route gets zapped (see _tempting_walls)
        lay.false_ends += [e for e in (_false_route_end(lay, t) for t in routes) if e is not None]
    if backward:
        for rev in reversed_boards(lay.board(solution)):
            for c in plant_lures(rev, keep, want, rng, max(0, most - len(planted)), min_depth):
                if lay.char(c) == ".":
                    lay.put(c, "_")
                    planted.append(c)


def _false_route_end(lay, turns: list[Pos]) -> Pos | None:
    """The wall a false route's beam runs into when its last mirror is missing: from the last turn
    on, the way the beam came in. None if the route has one turn, or the beam stops on no wall."""
    if len(turns) < 2:
        return None
    (ax, ay), (bx, by) = turns[-2], turns[-1]
    d = next((d for d in DIRS if (d.dx, d.dy) == ((bx > ax) - (bx < ax), (by > ay) - (by < ay))), None)
    if d is None:
        return None
    q = turns[-1]
    for _ in range(200):
        q = _step(q, d)
        ch = lay.char(q)
        if ch == "#":
            return q
        if ch not in ".@_=+$":
            return None
    return None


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
    least = config.difficulty.min_actions
    want = max(least, SCRAMBLE_FLOOR)  # a deeper scramble leaves more convincing wrong routes
    above, above_est = None, None  # closest above `want`
    fallback, fallback_est = None, None  # deepest between `least` and `want`
    for _ in range(SCRAMBLE_TRIES):
        start = _scramble(lay, solution, used, tracks, config, rng, turnable, pivots)
        est = push_estimate(lay.board(start), solution)
        if est is None or est < least:
            continue
        if est < want:
            if fallback_est is None or est > fallback_est:
                fallback, fallback_est = start, est
            continue
        if est <= want + SCRAMBLE_SLACK:
            return start
        if above_est is None or est < above_est:
            above, above_est = start, est
    if above is None and fallback is None:
        raise _Reject("too easy")
    return above if above is not None else fallback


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
    # spares: mirrors off the solved beam, which the answer leaves where (and as) they start
    unused = sorted(set(placements) - set(used))
    if len(unused) < p.spare_track_mirrors + p.spare_pivot_mirrors:
        return None
    spare_tracks = rng.sample(unused, p.spare_track_mirrors)
    spare_pivots = rng.sample([m for m in unused if m not in spare_tracks], p.spare_pivot_mirrors)
    return walls, statics, tracks + spare_tracks, pivots + spare_pivots, set(spare_tracks + spare_pivots)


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
    beam = trace(_held(board))
    wanted = {c.id for c in board.crystals if c.role == "target"}
    return set(beam.lit) == wanted and not beam.triggered


def _place_filters(lay: _Layout, solution, count: int, beam_cells, rng: random.Random, avoid: set = frozenset(),
                   split_from: dict | None = None) -> None:
    """One filter on the solved beam, with the first target taking its colour; the rest are decoys.
    `avoid`: squares to keep clear (the starting beam, and where mirrors start: a filter under a
    mirror would be lost)."""
    if not count:
        return
    colours = rng.sample(FILTER_COLOURS, count)
    mirror_cells = {p for p, _ in solution.values()}
    candidates = sorted(c for c in beam_cells if lay.char(c) == "." and c not in mirror_cells and c not in lay.reserved and c not in avoid)
    rng.shuffle(candidates)
    if split_from is not None:
        # review 2026-12-17: glass the beam has to pass anyway decides nothing. Put it where wrong
        # routes leave the answer's beam: they follow it part way, miss the glass, and arrive the
        # wrong colour. Best first: the square the most such routes split before.
        order = list(trace(lay.board(solution)).cells)
        tried = [set(trace(lay.board(t)).cells) for t in _tempting_layouts(lay, split_from, solution)]
        at = {c: i for i, c in enumerate(order)}

        def splits(c):
            return sum(1 for b in tried if c not in b and any(at.get(q, len(order)) < at[c] for q in b))
        candidates.sort(key=lambda c: -splits(c) if c in at else 0)
        # review 2026-12-17 (room 50240): glass beside the target points straight at the answer
        tpos = next((c.pos for c in lay.board(solution).crystals if c.role == "target"), None)
        if tpos is not None:
            candidates = [c for c in candidates if max(abs(c[0] - tpos[0]), abs(c[1] - tpos[1])) > 3]
    target = lay.targets[0]
    best = None  # designed rooms: (wrong-colour near misses, cell), the most first
    for cell in candidates[:12 if split_from is not None else 30]:
        lay.put(cell, "$")
        lay.pieces[pos_to_label(cell)] = {"filter": colours[0]}
        target["colour"] = colours[0]
        if _targets_lit(lay.board(solution)):
            if split_from is None:
                lay.reserved |= {cell}
                break
            # review 2026-12-17 (room 50344): glass on the last straight into the target decides
            # nothing. Keep the square where the most tempting routes reach the target the wrong colour.
            wrong = sum(1 for m in near_misses(lay.board(split_from)) if m.kind == "wrong colour")
            if wrong and (best is None or wrong > best[0]):
                best = (wrong, cell)
        lay.put(cell, ".")
        del lay.pieces[pos_to_label(cell)]
        del target["colour"]
    else:
        if best is None:
            raise _Reject("no place for the colour filter" if split_from is None else "the stained glass decides nothing")
        cell = best[1]
        lay.put(cell, "$")
        lay.pieces[pos_to_label(cell)] = {"filter": colours[0]}
        target["colour"] = colours[0]
        lay.reserved |= {cell}
    for colour in colours[1:]:
        cells = [c for c in lay.free_floor() if c not in beam_cells and c not in avoid]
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
    if d.min_near_misses or d.max_near_misses < 99:
        score = deception_score(board, min_depth=d.near_miss_depth)
        if score is not None and score < d.min_near_misses:
            raise _Reject("too few near misses")
        if score is not None and score > d.max_near_misses:
            raise _Reject("too many near misses")
    if d.design and d.step_by_step == "fails" and backward_idea(board, d.near_miss_depth) == "real":
        # review 2026-12-17: the party solved it from the target; the first square back must mislead too
        raise _Reject("working back from the target is the answer")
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
    order = list(trace(lay.board(solution)).cells)
    for _ in range(count):
        candidates = sorted(c for c in beam_cells if lay.char(c) == "." and c not in mirror_cells and c not in lay.reserved)
        rng.shuffle(candidates)
        for cell in candidates[:30]:
            plates = _risky_plates(lay, solution, order, cell, beam_cells)
            if not plates:
                continue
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


def _move_plates_into_risk(lay: _Layout, start: dict, solution: dict, rng: random.Random) -> None:
    """Move each safe platform plate to a square the beam crosses, while it is held, in some order
    of work but not at the end (review 2026-12-17: stand on it too soon and get hit)."""
    taken = {q for q, _ in start.values()} | {q for q, _ in solution.values()}
    for label, spec in sorted(lay.pieces.items()):
        if not (isinstance(spec, dict) and "plate" in spec and any("lower_platform" in e for e in spec["plate"])):
            continue
        old = label_to_pos(label)

        def crossed(layout):
            b = lay.board(layout)
            return set(trace(_held(b)).cells)

        seen = set()
        for layout in _part_built(start, solution):
            if layout != solution:
                seen |= crossed(layout)
        if old in seen:
            continue
        safe_end = crossed(solution)
        cells = sorted(q for q in seen - safe_end if lay.char(q) == "." and q not in taken and q not in lay.reserved)
        rng.shuffle(cells)
        for q in cells[:10]:
            lay.put(old, "."); del lay.pieces[label]
            lay.put(q, "+"); lay.pieces[pos_to_label(q)] = spec
            if _targets_lit(lay.board(solution)) and q not in crossed(solution) and not trace(lay.board(start)).triggered:
                lay.reserved = (lay.reserved - {old}) | {q}
                break
            lay.put(q, "."); del lay.pieces[pos_to_label(q)]
            lay.put(old, "+"); lay.pieces[label] = spec
        else:
            raise _Reject("the platform plate is safe in every order of work")


def _plates_risky(lay: _Layout, start: dict, solution: dict) -> bool:
    """Whether every platform plate is in the beam, while held, in some order of work (review
    2026-12-17: step on the plate too soon and get hit). Checked on the finished room."""
    plates = [pos for label, spec in lay.pieces.items() if isinstance(spec, dict) and "plate" in spec
              and any("lower_platform" in e for e in spec["plate"]) for pos in [label_to_pos(label)]]
    seen = set()
    for layout in _part_built(start, solution):
        seen |= set(trace(_held(lay.board(layout))).cells)
    return all(q in seen for q in plates)


def _risky_plates(lay: _Layout, solution, order: list[Pos], cell: Pos, beam_cells) -> list[Pos]:
    """Squares for a platform's plate that the beam crosses once the platform is down if the next
    mirror after it isn't in place yet (review 2026-12-17: step on the plate too soon and get
    hit), and that the solved beam leaves alone (the PC on it is safe at the end)."""
    if cell not in order:
        return []
    after = order[order.index(cell) + 1:]
    nxt = next((m for q in after for m, (p, _f) in solution.items() if p == q), None)
    if nxt is None:
        return []
    partial = {m: v for m, v in solution.items() if m != nxt}
    seen = list(trace(lay.board(partial)).cells)
    if cell not in seen:
        return []
    beyond = seen[seen.index(cell) + 1:]
    return [q for q in beyond if q not in beam_cells and lay.char(q) == "." and q not in lay.reserved]


def _decoy_spots(lay: _Layout, start: dict, solution: dict, level, rng: random.Random):
    """Fixed mirrors the answer doesn't use (review 2026-12-17: one fixed mirror gives itself away).
    Each sits where a tempting layout sends the beam (else anywhere it looks usable), turned to send
    it on across the room, off the starting and solved beams, without giving the target a shortcut
    and without spoiling the near misses the level asks for."""
    min_bends = level.min_bends
    off = set(trace(lay.board(start)).cells) | set(trace(lay.board(solution)).cells) | {p for p, _ in solution.values()} | {p for p, _ in start.values()}
    seen: dict[Pos, Dir] = {}
    for layout in _tempting_layouts(lay, start, solution):
        beam = trace(lay.board(layout))
        cells = list(beam.cells)
        for a, b in zip(cells, cells[1:]):
            d = next((d for d in DIRS if _step(a, d) == b), None)
            if d is not None and b not in off and lay.char(b) == "." and b not in lay.reserved:
                seen.setdefault(b, d)
    spots = sorted(seen.items())
    rng.shuffle(spots)

    def open_run(q: Pos, d: Dir) -> bool:
        return all(lay.char(_step(q, d, i)) == "." for i in (1, 2, 3))

    # then anywhere a mirror would look usable: 3+ open squares on both of its sides
    extra = [(q, d) for q in lay.free_floor() if q not in off and q not in seen for d in DIRS
             if open_run(q, d.reverse) and (open_run(q, d.cw) or open_run(q, d.ccw))]
    rng.shuffle(extra)
    if level.design:
        extra = []  # review 2026-12-17: a decoy where no wrong route goes fools nobody
    spots = (spots + extra)[:40]  # each try checks shortcuts and near misses: keep it bounded
    fewest_before = fewest_mirrors(lay.board(start)) or 99

    def put(q: Pos, facing: Diag) -> str:
        letter = next(lay.fixed_letters)
        lay.put(q, letter)
        lay.pieces[letter] = {"facing": facing.name, "kind": "static"}
        return letter

    def take(q: Pos, letter: str) -> None:
        lay.put(q, ".")
        del lay.pieces[letter]
        lay.fixed_letters = iter([letter, *lay.fixed_letters])

    # score every usable spot, then offer the most convincing first: the one that the most wrong
    # routes lean on (review 2026-12-17: a decoy should look necessary)
    scored = []
    for q, d in spots:
        for facing in rng.sample(list(Diag), 4):
            out = reflect(facing, d)
            if out is None or lay.char(_step(q, out)) != ".":
                continue
            letter = put(q, facing)
            board = lay.board(start)
            # it must not be usable: a free bend that lets fewer mirrors light the target makes a cheaper answer
            good = not trace(board).lit and _targets_lit(lay.board(solution)) and (fewest_mirrors(board) or 99) >= max(min_bends, fewest_before)
            score = (deception_score(board, min_depth=level.near_miss_depth) or 0) if good else -1
            take(q, letter)
            if good and level.design:
                # review 2026-12-17 (room 50344): a decoy that sends the beam straight into a wall
                # beside it fools nobody. It must send it on a long open run (5+ squares).
                run, r = 0, _step(q, out)
                while lay.char(r) in ".@_=+$" and run < 30:
                    run, r = run + 1, _step(r, out)
                good = run >= 5
                score = score + run // 4 if good else -1
            if good and score >= level.min_near_misses:
                scored.append((-score, len(scored), q, facing))
                break
    for _, _, q, facing in sorted(scored):
        letter = put(q, facing)
        keep = yield q  # the caller keeps it (True) or not
        if keep:
            lay.reserved |= {q}
            return
        take(q, letter)


def _add_decoy_mirrors(lay: _Layout, start: dict, solution: dict, count: int, config: GenConfig, puzzle: Puzzle, seed: int, rng: random.Random) -> Puzzle:
    """Add `count` decoy fixed mirrors to a room that is otherwise accepted. A spot is kept only if
    the planner still finds the same cheapest answer: a decoy the party could use to save moves
    would not be a decoy. Tries up to 5 spots per mirror."""
    for _ in range(count):
        spots = _decoy_spots(lay, start, solution, config.difficulty, rng)
        tries, answer, found = 0, None, None
        try:
            q = next(spots)
            while tries < 5:
                tries += 1
                # the decoy changes where wrong ideas send the beam: place the traps again for it
                old_traps = _cells_of(lay, "!")
                for c in old_traps:
                    lay.put(c, "#")
                try:
                    _place_traps(lay, start, solution, len(old_traps), rng, avoid_build_order=_build_order_safe(config))
                    ok = True
                except _Reject:
                    ok = False
                board = lay.board(start)
                ok = ok and not trace(board).triggered
                if ok:
                    try:
                        found = _plan(board, config, seed)
                        ok = found.proven_cheapest and found.cost == puzzle.cost
                    except NotSolvable:
                        ok = False
                if ok:
                    answer = found
                    spots.send(True)
                    break
                for c in _cells_of(lay, "!"):
                    lay.put(c, "#")
                for c in old_traps:
                    lay.put(c, "!")
                q = spots.send(False)
        except StopIteration:
            pass
        if answer is None:
            raise _Reject("no place for a decoy fixed mirror")
        puzzle = replace(answer, party_size=puzzle.party_size, speed=puzzle.speed)
    return puzzle


def _order_traps(puzzle: Puzzle) -> int:
    """How many part-built answers (some of the answer's moved mirrors in place, the rest where
    they start) set off a trap, with plates stood on or not."""
    start, final = puzzle.board, puzzle.final_board()
    n = 0
    for mirrors in _part_built(start.mirrors, final.mirrors, ends=False):
        b = replace(start, mirrors=mirrors)
        n += bool(trace(b).triggered or trace(_held(b)).triggered)
    return n


def _fit_traps_to_answer(lay: _Layout, start: dict, config: GenConfig, puzzle: Puzzle, seed: int, rng: random.Random) -> Puzzle:
    """The planner's cheapest answer can differ from the route the room was built around. Traps
    belong where wrong ideas about the real answer send the beam: place them again for it, and
    check the answer is unchanged (a trap can block a beam)."""
    answer = {mid: (m.pos, m.facing) for mid, m in puzzle.final_board().mirrors.items() if mid in start}
    old = _cells_of(lay, "!")
    if set(old) <= set(_tempting_walls(lay, start, answer)):
        return puzzle
    for c in old:
        lay.put(c, "#")
    _place_traps(lay, start, answer, len(old), rng, avoid_build_order=_build_order_safe(config))
    board = lay.board(start)
    if trace(board).triggered:
        raise _Reject("the start sets off a trap")
    try:
        found = _plan(board, config, seed)
    except NotSolvable:
        raise _Reject("the planner found no plan") from None
    if not found.proven_cheapest or found.cost != puzzle.cost:
        raise _Reject("the traps changed the answer")
    return found


def _tempting_layouts(lay: _Layout, start: dict, solution: dict):
    """Layouts a party passes through or tries: any of the moved mirrors where the answer puts
    them and the rest where they start (every order of work), and from each of those one push or
    turn of one mirror (a wrong move part way through)."""
    for here in _part_built(start, solution):
        yield here
        taken = {p for p, _ in here.values()}
        for mid in sorted(here):
            p, facing = here[mid]
            spec = lay.specs.get(mid, {})
            if spec.get("kind") == "pivot" or spec.get("turnable"):
                yield {**here, mid: (p, facing.cw)}
                yield {**here, mid: (p, facing.ccw)}
            if spec.get("kind") != "pivot":
                track = spec.get("track")
                for d in DIRS:
                    q = _step(p, d)
                    if lay.char(q) == "." and q not in taken and (track is None or pos_to_label(q) in track):
                        yield {**here, mid: (q, facing)}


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


def _place_gates(lay: _Layout, start: dict, solution: dict, count: int, rng: random.Random, risky: bool = False) -> None:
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
        if risky:
            # review 2026-12-17: a plate by the door decides nothing. Put it where some order of
            # work, or a wrong move, sends the beam: whoever holds the gate open has to watch it.
            tempting = {c for t in _tempting_layouts(lay, start, solution) for c in trace(lay.board(t)).cells}
            plates = [c for c in plates if c in tempting]
            if not plates:
                raise _Reject("no risky place for the gate's plate")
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


def _tempting_walls(lay: _Layout, start: dict, solution: dict) -> Counter:
    """Walls the beam ends on in tempting layouts, with plates stood on or not: how often."""
    hits = Counter()
    moved = {m for m in solution if start.get(m) != solution[m]}
    for layout in _tempting_layouts(lay, start, solution):
        # part-built answers weigh most: the right mirrors in a wrong order (Brutal's order_traps)
        weight = 3 if all(layout[m] in (start[m], solution[m]) for m in moved) and \
            all(layout[m] == start[m] for m in layout if m not in moved) else 1
        b = lay.board(layout)
        for board in (b, _held(b)) if b.plates else (b,):
            for (end, why) in trace(board).ends:
                if why == "wall":
                    hits[end] += weight
    for end in lay.false_ends:  # where a planted false route's beam goes when the party tests it
        hits[end] += 2
    return hits


def _cells_of(lay: _Layout, char: str) -> list[Pos]:
    return [(x, y) for y, row in enumerate(lay.chars) for x, c in enumerate(row) if c == char]


def _place_traps(lay: _Layout, start: dict, solution: dict, count: int, rng: random.Random, avoid_build_order: bool = False) -> None:
    """Trap crystals only where a tempting layout ends the beam (review 2026-12-17: no traps in
    corners nobody aims at): some of the answer's mirrors in place and the rest at their start
    (any order of work), or one push or turn from the start or the answer. Most hit first.
    `avoid_build_order` (Easy): building the route from the source in beam order stays safe."""
    if not count:
        return
    start_beam = trace(lay.board(start))
    final_beam = trace(lay.board(solution))
    banned = {p for p, _ in start_beam.ends} | {p for p, _ in final_beam.ends}
    if avoid_build_order:
        order = list(final_beam.cells)
        on_route = sorted((m for m in solution if solution[m][0] in order), key=lambda m: order.index(solution[m][0]))
        layout = dict(start)
        for mid in on_route:
            layout[mid] = solution[mid]
            banned |= {p for p, _ in trace(lay.board(layout)).ends}
    hits = _tempting_walls(lay, start, solution)
    room = lay.room

    def ok(p: Pos) -> bool:
        return lay.char(p) == "#" and p not in banned and any(room.is_floor(_step(p, d)) for d in DIRS)

    ranked = sorted((p for p in hits if ok(p)), key=lambda p: (-hits[p], p[1], p[0]))
    chosen = ranked[:count]
    if len(chosen) < count:
        raise _Reject("no tempting place for the trap crystals")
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
    _place_windows(lay, rng, p.glass)  # before the route, which may or may not look through them
    # pits come later, near the solved beam, where they get in the way

    n_fixed = p.static_mirrors + p.reflective_walls
    n_spare = p.spare_track_mirrors + p.spare_pivot_mirrors
    n_pick = p.movable_mirrors + p.track_mirrors + p.pivot_mirrors + n_fixed + n_spare
    need = max(config.difficulty.min_mirrors_in_solution + n_fixed, n_fixed + p.track_mirrors)
    if route:
        lay, built = _route_solution(lay, rng, n_pick - n_spare, need, config.difficulty, n_fixed)
        beam = trace(lay.board(built))
        if n_spare:
            # spares stand near the solved beam (looking useful), never on it
            taken = {q for q, _ in built.values()}
            near = sorted(c for c in lay.free_floor() if c not in beam.cells and c not in taken and _around(c) & set(beam.cells))
            if len(near) < n_spare:
                raise _Reject("room too crowded")
            for mid, cell in zip(MIRROR_LETTERS[len(built):], rng.sample(near, n_spare)):
                built[mid] = (cell, rng.choice(list(Diag)))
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
    walls, statics, tracks, pivots, spares = roles
    solved_cells = set(trace(lay.board(placements)).cells)
    _freeze(lay, placements, walls, statics, p.plates, solved_cells, rng)
    # the remaining mirrors, relabelled A, B, C...
    rename = dict(zip(sorted(m for m in placements if m not in walls and m not in statics), MIRROR_LETTERS))
    solution = {rename[m]: v for m, v in placements.items() if m in rename}
    used = {rename[m] for m in used if m in rename}
    tracks = {rename[m] for m in tracks}
    pivots = {rename[m] for m in pivots}
    spares = {rename[m] for m in spares}
    # which pushed mirrors can also turn (PLAN section 2: by default they can't)
    turnable = set(rng.sample(sorted(set(solution) - pivots), p.turnable_mirrors))
    for mid in solution:
        lay.specs[mid] = {"kind": "pivot"} if mid in pivots else {"turnable": mid in turnable}
    _place_platforms(lay, solution, p.platforms, solved_cells, rng)
    taken = {q for q, _ in solution.values()}
    _scatter_near(lay, rng, "_", p.pits, solved_cells, taken)
    if route and config.difficulty.min_near_misses:
        _plant_lures(lay, solution, taken, config.difficulty.min_near_misses, rng, most=2 if p.gates else 6,
                     backward=config.difficulty.design,
                     min_depth=config.difficulty.near_miss_depth if config.difficulty.design else 1)
        d = config.difficulty
        margin = EARLY_MARGIN_GATES if p.gates else EARLY_MARGIN
        if d.design and d.min_near_misses > margin:
            # before the scramble (2026-12-18): the count with the answer built and mirrors free to
            # stand anywhere matched the count after the scramble in nearly every traced room
            planted = deception_score(lay.board(solution), pushing=False, min_depth=d.near_miss_depth)
            if planted is not None and planted + margin < d.min_near_misses:
                raise _Reject("too few near misses")

    start = _scramble_enough(lay, solution, used, tracks, config, rng, turnable, pivots)
    for mid in sorted(tracks):
        lay.specs[mid] = {**lay.specs[mid], "kind": "track", "track": [pos_to_label(c) for c in _track(lay, start[mid][0], solution[mid][0], rng)]}
    for mid in spares:  # the answer leaves a spare as it starts (its track runs to where it was placed)
        solution[mid] = start[mid]
    _move_idle_pillars(lay, start, solution, rng)
    margin = EARLY_MARGIN_GATES if p.gates else EARLY_MARGIN
    if config.difficulty.min_near_misses > margin:
        # fail fast: most rooms are rejected for too few near misses, after traps, glass and the
        # rest are placed. Later pieces raised the count by at most EARLY_MARGIN without gates
        # (measured 2026-12-17), so a room this far short can't pass.
        early = deception_score(lay.board(start), min_depth=config.difficulty.near_miss_depth)
        if early is not None and early + margin < config.difficulty.min_near_misses:
            raise _Reject("too few near misses")
    if config.difficulty.design and not p.gates and not p.filters and config.difficulty.step_by_step == "fails":
        # nothing placed later (traps sit in walls) changes where routes go without gates or glass
        if backward_idea(lay.board(start), config.difficulty.near_miss_depth) == "real":
            raise _Reject("working back from the target is the answer")

    beam = trace(lay.board(start))
    if beam.lit:
        raise _Reject("the start already lights the target")
    if room.entry in beam.cells:
        raise _Reject("the start beam crosses the entry")
    # after the scramble: on the solved beam but not the starting one (review 2026-12-17: it must take effort)
    _place_filters(lay, solution, p.filters, solved_cells, rng, avoid=set(beam.cells) | {q for q, _ in start.values()},
                   split_from=start if config.difficulty.design else None)
    _place_decoys(lay, start, solution, p.decoys, rng)
    _place_traps(lay, start, solution, p.trap_crystals, rng, avoid_build_order=_build_order_safe(config))
    _place_gates(lay, start, solution, p.gates, rng, risky=config.difficulty.design)
    board = lay.board(start)
    beam = trace(board)
    if beam.triggered or beam.lit:
        raise _Reject("the start sets off a trap")
    if p.platforms and not _plates_risky(lay, start, solution):
        _move_plates_into_risk(lay, start, solution, rng)

    _check_reasoning(lay, board, start, solution, config.difficulty)  # cheap: before the planner runs
    try:
        puzzle = _plan(board, config, seed)
    except NotSolvable:
        raise _Reject("the planner found no plan") from None
    if not puzzle.proven_cheapest:
        raise _Reject("cheapest plan not proven")
    d = config.difficulty
    if puzzle.cost < d.min_actions:
        raise _Reject("too easy")
    if puzzle.cost > d.max_actions:
        raise _Reject("too hard")
    if p.decoy_mirrors:  # last: each spot is checked with the planner, so only for rooms that pass so far
        puzzle = _add_decoy_mirrors(lay, start, solution, p.decoy_mirrors, config, puzzle, seed, rng)
    if p.trap_crystals:
        puzzle = _fit_traps_to_answer(lay, start, config, puzzle, seed, rng)
    if d.order_traps and _order_traps(puzzle) < d.order_traps:
        raise _Reject("the right mirrors are safe in any order")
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
    if any((final.mirrors[m].pos, final.mirrors[m].facing) != (board.mirrors[m].pos, board.mirrors[m].facing) for m in spares):
        raise _Reject("the cheapest solution uses a spare mirror")
    if any(final.mirrors[m].pos == board.mirrors[m].pos for m in tracks - spares):
        raise _Reject("the cheapest solution leaves a track mirror where it is")
    if any(pl.pos in end.cells for pl in board.plates if any(e.kind == "rotate_mirror" for e in pl.effects)):
        raise _Reject("the solved beam crosses a pressure plate")
    if {pl.id for pl in board.plates} - (puzzle.plates_held | final.pressed_plates):
        raise _Reject("the cheapest solution does not need the pressure plate")
    if any(sp.pos not in end.cells for sp in board.splitters[:1]):
        raise _Reject("the cheapest solution skips the splitter")
    return _place_enemies(puzzle, p.enemies, rng)
