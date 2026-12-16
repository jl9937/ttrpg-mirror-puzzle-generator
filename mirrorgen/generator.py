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

import random
from collections import Counter

from dataclasses import replace

from mirrorgen.beam import trace
from mirrorgen.board import Board, Enemy, parse_ascii
from mirrorgen.config import FILTER_COLOURS, GenConfig
from mirrorgen.geometry import Diag, Dir, Pos, pos_to_label
from mirrorgen.puzzle import NotSolvable, Puzzle, make_puzzle
from mirrorgen.solver import search_goal_configs
from mirrorgen.templates import Room, RoomError, build_room

GOAL_NODES = 100_000
PICK_NODES = 20_000  # picking a solution only needs some good layouts, not all of them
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
        if len(used) >= need:
            good.append((placements, used))
    if not good:
        raise _Reject("no solution steers the beam with enough mirrors")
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
             rng: random.Random) -> dict[str, tuple[Pos, Diag]]:
    start = dict(solution)
    keepable = sorted(used - tracks)
    keep = set(rng.sample(keepable, max(0, min(config.difficulty.keep_in_place, len(used) - 1, len(keepable)))))
    for mid in sorted(start):
        if mid in keep:
            continue
        before = start[mid]
        if mid in tracks:  # slide along one line only: that line becomes its track
            axis = rng.choice([(Dir.N, Dir.S), (Dir.E, Dir.W)])
            _unpush(lay, start, mid, rng, rng.randint(2, 5), axis)
            if start[mid][0] == before[0]:
                _unpush(lay, start, mid, rng, rng.randint(2, 5), (Dir.E, Dir.W) if axis[0] is Dir.N else (Dir.N, Dir.S))
            if start[mid][0] == before[0]:
                raise _Reject("a track mirror has nowhere to slide")
        else:
            _unpush(lay, start, mid, rng, rng.randint(2, 6))
        p, facing = start[mid]
        for _ in range(rng.choice([0, 1, 1, 2, 3])):
            facing = facing.cw
        start[mid] = (p, facing)
        if start[mid] == before:  # make sure it changed
            start[mid] = (p, facing.cw)
    return start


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
                        rules) -> dict[str, tuple[Pos, Diag]]:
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
        if len(used) < need:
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
    if len(rest) < max(p.track_mirrors, config.difficulty.min_mirrors_in_solution):
        return None
    tracks = rng.sample(rest, p.track_mirrors)
    return walls, statics, tracks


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


def _gaps(lay: _Layout) -> list[list[Pos]]:
    """Gaps 1–3 squares wide in a wall: straight runs of floor with wall at both ends."""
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
                while len(run) < 4 and inside(q) and lay.char(q) == ".":
                    run.append(q)
                    q = _step(q, d)
                if len(run) <= 3 and inside(q) and lay.char(q) == "#":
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
    build = p.targets > 1 and room.statue is None  # build the solution, then put the targets at the beam ends
    sources = _place_sources_and_targets(lay, rng, p.emitters, 0 if build else p.targets)
    _place_splitters(lay, rng, sources, p.splitters)
    _scatter(lay, rng, "o", p.pillars)
    _scatter(lay, rng, "_", p.pits)
    _scatter(lay, rng, "=", p.glass)

    n_fixed = p.static_mirrors + p.reflective_walls
    n_pick = p.movable_mirrors + p.track_mirrors + n_fixed
    need = max(config.difficulty.min_mirrors_in_solution + n_fixed, n_fixed + p.track_mirrors)
    if build:
        built = _construct_solution(lay, rng, n_pick, need, p.targets, config.rules)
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
    walls, statics, tracks = roles
    solved_cells = set(trace(lay.board(placements)).cells)
    _freeze(lay, placements, walls, statics, p.plates, solved_cells, rng)
    # the remaining mirrors, relabelled A, B, C...
    rename = dict(zip(sorted(m for m in placements if m not in walls and m not in statics), MIRROR_LETTERS))
    solution = {rename[m]: v for m, v in placements.items() if m in rename}
    used = {rename[m] for m in used if m in rename}
    tracks = {rename[m] for m in tracks}
    _place_filters(lay, solution, p.filters, solved_cells, rng)
    _place_platforms(lay, solution, p.platforms, solved_cells, rng)

    start = _scramble(lay, solution, used, tracks, config, rng)
    for mid in sorted(tracks):
        lay.specs[mid] = {"kind": "track", "track": [pos_to_label(c) for c in _track(lay, start[mid][0], solution[mid][0], rng)]}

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
    puzzle = replace(puzzle, party_size=d.party_size, speed=d.speed)
    rounds = puzzle.rounds().rounds
    if rounds < d.min_rounds:
        raise _Reject("too few combat rounds")
    if rounds > d.max_rounds:
        raise _Reject("too many combat rounds")
    final = puzzle.final_board()
    end = trace(final)
    on_beam = [m for m in final.mirrors.values() if m.kind in ("movable", "track") and m.pos in end.cells]
    if len(on_beam) < d.min_mirrors_in_solution:
        raise _Reject("the cheapest solution uses too few mirrors")
    fixed_ids = {m.id for m in board.mirrors.values() if m.kind in ("static", "reflective_wall")} - {m.id for m in board.mirrors.values() if m.pos in {f.pos for f in room.fixed_mirrors}}
    if any(final.mirrors[m].pos not in end.cells for m in fixed_ids):
        raise _Reject("the cheapest solution skips a fixed mirror")
    if any(final.mirrors[m].pos == board.mirrors[m].pos for m in tracks):
        raise _Reject("the cheapest solution leaves a track mirror where it is")
    if {pl.id for pl in board.plates} - (puzzle.plates_held | final.pressed_plates):
        raise _Reject("the cheapest solution does not need the pressure plate")
    if any(sp.pos not in end.cells for sp in board.splitters[:1]):
        raise _Reject("the cheapest solution skips the splitter")
    return _place_enemies(puzzle, p.enemies, rng)
