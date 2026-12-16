"""A finished puzzle: the starting room plus its cheapest plan, in a safe order."""

from __future__ import annotations

from dataclasses import dataclass, field

from mirrorgen.board import Board
from mirrorgen.geometry import Pos
from mirrorgen.plancheck import check_plan
from mirrorgen.pushing import Action, Found, cheapest_plan
from mirrorgen.rules import Rules
from mirrorgen.safety import SafetyReport, safest_order
from mirrorgen.solver import GoalConfig


class NotSolvable(Exception):
    """No plan was found for this room (or the search ran out of nodes)."""


@dataclass(frozen=True)
class Puzzle:
    name: str
    board: Board  # the starting room
    goal: GoalConfig | None
    plan: tuple[Action, ...]  # cheapest plan, in the safest order
    rules: Rules = field(default_factory=Rules)
    seed: int | None = None
    proven_cheapest: bool = True
    party_size: int = 4  # for the combat rounds estimate
    speed: int = 6  # squares a turn

    @property
    def cost(self) -> int:
        return len(self.plan)

    @property
    def pushes(self) -> int:
        return sum(a.kind != "rotate" for a in self.plan)

    @property
    def plates_held(self) -> frozenset[str]:
        return self.goal.plates_held if self.goal else frozenset()

    def final_board(self) -> Board:
        """The solved room (held plates applied). Raises PlanError if the plan is illegal."""
        return check_plan(self.board, list(self.plan), self.goal, self.rules)

    def rounds(self, party_size: int | None = None, speed: int | None = None):
        """Combat rounds for the party to carry out the plan (see rounds.py)."""
        from mirrorgen.rounds import combat_rounds

        return combat_rounds(self.board, list(self.plan), party_size or self.party_size, speed or self.speed, self.plates_held)

    def safety(self) -> SafetyReport:
        return safest_order(self.board, list(self.plan), self.rules, self.plates_held)

    def moved_mirrors(self) -> dict[str, Pos]:
        """Start cell of every mirror that ends in a different cell."""
        final = self.final_board()
        return {mid: m.pos for mid, m in sorted(self.board.mirrors.items()) if final.mirrors[mid].pos != m.pos}


def make_puzzle(board: Board, rules: Rules | None = None, *, name: str, seed: int | None = None,
                max_nodes: int = 200_000, goal_max_nodes: int = 200_000, max_layouts: int | None = None, max_unknown: int | None = None) -> Puzzle:
    """Solve `board` and wrap it as a Puzzle with the cheapest plan in its safest order."""
    rules = rules or Rules()
    res = cheapest_plan(board, rules, max_nodes=max_nodes, goal_max_nodes=goal_max_nodes, max_layouts=max_layouts, max_unknown=max_unknown)
    if not isinstance(res, Found):
        raise NotSolvable(getattr(res, "reason", "no plan exists"))
    report = safest_order(board, res.plan, rules, res.goal.plates_held)
    return Puzzle(name, board, res.goal, tuple(report.order), rules, seed, res.proven_cheapest)
