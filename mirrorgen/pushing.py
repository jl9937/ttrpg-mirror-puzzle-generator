"""Push planner (PLAN.md sections 2.6, 6.2).

The party is one pusher who starts on the entry cell. A push moves a mirror one
cell directly away from the pusher; a pull (only when `allow_pull`) drags it one
cell toward the pusher. Rotations are 90 degree turns made from any neighbouring
cell. `plan_pushes` runs A* over (mirror cells, pusher region, which rotations are
done); `cheapest_plan` tries goal layouts in order of lower bound.
"""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

from mirrorgen.board import Board, Mirror
from mirrorgen.geometry import Diag, Dir, Pos
from mirrorgen.rules import Rules

if TYPE_CHECKING:  # solver imports PushMap from here, so import it lazily
    from mirrorgen.solver import GoalConfig

DEFAULT_MAX_NODES = 200_000


# --- results ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Action:
    """One step. `push`/`pull`: `dir_or_turn` is the direction the mirror moves.
    `rotate`: `dir_or_turn` is "cw" or "ccw" (one 90 degree turn). `pusher_from` is
    the cell the pusher stands on when it acts (walking there first is free)."""

    kind: Literal["push", "pull", "rotate"]
    mirror_id: str
    dir_or_turn: Dir | str
    pusher_from: Pos


@dataclass(frozen=True)
class Found:
    """A plan that works. `proven_cheapest` is False when part of the search ran out of
    nodes, so a cheaper plan might exist: it is then only the best one found."""

    plan: list[Action]
    goal: GoalConfig | None = None
    proven_cheapest: bool = True

    @property
    def cost(self) -> int:
        return len(self.plan)


@dataclass(frozen=True)
class Infeasible:
    """The whole search space was exhausted: no plan exists."""


@dataclass(frozen=True)
class Unknown:
    """The node limit was hit before an answer was found."""

    reason: str


PlanResult = Found | Infeasible | Unknown


def _optimistic(board: Board) -> Board:
    """Every door open and every platform lowered: where people could ever walk, for
    lower bounds (a plate held later may open a door)."""
    return replace(board, open_doors=frozenset(board.doors), raised_platforms=frozenset())


