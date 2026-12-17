"""Independent replay checker for push plans.

Deliberately naive and separate from the A* in `pushing.py`: it applies each action
to a plain Board, walks the pusher with its own flood fill, and checks every rule of
PLAN.md section 2.6. Tests use it to confirm that planner output is legal.
"""

from __future__ import annotations

from mirrorgen.board import Board
from mirrorgen.geometry import Dir, Pos
from mirrorgen.rules import Rules


class PlanError(AssertionError):
    """The plan breaks a rule, or does not end on the goal."""


def _walkable_free(board: Board, p: Pos) -> bool:
    return board.is_walkable(p) and p not in board.mirror_at


def _can_walk(board: Board, a: Pos, b: Pos) -> bool:
    board = board.live()  # a mirror on a plate may have opened a door
    if not (_walkable_free(board, a) and _walkable_free(board, b)):
        return False
    seen, todo = {a}, [a]
    while todo:
        x, y = todo.pop()
        if (x, y) == b:
            return True
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            q = (x + dx, y + dy)
            if q not in seen and _walkable_free(board, q):
                seen.add(q)
                todo.append(q)
    return False


def check_plan(board: Board, plan, goal=None, rules: Rules | None = None) -> Board:
    """Replay `plan` from `board`. Returns the final board; raises PlanError on any
    illegal move or, if `goal` is given, if the end layout is not exactly the goal."""
    rules = rules or Rules()
    if goal is not None:
        board = board.apply_plates(goal.plates_held)
    pusher = board.entry
    for step, act in enumerate(plan, 1):
        where = f"step {step} ({act.kind} {act.mirror_id})"
        mirror = board.mirrors.get(act.mirror_id)
        if mirror is None or mirror.kind not in ("movable", "track", "pivot"):
            raise PlanError(f"{where}: not a movable mirror")
        if mirror.id in board.fallen_mirrors:
            raise PlanError(f"{where}: {mirror.id} fell into the pit at {mirror.pos} and is lost")
        if not _can_walk(board, pusher, act.pusher_from):
            raise PlanError(f"{where}: pusher cannot reach {act.pusher_from}")
        pusher = act.pusher_from
        if act.kind == "rotate":
            if not mirror.turnable:
                raise PlanError(f"{where}: {mirror.id} can't be turned")
            if act.dir_or_turn not in ("cw", "ccw"):
                raise PlanError(f"{where}: bad turn {act.dir_or_turn!r}")
            if abs(mirror.pos[0] - pusher[0]) + abs(mirror.pos[1] - pusher[1]) != 1:
                raise PlanError(f"{where}: pusher is not next to the mirror")
            facing = mirror.facing.cw if act.dir_or_turn == "cw" else mirror.facing.ccw
            board = board.with_mirror(mirror.id, facing=facing)
            continue
        if mirror.kind == "pivot":
            raise PlanError(f"{where}: {mirror.id} turns in place and can't be moved")
        d = act.dir_or_turn
        if not isinstance(d, Dir):
            raise PlanError(f"{where}: bad direction {d!r}")
        if act.kind == "push":
            if (pusher[0] + d.dx, pusher[1] + d.dy) != mirror.pos:
                raise PlanError(f"{where}: pusher is not behind the mirror")
            dest = (mirror.pos[0] + d.dx, mirror.pos[1] + d.dy)
            new_pusher = mirror.pos
        elif act.kind == "pull":
            if not rules.allow_pull:
                raise PlanError(f"{where}: pulling is not allowed")
            if (pusher[0] - d.dx, pusher[1] - d.dy) != mirror.pos:
                raise PlanError(f"{where}: pusher is not in front of the mirror")
            dest = pusher
            new_pusher = (pusher[0] + d.dx, pusher[1] + d.dy)
            if not _walkable_free(board.live(), new_pusher):
                raise PlanError(f"{where}: pusher has nowhere to step back to")
        else:
            raise PlanError(f"{where}: unknown action kind")
        if not board.can_take_mirror(dest) or dest in {m.pos for m in board.mirrors.values()}:
            raise PlanError(f"{where}: mirror cannot go to {dest}")
        if mirror.track is not None and dest not in mirror.track:
            raise PlanError(f"{where}: leaves its track")
        board = board.with_mirror(mirror.id, pos=dest)
        pusher = new_pusher
    if goal is not None:
        for mid, (pos, facing) in goal.placements.items():
            m = board.mirrors[mid]
            if (m.pos, m.facing) != (pos, facing):
                raise PlanError(f"{mid} ends at {m.pos} {m.facing.name}, goal is {pos} {facing.name}")
    return board
