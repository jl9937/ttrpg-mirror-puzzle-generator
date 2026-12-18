"""Near misses: mirror placements that look right until the last step, then fail.

Puzzles are better when several plausible routes almost work (review 2026-12-16). A near miss
is counted once per first bend: the square where the first movable mirror turns the beam, and
the way it turns it. A first bend that can lead to a real solution is not a near miss.

This looks at placements only, as fewest_mirrors does: where mirrors could stand, not whether
the party can push them there, except for the first kind. Kinds, best first:
- "can't push": it would work, but no mirror can be pushed to one of the squares it needs
  (each mirror on its own, from its start; a lower bound, as in the planner);
- "one short": lighting the target this way needs one mirror more than the room has;
- "wrong colour": it reaches the target on a side that lights it, but missed the stained glass
  that gives the colour the target needs (review 2026-12-17);
- "wrong side": the beam reaches the target, but on a side that doesn't light it;
- "no stand": it would work, but a mirror would have to stand on a pit or glass wall;
- "misses": the beam ends against something at most 2 squares from the target.
"""

from collections import deque
from dataclasses import dataclass, field

from mirrorgen.beam import reflect
from mirrorgen.board import Board, Terrain
from mirrorgen.geometry import Dir, Pos
from mirrorgen.pushing import PushMap

PER_IDEA = 3  # pits plant_lures may spend closing off one false idea
KINDS = ("can't push", "one short", "wrong colour", "wrong side", "no stand", "misses")
MISS_DISTANCE = 2


@dataclass(frozen=True)
class NearMiss:
    first: Pos
    turn: Dir
    kind: str
    # mirrors placed (first bend included) before the failure shows: the route's last mirror for
    # "one short" (the room runs out), "no stand" and "can't push" (it can't go there), the
    # route's mirrors for "wrong side" and "misses" (the beam is seen to fail)
    depth: int = field(default=1, compare=False)


def _setup(board: Board):
    targets = [c for c in board.crystals if c.role == "target"]
    if len(board.emitters) != 1 or len(targets) != 1:
        return None
    board = board.apply_plates(frozenset(pl.id for pl in board.plates))
    n = sum(1 for m in board.mirrors.values() if m.kind not in ("static", "reflective_wall", "pivot"))
    return board, targets[0], n


_CTX: list = [None, None]
_MEMO: dict = {}  # board contents -> results already worked out for it (searches, near misses)


def _memo(board: Board) -> dict:
    """Results for this board's contents. The same room is searched many times while it is built
    (planting lures, counting near misses, the first idea), each time on a fresh Board object."""
    key = (board.terrain, tuple(sorted((m.pos, m.facing, m.kind) for m in board.mirrors.values())),
           board.crystals, board.emitters, tuple(sorted(board.filters.items())), board.raised_platforms)
    memo = _MEMO.get(key)
    if memo is None:
        if len(_MEMO) > 32:
            _MEMO.clear()
        memo = _MEMO[key] = {}
    return memo


def _cells(board: Board, kinds) -> frozenset:
    return frozenset((x, y) for y in range(board.height) for x in range(board.width) if board.terrain[y][x] in kinds)


def _cached_search(board: Board, memo: dict, target, start: Pos, d0: Dir, name: str, stands: frozenset, colour):
    key = ("search", start, d0, name, colour)
    if key not in memo:
        memo[key] = _search(board, target, start, d0, stands, colour)
    return memo[key]


def _context(board: Board):
    """Per board, computed once and reused by every search on it: the fixed mirrors, the
    squares that stop the beam (off the map, walls, pillars, doors, crystals, beam sources,
    raised platforms) and the splitter squares, where no mirror can turn the beam."""
    if _CTX[0] is board:
        return _CTX[1]
    blocked = {Terrain.WALL, Terrain.PILLAR, Terrain.DOOR}
    fixed = {m.pos: m.facing for m in board.mirrors.values() if m.kind in ("static", "reflective_wall")}
    stop = set(board.crystals_at) | set(board.emitter_at) | set(board.raised_platforms)
    for y in range(-1, board.height + 1):
        for x in range(-1, board.width + 1):
            if not board.in_bounds((x, y)) or board.terrain_at((x, y)) in blocked:
                stop.add((x, y))
    pivots = {m.pos for m in board.mirrors.values() if m.kind == "pivot"}
    ctx = (fixed, stop, set(board.splitter_at), pivots)
    _CTX[0], _CTX[1] = board, ctx
    return ctx


def _colour_at(board: Board, p: Pos) -> str:
    """The beam's colour on square `p` of the first ray (after any stained glass before it)."""
    e = board.emitters[0]
    colour, q = e.colour, (e.pos[0] + e.dir.dx, e.pos[1] + e.dir.dy)
    while q != p:
        colour = board.filters.get(q, colour)
        q = (q[0] + e.dir.dx, q[1] + e.dir.dy)
    return board.filters.get(p, colour)


