"""M6: puzzles, JSON, ASCII and SVG maps, GM notes (PLAN.md section 7)."""

import json
import xml.etree.ElementTree as ET

import pytest

from mirrorgen.board import parse_ascii
from mirrorgen.geometry import label_to_pos
from mirrorgen.gm_notes import gm_notes
from mirrorgen.output import write_puzzle
from mirrorgen.plancheck import check_plan
from mirrorgen.puzzle import NotSolvable, Puzzle, make_puzzle
from mirrorgen.puzzle_io import from_json, to_json
from mirrorgen.render_ascii import ascii_map
from mirrorgen.render_svg import svg_map
from mirrorgen.rules import Rules
from tests.fixtures.hall import HALL_MAP, HALL_PIECES

c = label_to_pos
SVG = "{http://www.w3.org/2000/svg}"


@pytest.fixture(scope="module")
def hall_puzzle() -> Puzzle:
    return make_puzzle(parse_ascii(HALL_MAP, HALL_PIECES), Rules(), name="hall", seed=7)


# ---- Puzzle ------------------------------------------------------------------------------


def test_make_puzzle_stores_a_safe_cheapest_plan(hall_puzzle):
    p = hall_puzzle
    assert p.cost == len(p.plan) <= 12
    assert p.proven_cheapest
    assert p.safety().trap_steps == 0
    check_plan(p.board, list(p.plan), p.goal, p.rules)


def test_puzzle_final_board_lights_the_target(hall_puzzle):
    final = hall_puzzle.final_board()
    assert {mid: final.mirrors[mid].pos for mid in hall_puzzle.goal.placements} == {
        mid: pos for mid, (pos, _) in hall_puzzle.goal.placements.items()
    }
    from mirrorgen.beam import trace

    assert trace(final).lit == {"I8/0": "green"}


def test_make_puzzle_refuses_an_unsolvable_room():
    board = parse_ascii("#####\n#@>o*\n#####", {"E2": {"crystals": [{"role": "target", "faces": "E"}]}})
    with pytest.raises(NotSolvable):
        make_puzzle(board, Rules(), name="x")


def test_moved_mirrors_are_those_whose_cell_changes(hall_puzzle):
    assert hall_puzzle.moved_mirrors() == {"B": c("S4"), "C": c("D7"), "D": c("D9")}


# ---- JSON --------------------------------------------------------------------------------


def test_json_round_trip_gives_the_same_puzzle(hall_puzzle):
    again = from_json(to_json(hall_puzzle))
    assert again.board == hall_puzzle.board
    assert again.plan == hall_puzzle.plan
    assert again.goal == hall_puzzle.goal
    assert (again.name, again.seed, again.rules, again.proven_cheapest) == ("hall", 7, Rules(), True)


def test_json_round_trip_keeps_every_piece_kind():
    from tests.fixtures.sink import SINK_MAP, SINK_PIECES

    board = parse_ascii(SINK_MAP, SINK_PIECES)
    p = Puzzle(name="sink", board=board, goal=None, plan=(), rules=Rules(beam_crossing="forbidden"))
    again = from_json(to_json(p))
    assert again.board == board
    assert again.rules == p.rules


def test_json_uses_cell_labels(hall_puzzle):
    data = json.loads(to_json(hall_puzzle))
    assert data["board"]["entry"] == "N2"
    assert {"id": "A", "pos": "S8", "facing": "NE", "kind": "movable", "track": None, "turnable": True} in data["board"]["mirrors"]


# ---- ASCII -------------------------------------------------------------------------------


def test_ascii_start_map(hall_puzzle, snapshot):
    snapshot("hall_start.txt", ascii_map(hall_puzzle.board))


def test_ascii_solution_map(hall_puzzle, snapshot):
    snapshot("hall_solution.txt", ascii_map(hall_puzzle.final_board()))


def test_ascii_map_has_labels_and_beam(hall_puzzle):
    text = ascii_map(hall_puzzle.board)
    lines = text.splitlines()
    assert lines[0].strip().startswith("ABCDEFGH")
    assert lines[1].startswith("  1 ")
    row8 = lines[8]  # row 8: the beam runs west from the statue to mirror A
    assert row8.endswith("A──<#")


def test_ascii_map_draws_crossings():
    board = parse_ascii("#######\n#@.v..#\n#>....#\n#######", {})
    lines = ascii_map(board).splitlines()
    assert "┼" in lines[3]


# ---- SVG ---------------------------------------------------------------------------------


def groups(svg_text, cls):
    root = ET.fromstring(svg_text)
    return [g for g in root.iter() if cls in (g.get("class") or "").split()]


def test_svg_is_well_formed_and_has_every_piece(hall_puzzle):
    text = svg_map(hall_puzzle.board)
    assert ET.fromstring(text).tag == SVG + "svg"
    assert len(groups(text, "mirror")) == 6  # 4 movable, and the middle wall's 2 fixed ends (mirrored walls dropped 2026-12-18)
    assert len(groups(text, "pillar")) == 6
    assert len(groups(text, "crystal")) == 6  # I8 holds two
    assert len(groups(text, "target")) == 1
    assert len(groups(text, "trap")) == 5
    assert len(groups(text, "emitter")) == 1
    assert len(groups(text, "beam")) == 1


def test_svg_is_deterministic(hall_puzzle):
    assert svg_map(hall_puzzle.board) == svg_map(hall_puzzle.board)


def test_solution_svg_shows_a_ghost_and_arrow_per_moved_mirror(hall_puzzle):
    text = svg_map(hall_puzzle.final_board(), ghosts=hall_puzzle.moved_mirrors(), start=hall_puzzle.board)
    assert len(groups(text, "ghost")) == 3
    assert len(groups(text, "move-arrow")) == 3


