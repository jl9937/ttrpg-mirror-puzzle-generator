"""Safety of a push plan, step by step (PLAN.md section 6.3).

The beam never switches off, so every action changes where it goes. `replay` traces
the beam after each action. `safest_order` tries other orders of the same moves
(each mirror's moves kept together, its rotations before or after its pushes) and
picks the one that sets off the fewest traps, then leaves the pusher in the beam
least often. It never changes the end layout.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field, replace

from mirrorgen.beam import BeamResult, trace
from mirrorgen.board import Board
from mirrorgen.geometry import Dir, Pos, pos_to_label
from mirrorgen.plancheck import PlanError, check_plan
from mirrorgen.pushing import Action
from mirrorgen.rules import Rules

MAX_CANDIDATES = 2000


@dataclass(frozen=True)
class StepReport:
    step: int  # 1-based
    action: Action
    board: Board  # layout after the action (held plates applied)
    beam: BeamResult
    traps: tuple[str, ...]  # trap crystal ids set off
    trap_cells: tuple[Pos, ...]
    lit: tuple[str, ...]  # target ids lit
    pusher: Pos  # where the pusher stands after the action
    pusher_in_beam: bool
    plates_in_beam: tuple[str, ...]  # held plates the beam crosses


@dataclass
class SafetyReport:
    order: list[Action]
    steps: list[StepReport]
    start: BeamResult  # before anyone does anything (no plates held)
    final: BeamResult  # after the last action, plates held
    trap_steps: int
    beam_steps: int
    warnings: list[str] = field(default_factory=list)  # about the chosen order
    dangers: list[str] = field(default_factory=list)  # about other orders


def describe(action: Action) -> str:
    where = pos_to_label(action.pusher_from)
    if action.kind == "rotate":
        turn = "clockwise" if action.dir_or_turn == "cw" else "anticlockwise"
        return f"rotate {action.mirror_id} {turn} from {where}"
    return f"{action.kind} {action.mirror_id} {action.dir_or_turn.name} from {where}"


def _apply(board: Board, action: Action, pusher: Pos) -> tuple[Board, Pos]:
    m = board.mirrors[action.mirror_id]
    if action.kind == "rotate":
        facing = m.facing.cw if action.dir_or_turn == "cw" else m.facing.ccw
        return board.with_mirror(m.id, facing=facing), action.pusher_from
    d: Dir = action.dir_or_turn
    if action.kind == "push":
        return board.with_mirror(m.id, pos=(m.pos[0] + d.dx, m.pos[1] + d.dy)), m.pos
    # pull: the pusher steps back and the mirror follows into the pusher's cell
    stand = action.pusher_from
    return board.with_mirror(m.id, pos=stand), (stand[0] + d.dx, stand[1] + d.dy)


def _report(step: int, action: Action, board: Board, pusher: Pos, held: frozenset[str]) -> StepReport:
    beam = trace(board)
    crystal = {c.id: c for c in board.crystals}
    traps = tuple(sorted(beam.triggered))
    plate_cells = {p.id: p.pos for p in board.plates if p.id in held}
    return StepReport(
        step=step,
        action=action,
        board=board,
        beam=beam,
        traps=traps,
        trap_cells=tuple(crystal[t].pos for t in traps),
        lit=tuple(sorted(beam.lit)),
        pusher=pusher,
        pusher_in_beam=pusher in beam.cells,
        plates_in_beam=tuple(sorted(pid for pid, pos in plate_cells.items() if pos in beam.cells)),
    )


def replay(board: Board, plan: list[Action], rules: Rules | None = None, plates_held: frozenset[str] = frozenset()) -> list[StepReport]:
    """Trace the beam after every action. Assumes the plan is legal (see `check_plan`)."""
    current = board.apply_plates(plates_held)
    pusher = current.entry
    out = []
    for step, action in enumerate(plan, 1):
        current, pusher = _apply(current, action, pusher)
        out.append(_report(step, action, current, pusher, plates_held))
    return out


# --- choosing an order ------------------------------------------------------------------


def _free(board: Board, p: Pos) -> bool:
    return board.is_walkable(p) and p not in board.mirror_at


def _reach(board: Board, start: Pos) -> set[Pos]:
    board = board.live()
    if not _free(board, start):
        return set()
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q not in seen and _free(board, q):
                seen.add(q)
                todo.append(q)
    return seen


def _resolve(board: Board, actions: list[Action], rules: Rules) -> list[Action] | None:
    """Fill in where to stand for each rotation (pusher_from None) and check the order
    is legal. Returns None if some action can't be made at that point."""
    start = board
    out = []
    pusher = board.entry
    for a in actions:
        if a.kind == "rotate" and a.pusher_from is None:
            m = board.mirrors[a.mirror_id]
            region = _reach(board, pusher)
            x, y = m.pos
            spots = sorted((q for q in ((x, y - 1), (x + 1, y), (x, y + 1), (x - 1, y)) if q in region), key=lambda q: (q[1], q[0]))
            if not spots:
                return None
            a = replace(a, pusher_from=spots[0])
        out.append(a)
        board, pusher = _apply(board, a, pusher)
    try:
        check_plan(start, out, None, rules)  # independent legality check
    except PlanError:
        return None
    return out