def _search(board: Board, target, start: Pos, d0: Dir, stands, colour: str | None = None):
    """0-1 search from a mirror at `start` sending the beam `d0` (cost 1), in `colour`. Returns
    the cheapest cost to light the target, to reach a lit side in the wrong colour, to reach it on
    a wrong side, and to end the beam near it."""
    fixed, stop, no_turn, pivots = _context(board)
    filters = board.filters
    want = target.colour
    best = {"lit": None, "wrong colour": None, "wrong side": None, "misses": None, "turns": None}
    parent = {}

    def note(k, cost):
        if best[k] is None or cost < best[k]:
            best[k] = cost

    c0 = colour if want else None  # colour only matters when the target asks for one
    dist = {(start, d0, c0): 1}
    queue = deque([(1, start, d0, c0)])
    tx, ty = target.pos
    while queue:
        cost, pos, d, col = queue.popleft()
        if dist.get((pos, d, col)) != cost:
            continue
        p = (pos[0] + d.dx, pos[1] + d.dy)
        if p == target.pos:
            k = "wrong side" if d not in target.faces else "lit" if want is None or col == want else "wrong colour"
            if k == "lit" and (best["lit"] is None or cost < best["lit"]):
                turns, s_ = [], (pos, d, col)
                while s_ is not None:
                    prev = parent.get(s_)
                    if prev is None or prev[1] != s_[1]:
                        turns.append(s_[0])
                    s_ = prev
                best["turns"] = turns[::-1]
            note(k, cost)
            continue
        if p in stop:
            if abs(pos[0] - tx) + abs(pos[1] - ty) <= MISS_DISTANCE:
                note("misses", cost)
            continue
        moves = []
        if p in pivots:  # it turns where it stands: free to set either way, and it never lets the beam through
            moves += [(cost, d.cw), (cost, d.ccw)]
        elif p in fixed:
            out = reflect(fixed[p], d)
            if out is not None:
                moves.append((cost, out))
        else:
            moves.append((cost, d))
            if p not in no_turn and p in stands:
                moves += [(cost + 1, d.cw), (cost + 1, d.ccw)]
        ncol = filters.get(p, col) if want else None
        for c, nd in moves:
            if c < dist.get((p, nd, ncol), 99):
                dist[(p, nd, ncol)] = c
                parent[(p, nd, ncol)] = (pos, d, col)
                (queue.appendleft if c == cost else queue.append)((c, p, nd, ncol))
    return best


def near_misses(board: Board, pushing: bool = True) -> list[NearMiss]:
    got = _setup(board)
    if got is None:
        return []
    board, target, n = got
    memo = _memo(board)
    if ("near misses", pushing) in memo:
        return list(memo[("near misses", pushing)])
    floor_kinds = {Terrain.FLOOR, Terrain.PLATE}
    floor = _cells(board, floor_kinds)
    loose = _cells(board, floor_kinds | {Terrain.PIT, Terrain.GLASS})
    if pushing:
        pm = PushMap(board, allow_pull=False)
        reach = {q for m in board.mirrors.values() if m.kind not in ("static", "reflective_wall") for q in pm.distances(m)}
        pushable = frozenset(floor & reach)
    else:  # placements only: anywhere a mirror can stand
        reach = floor | loose
        pushable = floor

    fixed = {m.pos for m in board.mirrors.values() if m.kind in ("static", "reflective_wall", "pivot")}  # the first ray stops at them
    found = []
    e = board.emitters[0]
    p = (e.pos[0] + e.dir.dx, e.pos[1] + e.dir.dy)
    blocked = {Terrain.WALL, Terrain.PILLAR, Terrain.DOOR}
    while board.in_bounds(p) and board.terrain_at(p) not in blocked and p not in fixed \
            and p not in board.crystals_at and p not in board.raised_platforms:
        t = board.terrain_at(p)
        colour = _colour_at(board, p)
        for turn in (e.dir.cw, e.dir.ccw):
            kind = None
            if t in floor_kinds:
                best = _cached_search(board, memo, target, p, turn, "floor", floor, colour)
                if best["lit"] is not None and best["lit"] <= n:
                    pushed = _cached_search(board, memo, target, p, turn, f"pushable {pushing}", pushable, colour) \
                        if p in reach else {"lit": None}
                    if pushed["lit"] is not None and pushed["lit"] <= n:
                        continue  # a real solution starts this way
                    found.append(NearMiss(p, turn, "can't push", max(1, best["lit"] - 1)))
                    continue
                if best["lit"] == n + 1:
                    kind, depth = "one short", n
                elif best["wrong colour"] is not None and best["wrong colour"] <= n:
                    kind, depth = "wrong colour", best["wrong colour"]
                elif best["wrong side"] is not None and best["wrong side"] <= n:
                    kind, depth = "wrong side", best["wrong side"]
            if kind is None:
                lb = _cached_search(board, memo, target, p, turn, "loose", loose, colour)
                if lb["lit"] is not None and lb["lit"] <= n:
                    kind, depth = "no stand", max(1, lb["lit"] - 1)
                elif t in floor_kinds and best["misses"] is not None and best["misses"] <= n:
                    kind, depth = "misses", best["misses"]
            if kind:
                found.append(NearMiss(p, turn, kind, depth))
        p = (p[0] + e.dir.dx, p[1] + e.dir.dy)
    memo[("near misses", pushing)] = tuple(found)
    return found


