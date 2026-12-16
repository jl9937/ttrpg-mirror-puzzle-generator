"""Rule flags (PLAN.md section 2 and the [rules] table of the config)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Rules:
    allow_pull: bool = False
    mirrors_press_plates: bool = False
    beam_crossing: Literal["allowed", "forbidden"] = "allowed"
    diagonal_walls_reflect: bool = False
    max_players_on_plates: int = 1
    # None = decide from the board: True when it has splitters or several emitters.
    allow_blocking_placements: bool | None = None
