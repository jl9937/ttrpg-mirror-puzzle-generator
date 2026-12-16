import time
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mirrorgen.beam import BeamResult, is_solved, reflect, trace
from mirrorgen.board import Board, Emitter, parse_ascii
from mirrorgen.geometry import Diag, Dir, label_to_pos, pos_to_label
from mirrorgen.rules import Rules
from tests.fixtures.hall import HALL_MAP, HALL_PDF_SOLUTION, HALL_PIECES

c = label_to_pos


def cells_of(result: BeamResult) -> set[str]:
    return {pos_to_label(p) for p in result.cells}


def board_of(text, pieces=None):
    return parse_ascii(text, pieces)


# ---- reflection table -------------------------------------------------------

N, E, S, W = Dir.N, Dir.E, Dir.S, Dir.W
TABLE = {
    Diag.NE: {N: None, E: None, S: E, W: N},
    Diag.NW: {N: None, E: N, S: W, W: None},
    Diag.SE: {N: E, E: None, S: None, W: S},
    Diag.SW: {N: W, E: S, S: None, W: None},
}


@pytest.mark.parametrize(
    "facing, travel, expected",
    [(f, t, out) for f, row in TABLE.items() for t, out in row.items()],
    ids=lambda v: v.name if hasattr(v, "name") else str(v),
)
def test_reflect_table(facing, travel, expected):
    assert reflect(facing, travel) is expected


# ---- what stops or passes the beam ---------------------------------------------


@pytest.mark.parametrize(
    "text, pieces, reason, expected_cells",
    [
        ("@>..#", None, "wall", {"C1", "D1"}),
        ("@>..o", None, "pillar", {"C1", "D1"}),
        ("@>.%", {"doors": {"d": ["D1"]}}, "door", {"C1"}),
        ("@>.&.", {"D1": {"platform": "raised"}}, "platform", {"C1"}),
        ("@>.A.", {"A": {"facing": "NE"}}, "mirror_back", {"C1"}),
    ],
)
def test_beam_is_absorbed(text, pieces, reason, expected_cells):
    result = trace(board_of(text, pieces))
    assert cells_of(result) == expected_cells
    (end,) = result.ends
    assert end[1] == reason
    assert result.lit == {} and result.triggered == set()


def test_open_door_still_absorbs():
    board = board_of("@>.%", {"doors": {"d": ["D1"]}})
    board = replace(board, open_doors=frozenset({"d"}))
    assert trace(board).ends[0][1] == "door"


@pytest.mark.parametrize(
    "text, pieces",
    [
        ("@>_..#", None),  # pit
        ("@>=..#", None),  # glass
        ("@>+..#", None),  # plate
        ("@>&..#", None),  # lowered platform
        ("@>..#", {"enemies": [{"pos": "C1", "kind": "ghoul"}]}),  # enemy
    ],
)
def test_beam_passes_through(text, pieces):
    result = trace(board_of(text, pieces))
    assert result.ends[0][1] == "wall"
    assert "C1" in cells_of(result)
    assert "D1" in cells_of(result)


def test_beam_never_presses_a_plate():
    text = "\n".join(["@....", ">+a..", "..*.."])
    pieces = {
        "a": {"facing": "SE"},
        "B2": {"plate": [{"rotate_mirror": "a"}]},
        "C3": {"crystals": [{"role": "target", "faces": "S"}]},
    }
    board = board_of(text, pieces)
    unheld = trace(board)
    assert "B2" in cells_of(unheld) and unheld.lit == {}  # beam crosses the plate, nothing rotates
    assert not is_solved(board)
    held = board.apply_plates(frozenset({"B2"}))
    assert held.mirrors["a"].facing is Diag.SW
    assert trace(held).lit == {"C3": "green"}
    assert is_solved(board, plates_held=frozenset({"B2"}))


def test_filter_replaces_colour_and_last_filter_wins():
    pieces = {"C1": {"filter": "red"}, "D1": {"filter": "blue"}}
    result = trace(board_of("@>$$..#", pieces))
    assert result.cells[c("C1")] == {("B1", "red")}
    assert result.cells[c("D1")] == {("B1", "blue")}
    assert result.cells[c("E1")] == {("B1", "blue")}
    assert result.cells[c("F1")] == {("B1", "blue")}