class PushMap:
    """Push distances for one mirror at a time, ignoring every other mirror.

    State = (mirror cell, which region of the floor the pusher is in). A region is
    a connected component of the walkable cells minus the mirror's own cell. Doors
    count as open, so the distances are lower bounds even when a plate opens one.
    A mirror pushed into a pit stays there.
    """

    def __init__(self, board: Board, allow_pull: bool):
        self.board = board
        self.allow_pull = allow_pull
        opt = _optimistic(board)
        self.walkable = {
            (x, y) for y in range(board.height) for x in range(board.width) if opt.is_walkable((x, y))
        }
        self._regions: dict = {}
        walkable = self.walkable
        self._order = sorted(walkable)
        self._nbrs = {
            (x, y): [nb for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)) if nb in walkable]
            for x, y in self._order
        }
        self._cuts = self._cut_cells()
        self._dist: dict[str, dict[Pos, int]] = {}

    def _regions_without(self, m: Pos) -> dict[Pos, int]:
        regions = self._regions.get(m)
        if regions is None:
            nbrs = self._nbrs
            if m not in self._cuts:  # removing this cell splits no region: same regions as without it
                regions = self._regions.get(None)
                if regions is None:
                    regions = self._fill(None)
                    self._regions[None] = regions
            else:
                regions = self._fill(m)
            self._regions[m] = regions
        return regions

    def _cut_cells(self) -> set[Pos]:
        """Cells whose removal splits a region of the floor in two (articulation points)."""
        nbrs = self._nbrs
        order: dict[Pos, int] = {}
        low: dict[Pos, int] = {}
        cuts: set[Pos] = set()
        counter = 0
        for root in self._order:
            if root in order:
                continue
            order[root] = low[root] = counter
            counter += 1
            children = 0
            stack = [(root, None, iter(nbrs[root]))]
            while stack:
                v, parent, it = stack[-1]
                for w in it:
                    if w not in order:
                        order[w] = low[w] = counter
                        counter += 1
                        stack.append((w, v, iter(nbrs[w])))
                        break
                    if w != parent:
                        low[v] = min(low[v], order[w])
                else:
                    stack.pop()
                    if parent is not None:
                        low[parent] = min(low[parent], low[v])
                        if parent == root:
                            children += 1
                        elif low[v] >= order[parent]:
                            cuts.add(parent)
            if children > 1:
                cuts.add(root)
        return cuts

    def _fill(self, m) -> dict[Pos, int]:
        nbrs = self._nbrs
        regions: dict[Pos, int] = {}
        next_id = 0
        for start in self._order:
            if start == m or start in regions:
                continue
            regions[start] = next_id
            stack = [start]
            while stack:
                for nb in nbrs[stack.pop()]:
                    if nb != m and nb not in regions:
                        regions[nb] = next_id
                        stack.append(nb)
            next_id += 1
        return regions

    def distances(self, mirror: Mirror) -> dict[Pos, int]:
        """Fewest pushes from the mirror's start to each cell it can be pushed to."""
        cached = self._dist.get(mirror.id)
        if cached is not None:
            return cached
        board = self.board
        if self.allow_pull:
            # Pulling is not modelled: drop the bound (0 pushes anywhere a mirror may stand).
            cells = [(x, y) for y in range(board.height) for x in range(board.width) if board.can_take_mirror((x, y))]
            if mirror.track is not None:
                cells = [p for p in cells if p in mirror.track]
            dist = {p: 0 for p in cells}
            dist[mirror.pos] = 0
        else:
            dist = {mirror.pos: 0}
            start_region = self._regions_without(mirror.pos).get(board.entry)
            seen = {(mirror.pos, start_region)}
            queue = deque([(mirror.pos, start_region, 0)])
            while queue:
                m, region, steps = queue.popleft()
                if board.is_pit(m):
                    continue  # fallen in: it never moves again
                regions = self._regions_without(m)
                for d in Dir:
                    stand = (m[0] - d.dx, m[1] - d.dy)
                    dest = (m[0] + d.dx, m[1] + d.dy)
                    if regions.get(stand) != region or not board.can_take_mirror(dest):
                        continue
                    if mirror.track is not None and dest not in mirror.track:
                        continue
                    state = (dest, self._regions_without(dest).get(m))
                    if state in seen:
                        continue
                    seen.add(state)
                    dist.setdefault(dest, steps + 1)
                    queue.append((dest, state[1], steps + 1))
        self._dist[mirror.id] = dist
        return dist


def rotation_steps(a: Diag, b: Diag) -> int:
    """Fewest quarter turns (either way) from facing a to facing b."""
    steps = 0
    f = a
    while f is not b:
        f = f.cw
        steps += 1
    return min(steps, 4 - steps)


def _turns(a: Diag, b: Diag) -> list[str]:
    cw = 0
    f = a
    while f is not b:
        f = f.cw
        cw += 1
    return ["cw"] * cw if cw <= 2 else ["ccw"] * (4 - cw)


# --- the physical world ----------------------------------------------------------------


