"""Goal search: which mirror layouts solve the room (PLAN.md section 6.1).

The search lifts every movable and track mirror off the board, then follows the
beam. Wherever the beam crosses a free cell it may pass, or turn on a mirror
placed there ("slot"). When every beam has stopped, the slots are matched to real
mirrors, leftover mirrors are parked if they are in the way, and the resulting
layout is re-traced with `is_solved` before it is accepted.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from itertools import combinations

from mirrorgen.beam import _SPLIT, is_solved, reflect, trace
from mirrorgen.board import Board, Mirror, Terrain
from mirrorgen.geometry import Diag, Dir, Pos
from mirrorgen.rules import Rules


@dataclass(frozen=True)
class GoalConfig:
    """A layout that wins. `placements` has every movable and track mirror (static
    mirrors are not listed: plates turn them). `lower_bound_cost` is a lower bound
    on pushes plus rotations."""

    placements: dict[str, tuple[Pos, Diag]]
    plates_held: frozenset[str]
    lower_bound_cost: int


# --- single-mirror push distances -----------------------------------------------------


class _PushMap:
    """Push distances for one mirror at a time, ignoring every other mirror.

    State = (mirror cell, which region of the floor the pusher is in). A region is
    a connected component of the walkable cells minus the mirror's own cell.
    """

    def __init__(self, board: Board, allow_pull: bool):
        self.board = board
        self.allow_pull = allow_pull
        self.walkable = {
            (x, y) for y in range(board.height) for x in range(board.width) if board.is_walkable((x, y))
        }
        self._regions: dict[Pos, dict[Pos, int]] = {}
        self._dist: dict[str, dict[Pos, int]] = {}

    def _regions_without(self, m: Pos) -> dict[Pos, int]:
        regions = self._regions.get(m)
        if regions is None:
            regions = {}
            walkable = self.walkable
            next_id = 0
            for start in sorted(walkable):
                if start == m or start in regions:
                    continue
                regions[start] = next_id
                stack = [start]
                while stack:
                    x, y = stack.pop()
                    for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                        if nb != m and nb in walkable and nb not in regions:
                            regions[nb] = next_id
                            stack.append(nb)
                next_id += 1
            self._regions[m] = regions
        return regions

    def distances(self, mirror: Mirror) -> dict[Pos, int]:
        """Fewest pushes from the mirror's start to each cell it can be pushed to."""
        cached = self._dist.get(mirror.id)
        if cached is not None:
            return cached
        board = self.board
        if self.allow_pull:
            # Pulling is not modelled: drop the bound (0 pushes anywhere a mirror may stand).
            cells = [(x, y) for y in range(board.height) for x in range(board.width) if board.can_hold_mirror((x, y))]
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
                regions = self._regions_without(m)
                for d in Dir:
                    stand = (m[0] - d.dx, m[1] - d.dy)
                    dest = (m[0] + d.dx, m[1] + d.dy)
                    if regions.get(stand) != region or not board.can_hold_mirror(dest):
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


def _rotation_steps(a: Diag, b: Diag) -> int:
    steps = 0
    f = a
    while f is not b:
        f = f.cw
        steps += 1
    return min(steps, 4 - steps)


# --- beam-guided search --------------------------------------------------------------

_FREE, _PASS, _FILTER, _STOP, _EMITTER, _CRYSTAL, _MIRROR, _SPLITTER = range(8)
_HITTING = {d: tuple(f for f in Diag if d.reverse in f.components) for d in Dir}
_BLOCKING = {d: next(f for f in Diag if d.reverse not in f.components) for d in Dir}


def _cell_table(board: Board) -> dict[Pos, tuple]:
    """What the beam meets in each cell of the lifted board."""
    table: dict[Pos, tuple] = {}
    for y in range(board.height):
        for x in range(board.width):
            p = (x, y)
            t = board.terrain_at(p)
            if p in board.emitter_at:
                info = (_EMITTER, None)
            elif p in board.crystals_at:
                info = (_CRYSTAL, board.crystals_at[p])
            elif p in board.mirror_at:
                info = (_MIRROR, board.mirror_at[p].facing)
            elif p in board.splitter_at:
                info = (_SPLITTER, _SPLIT[board.splitter_at[p].orient])
            elif t in (Terrain.WALL, Terrain.PILLAR, Terrain.DOOR):
                info = (_STOP, None)
            elif t is Terrain.PLATFORM and p in board.raised_platforms:
                info = (_STOP, None)
            elif t is Terrain.FILTER:
                info = (_FILTER, board.filters[p])
            elif board.can_hold_mirror(p):
                info = (_FREE, None)
            else:
                info = (_PASS, None)
            table[p] = info
    return table


