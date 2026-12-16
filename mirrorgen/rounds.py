"""How many combat rounds a party needs to carry out a plan (PLAN.md section 2, combat pacing).

On its turn a PC gets one free mirror interaction: move with one mirror, or turn one
mirror to any facing. Walking and pushing share the turn's movement: walking costs 1
square, each push costs 2 (half speed). A PC holding a pressure plate does nothing else.

The party starts on the entry square. PCs take different mirrors and work at the same
time; a PC who finishes a mirror walks on to the next unclaimed one. This assumes the
party knows the answer and ignores waiting for the safe order, so it is a floor, not a
promise.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from mirrorgen.board import Board
from mirrorgen.geometry import Pos
from mirrorgen.pushing import Action
from mirrorgen.safety import _apply

SPEED = 6  # squares a turn (30 ft)
WALK = 1  # movement per square walked
PUSH = 2  # movement per square pushed (half speed)
PARTY_SIZE = 4


@dataclass(frozen=True)
class RoundsEstimate:
    rounds: int
    party_size: int
    speed: int
    turns: dict[str, int]  # PC turns spent on each mirror, walking to it included
    assignments: tuple[tuple[str, ...], ...]  # the mirrors each working PC handles, in order
    plate_holders: int


def _distance(board: Board, start: Pos, goal: Pos) -> int | None:
    """Squares to walk from start to goal; mirrors block (and may hold a plate that opens a door)."""
    if start == goal:
        return 0
    board = board.live()
    blocked = {m.pos for m in board.mirrors.values()}
    seen, todo = {start}, deque([(start, 0)])
    while todo:
        (x, y), d = todo.popleft()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q in seen or q in blocked or not board.is_walkable(q):
                continue
            if q == goal:
                return d + 1
            seen.add(q)
            todo.append((q, d + 1))
    return None


class _PC:
    def __init__(self, pos: Pos, speed: int):
        self.pos, self.speed = pos, speed
        self.turn = 0  # turns begun
        self.budget = 0  # movement left this turn
        self.used: tuple[str, str] | None = ("", "")  # this turn's interaction: (mirror, "move" | "rotate")

    def new_turn(self) -> None:
        self.turn += 1
        self.budget = self.speed
        self.used = None

    def act(self, board: Board, action: Action, after: Pos) -> None:
        d = _distance(board, self.pos, action.pusher_from)
        if d is None:
            raise ValueError(f"no way to walk to {action.pusher_from} for {action.kind} {action.mirror_id}")
        key = (action.mirror_id, "rotate" if action.kind == "rotate" else "move")
        cost = 0 if key[1] == "rotate" else PUSH
        while True:
            if self.used is not None and self.used != key:  # this turn's interaction went elsewhere
                d -= min(d, self.budget // WALK)
                self.new_turn()
                continue
            if d * WALK + cost <= self.budget:
                self.budget -= d * WALK + cost
                self.used = key
                break
            d -= min(d, self.budget // WALK)
            self.new_turn()
        self.pos = after


def combat_rounds(board: Board, plan: list[Action], party_size: int = PARTY_SIZE, speed: int = SPEED,
                  plates_held: frozenset[str] = frozenset()) -> RoundsEstimate:
    workers = party_size - len(plates_held)
    if plan and workers < 1:
        raise ValueError(f"a party of {party_size} has nobody left to move mirrors after standing on {len(plates_held)} plate(s)")
    current = board.apply_plates(plates_held)
    # the board before each action, and where the PC stands after it
    steps: dict[str, list[tuple[Board, Action, Pos]]] = {}
    pusher = current.entry
    for a in plan:
        before = current
        current, pusher = _apply(current, a, pusher)
        steps.setdefault(a.mirror_id, []).append((before, a, pusher))

    pcs = [_PC(board.entry, speed) for _ in range(max(workers, 0))]
    jobs: list[list[str]] = [[] for _ in pcs]
    turns: dict[str, int] = {}
    for mid, acts in steps.items():  # mirrors in the order the plan first touches them
        i = min(range(len(pcs)), key=lambda k: (pcs[k].turn, k))
        pc = pcs[i]
        begun = pc.turn
        for before, a, after in acts:
            pc.act(before, a, after)
        turns[mid] = pc.turn - begun
        jobs[i].append(mid)

    rounds = max((pc.turn for pc in pcs), default=0)
    start = board.apply_plates(plates_held)
    for pl in board.plates:  # plate holders must get there too
        if pl.id in plates_held:
            d = _distance(start, board.entry, pl.pos)
            rounds = max(rounds, math.ceil((d or 0) * WALK / speed) or 1)
    return RoundsEstimate(rounds, party_size, speed, turns, tuple(tuple(j) for j in jobs if j), len(plates_held))