def _candidates(plan: list[Action]):
    """The plan itself, then each order of mirror groups with rotations first or last."""
    yield plan
    groups: dict[str, list[Action]] = {}
    for a in plan:
        groups.setdefault(a.mirror_id, []).append(a)
    variants = {}
    for mid, acts in groups.items():
        moves = [a for a in acts if a.kind != "rotate"]
        turns = [replace(a, pusher_from=None) for a in acts if a.kind == "rotate"]
        options = [turns + moves]
        if turns and moves:
            options.append(moves + turns)
        variants[mid] = options
    count = 0
    for perm in itertools.permutations(sorted(groups)):
        for choice in itertools.product(*(variants[mid] for mid in perm)):
            count += 1
            if count > MAX_CANDIDATES:
                return
            yield [a for part in choice for a in part]


def _score(steps: list[StepReport]) -> tuple[int, int, int]:
    return (
        sum(bool(s.traps) for s in steps),
        sum(s.pusher_in_beam for s in steps),
        sum(bool(s.plates_in_beam) for s in steps),
    )


def _trap_labels(s: StepReport) -> str:
    return ", ".join(pos_to_label(p) for p in s.trap_cells)


def safest_order(board: Board, plan: list[Action], rules: Rules | None = None, plates_held: frozenset[str] = frozenset()) -> SafetyReport:
    rules = rules or Rules()
    applied = board.apply_plates(plates_held)
    tried: list[tuple[tuple, int, list[Action], list[StepReport]]] = []
    seen: set[tuple] = set()
    for index, cand in enumerate(_candidates(plan)):
        resolved = cand if index == 0 else _resolve(applied, cand, rules)
        if resolved is None:
            continue
        key = tuple(resolved)
        if key in seen:
            continue
        seen.add(key)
        steps = replay(board, resolved, rules, plates_held)
        tried.append((_score(steps), index, resolved, steps))
    score, _, order, steps = min(tried, key=lambda t: (t[0], t[1]))

    start = trace(board)
    final = steps[-1].beam if steps else trace(applied)
    report = SafetyReport(order, steps, start, final, trap_steps=score[0], beam_steps=score[1])

    for s in steps:
        if s.traps:
            report.warnings.append(f"Step {s.step} ({describe(s.action)}): the beam hits the trap at {_trap_labels(s)}.")
    for s in steps:
        if s.pusher_in_beam:
            report.warnings.append(f"Step {s.step} ({describe(s.action)}): the pusher stands in the beam at {pos_to_label(s.pusher)} and takes beam damage.")
    plate_pos = {p.id: p.pos for p in board.plates}
    burned = sorted({pid for s in steps for pid in s.plates_in_beam})
    if not steps:
        burned = sorted(pid for pid in plates_held if plate_pos.get(pid) in final.cells)
    for pid in burned:
        report.warnings.append(f"The beam crosses the pressure plate at {pos_to_label(plate_pos[pid])}: the player holding it takes beam damage.")

    group_order = list(dict.fromkeys(a.mirror_id for a in order))
    said: set[tuple] = set()  # (mirror moved too early, traps): one message each
    for sc, _, other, other_steps in sorted(tried, key=lambda t: (t[0], t[1])):
        if not sc[0] or other == order:
            continue
        first = next(s for s in other_steps if s.traps)
        x = first.action.mirror_id
        if (x, first.traps) in said:
            continue
        said.add((x, first.traps))
        unfinished = {s.action.mirror_id for s in other_steps[first.step :]}  # still has moves to make
        before_x = group_order[: group_order.index(x)] if x in group_order else []
        waiting = [y for y in before_x if y in unfinished]
        if waiting:
            msg = f"If {x} is moved before {' and '.join(waiting)} {'is' if len(waiting) == 1 else 'are'} in place, the beam hits the trap at {_trap_labels(first)}."
        else:
            # name the moves, not a step number: the number would be from this other order, not the listed one
            done = [describe(s.action) for s in other_steps[: first.step - 1]]
            when = "first" if not done else "straight after " + "; ".join(done[-2:]) + (" (and earlier moves)" if len(done) > 2 else "")
            act = describe(first.action)
            msg = f"{act[0].upper() + act[1:]} {when} sets off the trap at {_trap_labels(first)}."
        if msg not in report.dangers:
            report.dangers.append(msg)
        if len(report.dangers) >= 5:
            break
    return report