class _World:
    """Static facts for one board: where people can walk, where mirrors can be pushed.

    A mirror standing on a plate holds it down, which may open a door or move a
    platform; `sub(cells)` gives the world for the plates the mirrors at `cells` hold.
    """

    def __init__(self, board: Board):
        self.board = board
        cells = [(x, y) for y in range(board.height) for x in range(board.width)]
        self.walk = frozenset(p for p in cells if board.is_walkable(p))
        self.hold = frozenset(p for p in cells if board.can_take_mirror(p))
        self.pits = frozenset(p for p in cells if board.is_pit(p))
        opt = _optimistic(board)
        self.opt_walk = frozenset(p for p in cells if opt.is_walkable(p))
        # plates that change where people walk, and are not already held
        self.walk_plates = {
            p.pos: p.id for p in board.plates
            if p.id not in board.applied_plates and any(e.kind != "rotate_mirror" for e in p.effects)
        }
        self._sub: dict[frozenset[str], _World] = {}
        self._rev: dict[tuple[str, Pos], dict[Pos, int]] = {}

    def sub(self, cells) -> _World:
        """The world while mirrors stand at `cells` (holding down any plates there)."""
        if not self.walk_plates:
            return self
        pressed = frozenset(pid for pos, pid in self.walk_plates.items() if pos in cells)
        if not pressed:
            return self
        w = self._sub.get(pressed)
        if w is None:
            w = self._sub[pressed] = _World(self.board.apply_plates(pressed))
        return w

    def reach(self, start: Pos, occupied) -> set[Pos]:
        """Cells the pusher can walk to from `start` (mirrors block)."""
        walk = self.walk
        if start not in walk or start in occupied:
            return set()
        seen = {start}
        stack = [start]
        while stack:
            x, y = stack.pop()
            for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if nb in walk and nb not in seen and nb not in occupied:
                    seen.add(nb)
                    stack.append(nb)
        return seen

    def moves(self, mirror: Mirror, m: Pos, occupied, region, allow_pull: bool):
        """Legal pushes (and pulls) of `mirror` standing at `m`: (dir, stand, new mirror cell, new pusher cell)."""
        if m in self.pits:
            return  # it fell in
        for d in Dir:
            dx, dy = d.dx, d.dy
            dest = (m[0] + dx, m[1] + dy)
            if dest not in self.hold or dest in occupied:
                continue
            if mirror.track is not None and dest not in mirror.track:
                continue
            stand = (m[0] - dx, m[1] - dy)
            if stand in region:
                yield d, "push", stand, dest, m
            if allow_pull and dest in region:
                beyond = (dest[0] + dx, dest[1] + dy)
                if beyond in self.walk and beyond not in occupied:
                    yield d, "pull", dest, dest, beyond

    def dist_to(self, mirror: Mirror, goal: Pos, allow_pull: bool) -> dict[Pos, int]:
        """Lower bound on pushes from each cell to `goal`, ignoring other mirrors and
        where the pusher can really get to (only that the stand cell is walkable)."""
        key = (mirror.id, goal)
        cached = self._rev.get(key)
        if cached is not None:
            return cached
        dist = {goal: 0}
        queue = deque([goal])
        while queue:
            cell = queue.popleft()
            for d in Dir:
                src = (cell[0] - d.dx, cell[1] - d.dy)  # a mirror at src, moved by d, lands on cell
                if src in dist or src not in self.hold or src in self.pits:
                    continue
                if mirror.track is not None and (cell not in mirror.track or src not in mirror.track):
                    continue
                stand = (src[0] - d.dx, src[1] - d.dy)
                walk = self.opt_walk  # a door may open later, so assume it is open
                ok = stand in walk or (allow_pull and cell in walk and (cell[0] + d.dx, cell[1] + d.dy) in walk)
                if ok:
                    dist[src] = dist[cell] + 1
                    queue.append(src)
        self._rev[key] = dist
        return dist


def _movable(board: Board) -> list[Mirror]:
    return sorted((m for m in board.mirrors.values() if m.kind in ("movable", "track", "pivot")), key=lambda m: m.id)


def pusher_reach(board: Board, pusher: Pos | None = None) -> set[Pos]:
    """Cells the pusher can walk to (from the entry cell by default)."""
    world = _World(board.live())
    occupied = {m.pos for m in board.mirrors.values()}
    return world.reach(board.entry if pusher is None else pusher, occupied)