# ---- crystals -------------------------------------------------------------------


def test_target_lit_from_accepted_side():
    board = board_of("@>.*", {"D1": {"crystals": [{"role": "target", "faces": "E"}]}})
    result = trace(board)
    assert result.lit == {"D1": "green"}
    assert result.ends == [(c("D1"), "crystal")]
    assert is_solved(board)


def test_target_hit_from_other_side_is_absorbed():
    board = board_of("*.<@", {"A1": {"crystals": [{"role": "target", "faces": "E"}]}})
    result = trace(board)
    assert result.lit == {} and result.triggered == set() and result.wrong_colour == set()
    assert result.ends == [(c("A1"), "crystal")]
    assert not is_solved(board)


def test_target_wrong_colour():
    board = board_of("@>.*", {"D1": {"crystals": [{"role": "target", "faces": "E", "colour": "red"}]}})
    result = trace(board)
    assert result.lit == {}
    assert result.wrong_colour == {"D1"}
    assert not is_solved(board)


def test_target_right_colour_after_filter():
    pieces = {
        "C1": {"filter": "red"},
        "E1": {"crystals": [{"role": "target", "faces": "E", "colour": "red"}]},
    }
    board = board_of("@>$.*", pieces)
    assert trace(board).lit == {"E1": "red"}


def test_two_crystals_in_one_cell_from_the_west_lights_target():
    board = board_of("@>.*", {"D1": {"crystals": [{"role": "target", "faces": "E"}, {"role": "trap", "faces": "W"}]}})
    result = trace(board)
    assert list(result.lit) == ["D1/0"]
    assert result.triggered == set()


def test_two_crystals_in_one_cell_from_the_east_triggers_trap():
    board = board_of("*.<@", {"A1": {"crystals": [{"role": "target", "faces": "E"}, {"role": "trap", "faces": "W"}]}})
    result = trace(board)
    assert result.triggered == {"A1/1"}
    assert result.lit == {}
    assert not is_solved(board)


@pytest.mark.parametrize("travel", list(Dir), ids=lambda d: d.name)
def test_bang_trap_triggers_from_every_side(travel):
    grid = [["."] * 5 for _ in range(5)]
    grid[0][0] = "@"
    grid[2][2] = "!"
    ex, ey = 2 - 2 * travel.dx, 2 - 2 * travel.dy
    grid[ey][ex] = {N: "^", E: ">", S: "v", W: "<"}[travel]
    result = trace(board_of("\n".join("".join(r) for r in grid)))
    assert result.triggered == {"C3"}
    assert not is_solved(board_of("\n".join("".join(r) for r in grid)))


# ---- emitters ---------------------------------------------------------------------


def test_emitter_facing_a_wall_gives_zero_length_beam():
    result = trace(board_of("@>#"))
    assert result.cells == {}
    assert result.ends == [(c("C1"), "wall")]
    assert result.segments == []


def test_beam_leaving_the_grid_ends_with_edge():
    result = trace(board_of("@>.."))
    assert cells_of(result) == {"C1", "D1"}
    assert result.ends == [(c("D1"), "edge")]
    assert trace(board_of("<@")).ends == [(c("A1"), "edge")]


def test_beam_back_into_its_own_emitter_is_absorbed():
    text = "\n".join([".B.C.", ".>.D.", "@...."])
    pieces = {
        "B": {"facing": "SE"},
        "C": {"facing": "SW"},
        "D": {"facing": "NW"},
    }
    result = trace(board_of(text, pieces))
    assert result.ends == [(c("B2"), "emitter")]
    assert not result.looped
    assert cells_of(result) == {"C2", "D2", "D1", "C1", "B1"}


def test_segments_are_straight_runs_sharing_turn_cells():
    board = board_of("@>.A\n....", {"A": {"facing": "SW"}})
    result = trace(board)
    runs = [(pos_to_label(s.start), pos_to_label(s.end), s.dir) for s in result.segments]
    assert runs == [("B1", "D1", Dir.E), ("D1", "D2", Dir.S)]


# ---- splitters ----------------------------------------------------------------------

