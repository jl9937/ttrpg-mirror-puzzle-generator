"""Coloured doors, decoy crystals, platforms and gates placed by the generator (PLAN.md M8 items 4 and 6),
and how the notes and maps describe mirrors on plates and in pits."""

from __future__ import annotations

import pytest

from mirrorgen.board import Terrain, parse_ascii
from mirrorgen.config import ConfigError
from mirrorgen.generator import generate
from mirrorgen.geometry import pos_to_label
from mirrorgen.gm_notes import gm_notes
from mirrorgen.puzzle import make_puzzle
from mirrorgen.pushing import pusher_reach
from mirrorgen.render_svg import svg_map
from mirrorgen.rules import Rules
from tests.test_features import feat, solved
from tests.test_generator import check_invariants
from tests.test_pits_and_plates import PIT_PIECES, PIT_ROOM, PLATE_PIECES, PLATE_ROOM


def needed_plates(p):
    final = p.final_board()
    return set(p.plates_held) | set(final.pressed_plates)


# ---- colours ---------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [1, 2])
def test_a_decoy_crystal_takes_another_colour(seed):
    config = feat(pieces={"filters": 1, "decoys": 1})
    p = generate(config, seed)
    check_invariants(p, config)
    crystals = p.board.crystals
    (target,) = [c for c in crystals if c.role == "target"]
    (decoy,) = [c for c in crystals if c.role == "decoy"]
    assert target.colour and decoy.colour and decoy.colour != target.colour
    assert decoy.opens is None
    (face,) = decoy.faces
    x, y = decoy.pos
    assert p.board.is_walkable((x - face.dx, y - face.dy)) or (x - face.dx, y - face.dy) in p.board.mirror_at
    _, end = solved(p)
    assert target.id in end.lit and decoy.id not in end.decoys
    notes = gm_notes(p)
    assert f"Decoy crystal at {pos_to_label(decoy.pos)}" in notes and "nothing happens" in notes


def test_a_decoy_lights_up_without_counting():
    board = parse_ascii("@>..*", {"E1": {"crystals": [{"role": "decoy", "faces": "E", "colour": "green"}]}})
    from mirrorgen.beam import is_solved, trace

    beam = trace(board)
    assert beam.decoys == {"E1": "green"} and beam.lit == {}
    assert is_solved(board)  # no targets: the decoy is not one


def test_a_coloured_target_makes_a_coloured_door():
    config = feat(room={"exit_door": "locked"}, pieces={"filters": 1})
    p = generate(config, 1)
    check_invariants(p, config)
    (target,) = [c for c in p.board.crystals if c.role == "target"]
    assert target.colour and target.opens
    notes = gm_notes(p)
    assert f"opens only when the target crystal is lit {target.colour}" in notes
    svg = svg_map(p.board)
    assert f'class="door exit locked" data-colour="{target.colour}"' in svg


# ---- platforms and gates -------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [1, 2])
def test_a_raised_platform_blocks_the_beam_until_its_plate_is_held(seed):
    config = feat(pieces={"platforms": 1}, rules={"max_players_on_plates": 1})
    p = generate(config, seed)
    check_invariants(p, config)
    b = p.board
    (cell,) = [(x, y) for y in range(b.height) for x in range(b.width) if b.terrain_at((x, y)) is Terrain.PLATFORM]
    assert cell in b.raised_platforms
    (plate,) = b.plates
    assert [(e.kind, e.target) for e in plate.effects] == [("lower_platform", pos_to_label(cell))]
    assert needed_plates(p) == {plate.id}
    _, end = solved(p)
    assert cell in end.cells  # the solved beam runs over the lowered platform
    assert "starts raised" in gm_notes(p)


@pytest.mark.parametrize("seed", [1, 2])
def test_a_gate_shuts_off_part_of_the_room_until_its_plate_is_held(seed):
    config = feat(room={"template": "two_rooms"}, pieces={"gates": 1}, rules={"max_players_on_plates": 1})
    p = generate(config, seed)
    check_invariants(p, config)
    b = p.board
    exits = {c.opens for c in b.crystals if c.opens}
    gates = {did: cells for did, cells in b.doors.items() if did not in exits and did.startswith("gate")}
    assert len(gates) == 1
    (gate_id, cells), = gates.items()
    (plate,) = b.plates
    assert [(e.kind, e.target) for e in plate.effects] == [("open_door", gate_id)]
    assert needed_plates(p) == {plate.id}
    # with the gate shut, the party cannot reach every mirror the plan moves
    reach = pusher_reach(b)
    moved = {a.mirror_id for a in p.plan}
    stuck = [m for m in moved if not any((b.mirrors[m].pos[0] + dx, b.mirrors[m].pos[1] + dy) in reach
                                          for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))]
    assert stuck
    notes = gm_notes(p)
    assert f"the {gate_id} opens" in notes
    assert 'class="door gate open"' in svg_map(p.final_board().live())


@pytest.mark.parametrize(
    "pieces, rules, words",
    [
        ({"decoys": 1}, {}, "decoys"),
        ({"filters": 1, "decoys": 3}, {}, "decoys"),
        ({"platforms": 1, "gates": 1}, {"max_players_on_plates": 1}, "max_players_on_plates"),
        ({"gates": 3}, {"max_players_on_plates": 3}, "gates"),
    ],
)
def test_bad_door_and_platform_settings(pieces, rules, words):
    with pytest.raises(ConfigError, match=words):
        generate(feat(pieces=pieces, rules=rules), 1)


# ---- mirrors on plates and in pits, in the notes and maps --------------------------------------------


def test_notes_say_when_a_mirror_holds_a_plate_down():
    rules = Rules(max_players_on_plates=0)
    p = make_puzzle(parse_ascii("\n".join(PLATE_ROOM), PLATE_PIECES), rules, name="plate")
    notes = gm_notes(p)
    assert "Mirror A ends on the pressure plate at C4 and holds it down" in notes
    assert "or a mirror pillar stands on it" in notes


def test_notes_and_map_show_a_mirror_lost_in_a_pit():
    p = make_puzzle(parse_ascii("\n".join(PIT_ROOM), PIT_PIECES), Rules(), name="pit")
    notes = gm_notes(p)
    assert "Mirror A falls into the pit at C4 and is lost" in notes
    assert "pushed into a pit falls in" in notes
    assert 'class="mirror fallen"' in svg_map(p.final_board())


# ---- numbered plates (review 2026-12-16: "how do I know what the two pressure plates do?") ----

def test_plates_are_numbered_on_the_map_and_the_key_says_what_each_does():
    board = parse_ascii("\n".join([
        "#####%##",
        "#@.....#",
        "#+..&..#",
        "#+.....#",
        "########",
    ]), {"B3": {"plate": [{"lower_platform": "E3"}]}, "B4": {"plate": [{"open_door": "gate"}]}, "doors": {"gate": ["F1"]}})
    svg = svg_map(board)
    assert svg.count('class="plate-number"') == 2  # on the map (key symbols drop their classes)
    assert "Plate 1: lowers the platform at E3" in svg
    assert "Plate 2: opens the gate" in svg
    assert "Pressure plate<" not in svg  # no unnumbered key entry


@pytest.mark.parametrize("seed", [1])
def test_gm_notes_use_the_plate_numbers(seed):
    p = generate(feat(pieces={"platforms": 1}, rules={"max_players_on_plates": 1}), seed)
    notes = gm_notes(p)
    assert "Pressure plate 1 at" in notes
    assert "plate 1 at" in notes.split("## Solution")[1]