def deception_score(board: Board, pushing: bool = True, min_depth: int = 1) -> int | None:
    """How many different ideas (see `ideas`) lead to a near miss that fails only after
    `min_depth` mirrors or more; None for rooms with more than one beam source or target."""
    if _setup(board) is None:
        return None
    return len(ideas([m for m in near_misses(board, pushing) if m.depth >= min_depth]))


def first_idea(board: Board, min_depth: int = 1) -> str | None:
    """What a party working step by step from the light source tries first: the first square
    along the beam where a mirror starts either a real route or a near miss that fails after
    `min_depth`+ mirrors. "real" if every way of turning there that looks promising works,
    "near miss" if one of them is a near miss (the obvious first move is a trap); None if
    nothing along the beam looks promising, or the room has more than one beam."""
    if _setup(board) is None:
        return None
    misses = {(m.first, m.turn) for m in near_misses(board) if m.depth >= min_depth}
    any_miss = {(m.first, m.turn) for m in near_misses(board)}
    real = {k for k in real_routes(board) if k not in any_miss}
    for p, turn in _first_bends(board):
        if (p, turn) in misses:
            return "near miss"
        if (p, turn) in real:
            other = (p, turn.reverse)
            return "near miss" if other in misses else "real"
    return None


def ideas(misses: list[NearMiss]) -> list[list[NearMiss]]:
    """Near misses grouped into different ideas: neighbouring first bends that turn the same way
    and fail the same way are one idea ("turn east anywhere in column R")."""
    groups: list[list[NearMiss]] = []
    for m in misses:
        for g in groups:
            last = g[-1]
            if last.turn == m.turn and last.kind == m.kind and abs(last.first[0] - m.first[0]) + abs(last.first[1] - m.first[1]) == 1:
                g.append(m)
                break
        else:
            groups.append([m])
    return groups


def _first_bends(board: Board):
    e = board.emitters[0]
    blocked = {Terrain.WALL, Terrain.PILLAR, Terrain.DOOR}
    fixed = {m.pos for m in board.mirrors.values() if m.kind in ("static", "reflective_wall", "pivot")}  # the first ray stops at them
    p = (e.pos[0] + e.dir.dx, e.pos[1] + e.dir.dy)
    while board.in_bounds(p) and board.terrain_at(p) not in blocked and p not in fixed \
            and p not in board.crystals_at and p not in board.raised_platforms:
        if board.terrain_at(p) in (Terrain.FLOOR, Terrain.PLATE):
            for turn in (e.dir.cw, e.dir.ccw):
                yield p, turn
        p = (p[0] + e.dir.dx, p[1] + e.dir.dy)


def real_routes(board: Board) -> dict:
    """First bends that can light the target with the room's mirrors (placements only), each
    with the squares where its cheapest route turns, first bend first."""
    got = _setup(board)
    if got is None:
        return {}
    board, target, n = got
    memo = _memo(board)
    floor = _cells(board, {Terrain.FLOOR, Terrain.PLATE})

    out = {}
    for p, turn in _first_bends(board):
        best = _cached_search(board, memo, target, p, turn, "floor", floor, _colour_at(board, p))
        if best["lit"] is not None and best["lit"] <= n:
            out[(p, turn)] = best["turns"]
    return out