def legal_pushes(board: Board, rules: Rules | None = None, pusher: Pos | None = None) -> list[Action]:
    """Every push (and pull, if the rules allow) available right now."""
    rules = rules or Rules()
    world = _World(board.live())
    occupied = {m.pos for m in board.mirrors.values()}
    region = world.reach(board.entry if pusher is None else pusher, occupied)
    out = []
    for mirror in _movable(board):
        for d, kind, stand, _dest, _pusher in world.moves(mirror, mirror.pos, occupied, region, rules.allow_pull):
            out.append(Action(kind, mirror.id, d, stand))
    return out


# --- A* ---------------------------------------------------------------------------------


def plan_pushes(
    board: Board,
    goal: GoalConfig,
    rules: Rules | None = None,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
    _world: _World | None = None,
) -> PlanResult:
    """Cheapest push sequence from `board` to the goal layout, rotations included.

    Cost = pushes + rotations. Rotations do not change what can be pushed, and each
    mirror's rotation count is fixed, so A* minimises pushes; each rotation is made
    at the first state where the pusher can reach a neighbour of that mirror.
    """
    rules = rules or Rules()
    applied = board.apply_plates(goal.plates_held)  # plates are held for the whole plan
    world = _world if _world is not None else _World(applied)
    mirrors = _movable(applied)
    n = len(mirrors)
    goal_cells = tuple(goal.placements[m.id][0] for m in mirrors)
    turns = [_turns(m.facing, goal.placements[m.id][1]) for m in mirrors]
    need = [bool(t) for t in turns]
    if any(need[i] and not m.turnable for i, m in enumerate(mirrors)):
        return Infeasible()  # it would have to turn, and it can't
    allow_pull = rules.allow_pull

    dists = [world.dist_to(m, goal_cells[i], allow_pull) for i, m in enumerate(mirrors)]

    def h(cells) -> int:
        total = 0
        for i in range(n):
            d = dists[i].get(cells[i])
            if d is None:
                return -1
            total += d
        return total

    def settle(cells, region, done):
        """Mark rotations that can be made from this region; return (done, newly rotated ids)."""
        if all(done):
            return done, []
        new = list(done)
        fresh = []
        for i in range(n):
            if not done[i]:
                x, y = cells[i]
                for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if nb in region:
                        new[i] = True
                        fresh.append((i, nb))
                        break
        return (tuple(new) if fresh else done), fresh

    start_cells = tuple(m.pos for m in mirrors)
    if len(set(start_cells)) != n:
        return Infeasible()
    h0 = h(start_cells)
    if h0 < 0:
        return Infeasible()
    occupied0 = set(start_cells)
    region0 = world.sub(occupied0).reach(applied.entry, occupied0)
    if not region0:
        return Infeasible()
    done0 = tuple(not x for x in need)
    done0, fresh0 = settle(start_cells, region0, done0)

    counter = 0
    # node: parent index, actions taken to arrive here
    nodes: list[tuple[int, list[Action]]] = [(-1, [])]
    start_actions = [Action("rotate", mirrors[i].id, t, stand) for i, stand in fresh0 for t in turns[i]]
    nodes[0] = (-1, start_actions)
    best_g: dict[tuple, int] = {}
    key0 = (start_cells, min(region0), done0)
    best_g[key0] = 0
    # heap entries: (f, -g, counter, g, node index, cells, pusher cell, done)
    heap = [(h0, 0, counter, 0, 0, start_cells, applied.entry, done0)]
    expanded = 0

    while heap:
        f, _ng, _c, g, idx, cells, pusher, done = heapq.heappop(heap)
        occupied = set(cells)
        here = world.sub(occupied)
        region = here.reach(pusher, occupied)
        if not region:
            continue  # a door shut on the pusher
        key = (cells, min(region), done)
        if best_g.get(key, g) < g:
            continue
        if cells == goal_cells and all(done):
            actions: list[Action] = []
            i = idx
            chain = []
            while i != -1:
                chain.append(nodes[i][1])
                i = nodes[i][0]
            for acts in reversed(chain):
                actions.extend(acts)
            return Found(actions, goal)
        expanded += 1
        if expanded > max_nodes:
            return Unknown(f"node limit {max_nodes} reached")
        for i, mirror in enumerate(mirrors):
            m = cells[i]
            for d, kind, stand, dest, new_pusher in here.moves(mirror, m, occupied, region, allow_pull):
                new_cells = cells[:i] + (dest,) + cells[i + 1 :]
                hh = h(new_cells)
                if hh < 0:
                    continue
                new_occ = set(new_cells)
                new_region = world.sub(new_occ).reach(new_pusher, new_occ)
                if not new_region:
                    continue
                new_done, fresh = settle(new_cells, new_region, done)
                nkey = (new_cells, min(new_region), new_done)
                ng = g + 1
                if best_g.get(nkey, 1 << 30) <= ng:
                    continue
                best_g[nkey] = ng
                acts = [Action(kind, mirror.id, d, stand)]
                acts += [Action("rotate", mirrors[j].id, t, st) for j, st in fresh for t in turns[j]]
                nodes.append((idx, acts))
                counter += 1
                heapq.heappush(heap, (ng + hh, -ng, counter, ng, len(nodes) - 1, new_cells, new_pusher, new_done))
    return Infeasible()