class _Search:
    def __init__(self, base: Board, table, reach: set[Pos], cap: int, rules: Rules, blocking: bool, budget: list[int]):
        self.base = base
        self.table = table
        self.reach = reach
        self.cap = cap
        self.forbid = rules.beam_crossing == "forbidden"
        self.blocking = blocking
        self.budget = budget  # [nodes left]
        self.targets = frozenset(c.id for c in base.crystals if c.role == "target")
        self.layouts: dict[frozenset, dict[Pos, Diag]] = {}
        self.truncated = False

    def run(self) -> None:
        heads = [(e.pos, e.dir, e.colour, e.id) for e in self.base.emitters]
        self._search(heads, {}, {}, set(), set())

    def _search(self, pending, slots, crossed, visited, lit) -> None:
        if self.budget[0] <= 0:
            self.truncated = True
            return
        self.budget[0] -= 1
        table, forbid = self.table, self.forbid
        while pending:
            pos, d, colour, eid = pending[0]
            while True:
                p = (pos[0] + d.dx, pos[1] + d.dy)
                info = table.get(p)
                if info is None:
                    break  # left the grid
                code, data = info
                if code == _STOP or code == _EMITTER:
                    break
                if code == _CRYSTAL:
                    for cr in data:
                        if d in cr.faces:
                            if cr.role == "trap":
                                return  # this branch triggers a trap, whatever else happens
                            if cr.colour is None or cr.colour == colour:
                                lit.add(cr.id)
                    break
                key = (p, d, colour, eid)
                if key in visited:
                    break  # loop
                if forbid and crossed.get(p, eid) != eid:
                    return
                if p in slots:
                    out = reflect(slots[p], d)
                    if out is None:
                        break
                    visited.add(key)
                    crossed.setdefault(p, eid)
                    d, pos = out, p
                    continue
                if code == _MIRROR:
                    out = reflect(data, d)
                    if out is None:
                        break
                    visited.add(key)
                    crossed.setdefault(p, eid)
                    d, pos = out, p
                    continue
                if code == _FREE and p not in crossed and len(slots) < self.cap and p in self.reach:
                    for facing in _HITTING[d]:
                        self._place(pending, slots, crossed, visited, lit, p, key, facing, reflect(facing, d))
                    if self.blocking:
                        self._place(pending, slots, crossed, visited, lit, p, key, _BLOCKING[d], None)
                visited.add(key)
                crossed.setdefault(p, eid)
                if code == _FILTER:
                    colour = data
                elif code == _SPLITTER:
                    pending.append((p, data[d], colour, eid))
                pos = p
            pending.pop(0)
        if self.targets <= lit:
            self.layouts.setdefault(frozenset(slots.items()), dict(slots))

    def _place(self, pending, slots, crossed, visited, lit, p, key, facing, out) -> None:
        slots2 = {**slots, p: facing}
        crossed2 = {**crossed, p: key[3]}
        visited2 = visited | {key}
        rest = pending[1:]
        heads = ([(p, out, key[2], key[3])] if out is not None else []) + rest
        self._search(heads, slots2, crossed2, visited2, set(lit))


# --- turning layouts into goal configs ------------------------------------------------------


def _assignments(slot_cells: list[Pos], mirrors: list[Mirror], feasible):
    """Every injective way to give each slot a real mirror."""
    chosen: list[Mirror] = []
    used: set[str] = set()

    def rec(i):
        if i == len(slot_cells):
            yield list(chosen)
            return
        for m in mirrors:
            if m.id not in used and feasible(m, slot_cells[i]):
                used.add(m.id)
                chosen.append(m)
                yield from rec(i + 1)
                chosen.pop()
                used.discard(m.id)

    yield from rec(0)