def test_svg_mirror_face_is_on_the_facing_side(hall_puzzle):
    # A faces NE at S8: its mirror line runs from the NW corner to the SE corner of the cell.
    text = svg_map(hall_puzzle.board)
    a = next(g for g in groups(text, "mirror") if g.get("data-id") == "A")
    face = next(e for e in a.iter() if "face" in (e.get("class") or ""))
    ox, oy = float(face.get("x1")), float(face.get("y1"))
    ex, ey = float(face.get("x2")), float(face.get("y2"))
    assert ex - ox == ey - oy > 0  # a NW -> SE diagonal
    b = next(g for g in groups(text, "mirror") if g.get("data-id") == "B")  # B faces SW: NW -> SE as well
    bf = next(e for e in b.iter() if "face" in (e.get("class") or ""))
    assert float(bf.get("x2")) - float(bf.get("x1")) == float(bf.get("y2")) - float(bf.get("y1")) > 0
    c_ = next(g for g in groups(text, "mirror") if g.get("data-id") == "C")  # C faces NW: NE -> SW
    cf = next(e for e in c_.iter() if "face" in (e.get("class") or ""))
    assert float(cf.get("x2")) - float(cf.get("x1")) == -(float(cf.get("y2")) - float(cf.get("y1")))


# ---- GM notes ----------------------------------------------------------------------------


def test_gm_notes_list_every_move_with_labels(hall_puzzle):
    notes = gm_notes(hall_puzzle)
    assert "S5" in notes  # B is pushed north from S5
    assert "Mirror B" in notes and "Mirror C" in notes and "Mirror D" in notes
    for word in ("push", "rotate"):
        assert word in notes.lower()


def test_gm_notes_warn_and_estimate_rounds(hall_puzzle):
    notes = gm_notes(hall_puzzle)
    rounds = hall_puzzle.rounds().rounds  # combat pacing as ruled in PLAN.md section 2
    assert f"need about {rounds} round" in notes
    assert "C3" in notes  # the danger of moving B first
    assert "S4" in notes  # the pusher stands in the beam after pushing B


def test_gm_notes_give_rules_and_cost(hall_puzzle):
    notes = gm_notes(hall_puzzle)
    assert "2d10" in notes and "trap crystal, something bad happens" in notes
    assert f"{hall_puzzle.cost} actions" in notes


# ---- files -------------------------------------------------------------------------------


def test_write_puzzle_writes_every_file(hall_puzzle, tmp_path):
    folder = write_puzzle(hall_puzzle, tmp_path)
    names = sorted(p.name for p in folder.iterdir())
    assert names == ["gm_notes.md", "initial.svg", "initial.txt", "puzzle.json", "solution.svg", "solution.txt"]
    assert folder.name == "hall-7"
    assert from_json((folder / "puzzle.json").read_text()).board == hall_puzzle.board


def test_gm_notes_use_singular_counts():
    board = parse_ascii("#######\n#@...*#\n#>.A..#\n#######", {"A": {"facing": "NW"}, "F2": {"crystals": [{"role": "target", "faces": "N"}]}})
    p = make_puzzle(board, Rules(), name="one")
    notes = gm_notes(p)
    assert " 1 rotations" not in notes and " 1 pushes" not in notes


def test_index_page_shows_every_puzzle(hall_puzzle, tmp_path):
    from mirrorgen.output import write_index

    write_puzzle(hall_puzzle, tmp_path)
    write_puzzle(replace_seed(hall_puzzle, 8), tmp_path)
    page = write_index(tmp_path)
    html = page.read_text()
    assert page.name == "index.html"
    for folder in ("hall-7", "hall-8"):
        assert f'src="{folder}/initial.svg"' in html and f'src="{folder}/solution.svg"' in html
    assert "Mirror B" in html  # the GM notes are included


def replace_seed(p, seed):
    from dataclasses import replace

    return replace(p, seed=seed)


EXIT_MAP = """\
###%%###
#@.....#
#>.A...#
#......#
#####*##"""
EXIT_PIECES = {"A": {"facing": "NW"}, "doors": {"north": ["D1", "E1"]},
               "F5": {"crystals": [{"role": "target", "faces": "S", "opens": "north"}]}}


def test_exit_door_is_drawn_locked_then_open():
    board = parse_ascii(EXIT_MAP, EXIT_PIECES)
    p = make_puzzle(board, Rules(), name="exit")
    start = ET.fromstring(svg_map(p.board))
    solved = ET.fromstring(svg_map(p.final_board()))
    def door_classes(svg):
        return sorted(g.get("class") for g in svg.iter("{http://www.w3.org/2000/svg}g") if "door" in (g.get("class") or ""))
    assert door_classes(start) == ["door exit locked"] * 2
    assert door_classes(solved) == ["door exit open"] * 2


def test_gm_notes_name_the_exit_door():
    p = make_puzzle(parse_ascii(EXIT_MAP, EXIT_PIECES), Rules(), name="exit")
    notes = gm_notes(p)
    assert "The north door (D1–E1) stays locked until the target crystal is lit." in notes
    assert "Lighting the target crystal opens the north door." in notes


def test_gm_notes_when_no_door_is_locked():
    pieces = {k: v for k, v in EXIT_PIECES.items() if k != "F5"} | {"F5": {"crystals": [{"role": "target", "faces": "S"}]}}
    p = make_puzzle(parse_ascii(EXIT_MAP, pieces), Rules(), name="open")
    notes = gm_notes(p)
    assert "stays locked" not in notes and "opens the" not in notes
    assert "The doors are open." in notes
    assert "Lighting the target crystal is the goal" in notes