# --- cheapest overall ---------------------------------------------------------------------


def cheapest_plan(
    board: Board,
    rules: Rules | None = None,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
    goal_max_nodes: int = 200_000,
    max_layouts: int | None = None,
    max_unknown: int | None = None,
) -> PlanResult:
    """The cheapest plan over all goal layouts.

    Layouts are tried in order of lower bound and the search stops once the best real
    cost is no more than the next layout's lower bound. `Infeasible` only if the goal
    search finished and every layout was proved unreachable; if any layout hit the
    node limit (or the goal search might be incomplete) and no plan was found, the
    answer is `Unknown`. `max_layouts` caps how many layouts are planned: past it, the best
    plan so far is returned unproven (or `Unknown` if there is none). `max_unknown` gives up,
    with `Unknown`, once that many layouts ran out of nodes before any plan was found.
    """
    from mirrorgen.solver import search_goal_configs

    rules = rules or Rules()
    search = search_goal_configs(board, rules, max_nodes=goal_max_nodes)
    best: Found | None = None
    unknown: list[tuple[GoalConfig, Unknown]] = []
    worlds: dict[frozenset, _World] = {}  # one cached World (and distance maps) per plate set
    stopped = False
    for tried, cfg in enumerate(search.configs):
        if best is not None and best.cost <= cfg.lower_bound_cost:
            break
        if max_layouts is not None and tried >= max_layouts:
            stopped = True
            break
        world = worlds.get(cfg.plates_held)
        if world is None:
            world = worlds[cfg.plates_held] = _World(board.apply_plates(cfg.plates_held))
        res = plan_pushes(board, cfg, rules, max_nodes=max_nodes, _world=world)
        if isinstance(res, Found):
            if best is None or res.cost < best.cost:
                best = res
        elif isinstance(res, Unknown):
            unknown.append((cfg, res))
            if best is None and max_unknown is not None and len(unknown) >= max_unknown:
                return res
    if best is not None:
        # A layout that ran out of nodes could still beat `best` if its lower bound is below
        # best's cost; an unfinished goal search could have missed a cheaper layout.
        unproven = stopped or not search.complete or any(cfg.lower_bound_cost < best.cost for cfg, _ in unknown)
        return replace(best, proven_cheapest=not unproven)
    if unknown:
        return unknown[0][1]
    if stopped:
        return Unknown(f"stopped after planning {max_layouts} layouts")
    if not search.complete:
        return Unknown(f"goal search stopped at its node limit ({goal_max_nodes}) before finding a layout")
    return Infeasible()