def find_goal_configs(board: Board, rules: Rules | None = None, *, max_nodes: int = 200_000) -> list[GoalConfig]:
    """All layouts (found within `max_nodes` search nodes) that solve the room,
    cheapest lower bound first."""
    rules = rules or Rules()
    pool = sorted((m for m in board.mirrors.values() if m.kind in ("movable", "track")), key=lambda m: m.id)
    blocking = rules.allow_blocking_placements
    if blocking is None:
        blocking = bool(board.splitters) or len(board.emitters) > 1
    usable = sorted((p for p in board.plates if p.effects), key=lambda p: p.id)
    subsets: list[tuple] = []
    for size in range(min(rules.max_players_on_plates, len(usable)) + 1):
        subsets.extend(combinations(usable, size))

    budget = [max_nodes]
    found: dict[tuple, GoalConfig] = {}
    for held_plates in subsets:
        held = frozenset(p.id for p in held_plates)
        applied = board.apply_plates(held)
        lifted = applied.without_mirrors(m.id for m in pool)
        pushes = _PushMap(applied, rules.allow_pull)
        dists = {m.id: pushes.distances(m) for m in pool}
        reach = set().union(*(d.keys() for d in dists.values())) if pool else set()
        search = _Search(lifted, _cell_table(lifted), reach, len(pool), rules, blocking, budget)
        search.run()
        for slots in search.layouts.values():
            for cfg in _configs_for_layout(board, rules, held, pool, dists, slots):
                found.setdefault((tuple(sorted((k, v[0], v[1].value) for k, v in cfg.placements.items())), cfg.plates_held), cfg)

    def sort_key(cfg: GoalConfig):
        return (
            cfg.lower_bound_cost,
            tuple(sorted(cfg.plates_held)),
            tuple((k, v[0][1], v[0][0], v[1].value) for k, v in sorted(cfg.placements.items())),
        )

    return sorted(found.values(), key=sort_key)


def _configs_for_layout(board, rules, held, pool, dists, slots: dict[Pos, Diag]) -> list[GoalConfig]:
    slot_cells = sorted(slots, key=lambda p: (p[1], p[0]))
    # The layout alone (leftover mirrors removed) must win; its beam says which cells are off limits.
    stand_ins = [Mirror(f"slot{i}", p, slots[p]) for i, p in enumerate(slot_cells)]
    bare = replace(board.without_mirrors(m.id for m in pool), mirrors={**{m.id: m for m in board.mirrors.values() if m.kind in ("static", "reflective_wall")}, **{s.id: s for s in stand_ins}})
    if not is_solved(bare, rules, held):
        return []
    off_limits = set(trace(bare.apply_plates(held)).cells) | set(slot_cells)

    out: list[GoalConfig] = []
    verified: dict[frozenset, bool] = {}
    for chosen in _assignments(slot_cells, pool, lambda m, cell: cell in dists[m.id]):
        placements = {m.id: (cell, slots[cell]) for m, cell in zip(chosen, slot_cells)}
        cost = sum(dists[m.id][cell] + _rotation_steps(m.facing, slots[cell]) for m, cell in zip(chosen, slot_cells))
        chosen_ids = {m.id for m in chosen}
        left = [m for m in pool if m.id not in chosen_ids]
        taken = set(slot_cells) | {m.pos for m in left if m.pos not in off_limits}
        ok = True
        for m in left:
            if m.pos not in off_limits:
                placements[m.id] = (m.pos, m.facing)
                continue
            # In the way of the beam (or on a slot): park it on the nearest cell off the beam.
            spot = next(
                (
                    cell
                    for cell, dist in sorted(dists[m.id].items(), key=lambda kv: (kv[1], kv[0][1], kv[0][0]))
                    if dist > 0 and cell not in off_limits and cell not in taken
                ),
                None,
            )
            if spot is None:
                ok = False
                break
            taken.add(spot)
            placements[m.id] = (spot, m.facing)
            cost += dists[m.id][spot]
        if not ok:
            continue
        key = frozenset(placements.values())
        if key not in verified:
            final = board
            for mid, (pos, facing) in placements.items():
                final = final.with_mirror(mid, pos=pos, facing=facing)
            verified[key] = is_solved(final, rules, held)
        if verified[key]:
            out.append(GoalConfig(placements, held, cost))
    return out