def plant_lures(board: Board, keep: set, want: int, rng, most: int = 6, min_depth: int = 1,
                routes_out: list | None = None) -> list[Pos]:
    """Pits that turn other working routes into near misses: each goes on the latest turn of
    another first bend's cheapest route (never on a square in `keep`, the real solution's
    mirror squares), so that route looks right until its last mirror has nowhere to stand.
    Stops when the room has `want` near misses, or after `most` pits. Only routes long enough to
    fail after `min_depth` mirrors are used: a shorter one doesn't count at that level. Returns the pits."""
    from dataclasses import replace

    pits: list[Pos] = []
    keep_first = {q for q in keep}

    def spoil_at(t):
        """The latest turn of route `t` (after its first) that the answer doesn't use, or None. (The last turn is usually the answer's own last mirror, in front of
        the target: every route that lights the target makes it. 2026-12-17: no pits were planted.)"""
        # (any turn after the first: near_misses measures a "no stand" route's depth by its length)
        for i in range(len(t) - 1, 0, -1):
            if t[i] not in keep:
                return i
        return None

    def with_pit(b, q):
        rows = [list(r) for r in b.terrain]
        rows[q[1]][q[0]] = Terrain.PIT
        return replace(b, terrain=tuple(tuple(r) for r in rows))

    # One idea at a time (2026-12-17): in an open room one pit only closes one path, and the beam
    # finds another way from the same first bend. Keep closing that bend's cheapest route, up to
    # PER_IDEA pits, until no route from it works; if it still works, take the pits back.
    tried: set = set()
    while len(pits) < most and deception_score(board, pushing=False, min_depth=min_depth) < want:
        routes = [(fb, t, spoil_at(t)) for fb, t in real_routes(board).items() if fb[0] not in keep_first and fb not in tried]
        routes = [r for r in routes if r[2] is not None]
        rng.shuffle(routes)
        routes.sort(key=lambda r: -r[2])  # latest first: the route holds up longest
        if not routes:
            break
        fb = routes[0][0]
        tried.add(fb)
        trial, placed, spoiled = board, [], []
        for _ in range(min(PER_IDEA, most - len(pits))):
            t = real_routes(trial).get(fb)
            if t is None:
                break
            i = spoil_at(t)
            if i is None:
                break
            trial = with_pit(trial, t[i])
            placed.append(t[i])
            spoiled.append(t[:i + 1])
        if fb in real_routes(trial) or not placed:
            continue  # this idea can't be closed off cheaply
        board = trial
        pits += placed
        if routes_out is not None:
            routes_out += spoiled  # each spoiled route's turns, first to the pit
    return pits


def reversed_boards(board: Board) -> list[Board]:
    """The room run backwards, once per side the target lights from: the target fires out of that
    side, and the beam source becomes a target lit by a beam arriving against its firing. Beams
    retrace their paths (one-sided mirrors reflect the same pair of directions both ways), so a
    route found here is a route there: this is how a party works back from the target."""
    from dataclasses import replace

    from mirrorgen.board import Crystal, Emitter

    got = _setup(board)
    if got is None:
        return []
    _, target, _ = got
    e = board.emitters[0]
    blocked = {Terrain.WALL, Terrain.PILLAR, Terrain.DOOR}
    crystals = tuple(c for c in board.crystals if c is not target) + (
        Crystal(target.id, e.pos, "target", frozenset({e.dir.reverse}), target.colour),)
    # Mirrors that can't be pushed decide where the beam goes next: follow them, as a party would
    # (review 2026-12-17: a pivot beside the target gave the route away, and the check stopped at
    # it). A fixed mirror sends the beam one way; a pivot either way. Each way out is one room.
    fixed = {m.pos: m for m in board.mirrors.values() if m.kind in ("static", "reflective_wall", "pivot")}
    out = []
    starts = [(target.pos, d.reverse, frozenset()) for d in sorted(target.faces, key=lambda d: d.name)]
    while starts:
        pos, d, used = starts.pop(0)
        q = (pos[0] + d.dx, pos[1] + d.dy)
        while board.in_bounds(q) and board.terrain_at(q) not in blocked and q not in fixed \
                and q not in board.crystals_at and q not in board.emitter_at:
            if board.terrain_at(q) in (Terrain.FLOOR, Terrain.PLATE):
                break  # a square where a mirror could stand: the party's ideas start here
            q = (q[0] + d.dx, q[1] + d.dy)
        m = fixed.get(q)
        if m is not None and q not in used and len(used) < 6:
            outs = [d.cw, d.ccw] if m.kind == "pivot" else [reflect(m.facing, d)]
            starts += [(q, o, used | {q}) for o in outs if o is not None]
            continue
        if not board.in_bounds(q) or board.terrain_at(q) in blocked or q in board.crystals_at or q in board.emitter_at:
            continue
        mirrors = {k: v for k, v in board.mirrors.items() if v.pos not in used}
        out.append(replace(board, emitters=(Emitter(e.id, pos, d, e.colour),), crystals=crystals, mirrors=mirrors))
    return out


def backward_idea(board: Board, min_depth: int = 1) -> str | None:
    """`first_idea` for a party working back from the target: "real" if, from some side the target
    lights from, the first promising square back starts the real route; "near miss" if every side's
    first promising square is a near miss; None if no side has one (or the room has 2+ beams)."""
    found = [first_idea(r, min_depth) for r in reversed_boards(board)]
    if "real" in found:
        return "real"
    return "near miss" if "near miss" in found else None