SPLIT = {
    ("/", E): (E, N), ("/", N): (N, E), ("/", W): (W, S), ("/", S): (S, W),
    ("\\", E): (E, S), ("\\", S): (S, E), ("\\", W): (W, N), ("\\", N): (N, W),
}  # fmt: skip


@pytest.mark.parametrize("orient, travel", list(SPLIT), ids=lambda v: v if isinstance(v, str) else v.name)
def test_splitter_continues_and_reflects(orient, travel):
    grid = [["."] * 5 for _ in range(5)]
    grid[0][0] = "@"
    grid[2][2] = orient
    ex, ey = 2 - 2 * travel.dx, 2 - 2 * travel.dy
    grid[ey][ex] = {N: "^", E: ">", S: "v", W: "<"}[travel]
    result = trace(board_of("\n".join("".join(r) for r in grid)))
    straight, reflected = SPLIT[(orient, travel)]
    other = {d for d in Dir} - {straight, reflected, travel.reverse}
    got = cells_of(result)
    for d in (straight, reflected):
        assert pos_to_label((2 + d.dx, 2 + d.dy)) in got
    assert "C3" in got
    for d in other:
        assert pos_to_label((2 + d.dx, 2 + d.dy)) not in got
    assert len(result.ends) == 2


def splitter_board(with_trap: bool):
    rows = [".....", ".....", ">./.*", ".....", "....."]
    rows[0] = "@...." if not with_trap else "@.!.."
    pieces = {"E3": {"crystals": [{"role": "target", "faces": "E"}]}}
    return board_of("\n".join(rows), pieces)


def test_splitter_one_branch_lights_target_other_hits_trap():
    good = splitter_board(False)
    assert trace(good).lit == {"E3": "green"}
    assert is_solved(good)
    bad = splitter_board(True)
    result = trace(bad)
    assert result.lit == {"E3": "green"} and result.triggered == {"C1"}
    assert not is_solved(bad)


def ring_board():
    rows = [
        "@..v...",
        ".A./.D.",
        ".......",
        ".......",
        ".B...C.",
        ".......",
    ]
    pieces = {
        "A": {"facing": "SE"},
        "B": {"facing": "NE"},
        "C": {"facing": "NW"},
        "D": {"facing": "SW"},
    }
    return board_of("\n".join(rows), pieces)


def test_splitter_feeding_a_ring_of_mirrors_terminates_as_looped():
    board = ring_board()
    start = time.perf_counter()
    result = trace(board)
    assert time.perf_counter() - start < 0.1
    assert result.looped
    assert result.crossings == set()  # one emitter crossing itself is not a crossing


# ---- crossings ------------------------------------------------------------------------


def crossing_board(target=False):
    rows = ["@..v.", ".....", ">....", "....."]
    pieces = None
    if target:
        rows[2] = ">...*"
        pieces = {"E3": {"crystals": [{"role": "target", "faces": "E"}]}}
    return board_of("\n".join(rows), pieces)


def test_two_emitters_crossing_is_detected():
    result = trace(crossing_board())
    assert result.crossings == {c("D3")}
    assert result.cells[c("D3")] == {("A3", "green"), ("D1", "green")}


def test_forbidden_crossing_means_not_solved():
    board = crossing_board(target=True)
    assert is_solved(board, Rules(beam_crossing="allowed"))
    assert not is_solved(board, Rules(beam_crossing="forbidden"))


def test_too_many_players_on_plates_is_not_solved():
    text = "\n".join(["@+++", ">..*"])
    pieces = {"D2": {"crystals": [{"role": "target", "faces": "E"}]}, "B1": {"plate": []}}
    board = board_of(text, pieces)
    held = frozenset({"B1", "C1"})
    assert is_solved(board, Rules(max_players_on_plates=2), held)
    assert not is_solved(board, Rules(), held)


# ---- reflective walls and the Hall ---------------------------------------------------------


def hall(pieces=HALL_PIECES):
    return parse_ascii(HALL_MAP, pieces)


def test_reflective_wall_behaves_like_a_static_mirror():
    static = {**HALL_PIECES, "a": {"facing": "SE", "kind": "static"}, "b": {"facing": "NE", "kind": "static"}}
    assert trace(hall()).cells == trace(hall(static)).cells


