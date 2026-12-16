"""Directions, diagonals and cell labels (PLAN.md section 2.1)."""

from __future__ import annotations

import re
from enum import Enum

Pos = tuple[int, int]


class Dir(Enum):
    N = (0, -1)
    E = (1, 0)
    S = (0, 1)
    W = (-1, 0)

    # Plain attributes and the built-in identity hash: Enum's own property lookups and
    # name-based hash are slow, and the solver uses directions millions of times.
    # Enum equality is identity, so this hash agrees with it.
    __hash__ = object.__hash__

    def __init__(self, dx: int, dy: int) -> None:
        self.dx = dx
        self.dy = dy

    @property
    def reverse(self) -> Dir:
        return _REVERSE[self]

    @property
    def cw(self) -> Dir:
        return _DIR_CW[self]

    @property
    def ccw(self) -> Dir:
        return _DIR_CW[self].reverse

    def step(self, pos: Pos) -> Pos:
        return (pos[0] + self.value[0], pos[1] + self.value[1])


_REVERSE = {Dir.N: Dir.S, Dir.S: Dir.N, Dir.E: Dir.W, Dir.W: Dir.E}
_DIR_CW = {Dir.N: Dir.E, Dir.E: Dir.S, Dir.S: Dir.W, Dir.W: Dir.N}


class Diag(Enum):
    NE = "NE"
    NW = "NW"
    SE = "SE"
    SW = "SW"

    __hash__ = object.__hash__  # fast identity hash, as for Dir

    @property
    def components(self) -> frozenset[Dir]:
        return _COMPONENTS[self]

    @property
    def cw(self) -> Diag:
        return _DIAG_CW[self]

    @property
    def ccw(self) -> Diag:
        return _DIAG_CCW[self]


_COMPONENTS = {
    Diag.NE: frozenset({Dir.N, Dir.E}),
    Diag.NW: frozenset({Dir.N, Dir.W}),
    Diag.SE: frozenset({Dir.S, Dir.E}),
    Diag.SW: frozenset({Dir.S, Dir.W}),
}
_DIAG_CW = {Diag.NE: Diag.SE, Diag.SE: Diag.SW, Diag.SW: Diag.NW, Diag.NW: Diag.NE}
_DIAG_CCW = {v: k for k, v in _DIAG_CW.items()}

_LABEL_RE = re.compile(r"^([A-Za-z]+)([1-9][0-9]*)$")


def label_to_pos(label: str) -> Pos:
    """`A1` -> (0, 0), `AA1` -> (26, 0). Raises ValueError on a malformed label."""
    m = _LABEL_RE.match(label)
    if not m:
        raise ValueError(f"bad cell label {label!r}: expected column letters then a row number from 1")
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return (col - 1, int(m.group(2)) - 1)


def pos_to_label(pos: Pos) -> str:
    x, y = pos
    n = x + 1
    letters = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return f"{letters}{y + 1}"