def expected_hall_path():
    path = [f"{chr(65 + x)}8" for x in (20, 19, 18)]  # U8 T8 S8
    path += [f"S{r}" for r in range(7, 3, -1)]  # S7..S4
    path += [f"{chr(65 + x)}4" for x in range(17, 8, -1)]  # R4..J4
    path += [f"J{r}" for r in range(5, 13)]  # J5..J12
    path += [f"{chr(65 + x)}12" for x in range(10, 21)]  # K12..U12
    return path


def test_hall_starting_beam_path():
    result = trace(hall())
    assert cells_of(result) == set(expected_hall_path())
    assert result.ends == [(c("V12"), "wall")]
    assert result.lit == {} and result.triggered == set() and not result.looped
    assert not is_solved(hall())


def pdf_solution_board():
    board = hall()
    for mid, (label, facing) in HALL_PDF_SOLUTION.items():
        board = board.with_mirror(mid, pos=c(label), facing=Diag[facing])
    return board


def test_hall_with_pdf_solution_lights_the_target():
    board = pdf_solution_board()
    result = trace(board)
    assert list(result.lit) == ["I8/0"]
    assert result.triggered == set()
    assert is_solved(board)
    for label in ("S8", "S3", "E3", "E8", "H8", "F8"):
        assert label in cells_of(result)


def test_hall_trace_speed():
    board = hall()
    start = time.perf_counter()
    for _ in range(100):
        # a fresh Board each time so cached lookups are counted too
        trace(replace(board))
    assert (time.perf_counter() - start) / 100 < 0.002


# ---- properties ---------------------------------------------------------------------------


@st.composite
def random_boards(draw, mirrors_only=False):
    w = draw(st.integers(3, 7))
    h = draw(st.integers(3, 7))
    cells = ["#", "o", "_", "="] + [".", ".", "."]
    if not mirrors_only:
        cells += ["/", "\\", "$"]
    grid = [[draw(st.sampled_from(cells)) for _ in range(w)] for _ in range(h)]
    free = [(x, y) for y in range(h) for x in range(w)]
    picks = draw(st.permutations(free))
    picks = list(picks)
    ex, ey = picks.pop()
    n_emitters = 1 if mirrors_only else draw(st.integers(1, 2))
    pieces: dict = {}
    grid[ey][ex] = "@"
    for _ in range(n_emitters):
        x, y = picks.pop()
        grid[y][x] = draw(st.sampled_from("^>v<"))
    for i in range(draw(st.integers(0, 4))):
        x, y = picks.pop()
        letter = "ABCD"[i]
        grid[y][x] = letter
        pieces[letter] = {"facing": draw(st.sampled_from(list(Diag))).value}
    for y in range(h):
        for x in range(w):
            if grid[y][x] == "$":
                pieces[pos_to_label((x, y))] = {"filter": draw(st.sampled_from(["red", "blue"]))}
    if mirrors_only:  # wall border so the beam can only end on something solid
        grid = [["#"] * (w + 2)] + [["#", *row, "#"] for row in grid] + [["#"] * (w + 2)]
        pieces = {k if len(k) == 1 else pos_to_label((label_to_pos(k)[0] + 1, label_to_pos(k)[1] + 1)): v for k, v in pieces.items()}
    return parse_ascii("\n".join("".join(r) for r in grid), pieces)


@settings(max_examples=200, deadline=None)
@given(random_boards())
def test_property_trace_terminates(board):
    result = trace(board)  # raises if the step cap is hit
    for pos in result.cells:
        assert board.in_bounds(pos)


@settings(max_examples=200, deadline=None)
@given(random_boards(mirrors_only=True))
def test_property_reverse_beam_retraces_the_same_cells(board):
    result = trace(board)
    if result.looped:
        return
    (end_pos, reason) = result.ends[0]
    if reason not in ("wall", "pillar", "mirror_back"):
        return
    back = Emitter("rev", end_pos, result.end_dirs[0].reverse)
    rev = trace(replace(board, emitters=(*board.emitters, back)))
    rev_cells = {p for p, who in rev.cells.items() if any(eid == "rev" for eid, _ in who)}
    assert rev_cells == set(result.cells)
