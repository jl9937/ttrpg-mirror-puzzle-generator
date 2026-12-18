import pytest

from mirrorgen.board import ParseError, Terrain, parse_ascii, to_ascii
from mirrorgen.geometry import Diag, Dir, label_to_pos
from tests.fixtures import ALL_FIXTURES
from tests.fixtures.hall import HALL_MAP, HALL_PIECES
from tests.fixtures.sink import SINK_MAP, SINK_PIECES


@pytest.mark.parametrize("name, text, pieces", ALL_FIXTURES, ids=[f[0] for f in ALL_FIXTURES])
def test_round_trip(name, text, pieces):
    assert to_ascii(parse_ascii(text, pieces)) == text


def test_parse_ignores_surrounding_blank_lines():
    board = parse_ascii("\n#@#\n\n", None)
    assert (board.width, board.height) == (3, 1)


# ---- the Hall fixture -------------------------------------------------------


def test_hall_parses():
    board = parse_ascii(HALL_MAP, HALL_PIECES)
    assert (board.width, board.height) == (23, 15)
    movable = [m for m in board.mirrors.values() if m.kind == "movable"]
    assert sorted(m.id for m in movable) == ["A", "B", "C", "D"]
    walls = [m for m in board.mirrors.values() if m.id in ("a", "b")]  # the middle wall's ends
    assert sorted(m.pos for m in walls) == [label_to_pos("J4"), label_to_pos("J12")]
    # 5 cells hold crystals (4 corner traps and the angel at I8); I8 holds two.
    assert len({c.pos for c in board.crystals}) == 5
    assert len(board.crystals) == 6
    (emitter,) = board.emitters
    assert emitter.pos == label_to_pos("V8")
    assert emitter.dir is Dir.W
    assert emitter.colour == "green"
    assert board.entry == label_to_pos("N2")


def test_hall_mirror_details():
    board = parse_ascii(HALL_MAP, HALL_PIECES)
    assert board.mirrors["A"].pos == label_to_pos("S8")
    assert board.mirrors["A"].facing is Diag.NE
    assert board.mirrors["C"].pos == label_to_pos("D7")
    assert board.mirrors["a"].facing is Diag.SE


def test_hall_crystals_in_one_cell():
    board = parse_ascii(HALL_MAP, HALL_PIECES)
    here = [c for c in board.crystals if c.pos == label_to_pos("I8")]
    assert sorted((c.role, tuple(c.faces)) for c in here) == [("target", (Dir.E,)), ("trap", (Dir.W,))]


def test_bang_is_a_trap_hit_from_any_side():
    board = parse_ascii(HALL_MAP, HALL_PIECES)
    (c3,) = [c for c in board.crystals if c.pos == label_to_pos("C3")]
    assert c3.role == "trap"
    assert c3.faces == frozenset(Dir)


def test_hall_doors_and_terrain():
    board = parse_ascii(HALL_MAP, HALL_PIECES)
    assert board.doors["north"] == frozenset({label_to_pos("N1"), label_to_pos("O1")})
    assert board.terrain_at(label_to_pos("N1")) is Terrain.DOOR
    assert board.terrain_at(label_to_pos("A1")) is Terrain.WALL
    assert board.terrain_at(label_to_pos("F5")) is Terrain.PILLAR


# ---- every other piece of the format ---------------------------------------


def test_sink_pieces():
    board = parse_ascii(SINK_MAP, SINK_PIECES)
    track = board.mirrors["E"]
    assert track.kind == "track"
    assert track.track == frozenset({label_to_pos(c) for c in ("D3", "E3", "F3")})
    assert board.mirrors["a"].kind == "static"
    assert board.mirrors["s"].kind == "static"
    assert board.filters == {label_to_pos("G3"): "red"}
    assert board.terrain_at(label_to_pos("D5")) is Terrain.GLASS
    assert board.terrain_at(label_to_pos("E5")) is Terrain.PIT
    assert board.terrain_at(label_to_pos("G4")) is Terrain.PLATFORM
    assert board.raised_platforms == frozenset({label_to_pos("G4")})
    (plate,) = board.plates
    assert plate.pos == label_to_pos("E4")
    assert [(e.kind, e.target) for e in plate.effects] == [("rotate_mirror", "a"), ("open_door", "north")]
    assert sorted((s.pos, s.orient) for s in board.splitters) == [
        (label_to_pos("G5"), "\\"),
        (label_to_pos("H6"), "/"),
    ]
    (target,) = [c for c in board.crystals if c.role == "target"]
    assert target.faces == frozenset({Dir.E, Dir.N})
    assert (target.colour, target.opens) == ("red", "north")
    assert not hasattr(board, "enemies")  # enemies are the GM's business (dropped 2026-12-18)


def test_with_mirror_returns_new_board():
    board = parse_ascii(HALL_MAP, HALL_PIECES)
    moved = board.with_mirror("B", pos=label_to_pos("S3"), facing=Diag.NW)
    assert moved.mirrors["B"].pos == label_to_pos("S3")
    assert moved.mirrors["B"].facing is Diag.NW
    assert board.mirrors["B"].pos == label_to_pos("S4")
    only_pos = board.with_mirror("B", pos=label_to_pos("S3"))
    assert only_pos.mirrors["B"].facing is Diag.SW


def test_can_hold_mirror_and_is_walkable():
    board = parse_ascii(SINK_MAP, SINK_PIECES)
    c = label_to_pos
    for ok in ("C2", "B2", "C5", "E4"):  # floor, party entry, floor, plate (the mirror holds it down)
        assert board.can_hold_mirror(c(ok)), ok
    for bad in ("A1", "D5", "E5", "G3", "J3", "G4", "E2", "G5", "B4", "I5", "C6", "F6", "I4"):
        # wall, glass, pit, filter, door, platform, emitter, splitter,
        # static mirror, static mirror, target crystal, trap crystal, pillar
        assert not board.can_hold_mirror(c(bad)), bad
    assert board.can_take_mirror(c("E5")) and not board.can_hold_mirror(c("E5"))  # a pit swallows a mirror
    for walk in ("C2", "B2", "E4"):  # floor, entry, plate
        assert board.is_walkable(c(walk)), walk
    for no in ("A1", "D5", "E5", "G3", "J3", "G4", "E2", "B4", "C6", "I4", "G5"):
        # wall, glass, pit, filter, closed door, raised platform, emitter, static mirror, crystal, pillar, splitter
        assert not board.is_walkable(c(no)), no


def test_is_walkable_after_platform_lowered_and_door_open():
    board = parse_ascii(SINK_MAP, SINK_PIECES)
    assert not board.is_walkable(label_to_pos("G4"))  # raised platform
    assert not board.is_walkable(label_to_pos("J3"))  # closed door
    held = board.apply_plates(frozenset({"E4"}))
    assert held.is_walkable(label_to_pos("J3"))  # door opened by the plate


def test_apply_plates_rotates_static_mirror_clockwise():
    board = parse_ascii(SINK_MAP, SINK_PIECES)
    assert board.mirrors["a"].facing is Diag.SE
    held = board.apply_plates(frozenset({"E4"}))
    assert held.mirrors["a"].facing is Diag.SW
    assert board.mirrors["a"].facing is Diag.SE  # original untouched


def test_apply_plates_raise_and_lower_platform():
    pieces = {
        **SINK_PIECES,
        "E4": {"plate": [{"lower_platform": "G4"}]},
    }
    board = parse_ascii(SINK_MAP, pieces)
    assert label_to_pos("G4") in board.raised_platforms
    assert label_to_pos("G4") not in board.apply_plates(frozenset({"E4"})).raised_platforms
    pieces["E4"] = {"plate": [{"raise_platform": "G4"}]}
    pieces["G4"] = {"platform": "lowered"}
    board = parse_ascii(SINK_MAP, pieces)
    assert label_to_pos("G4") not in board.raised_platforms
    assert label_to_pos("G4") in board.apply_plates(frozenset({"E4"})).raised_platforms


# ---- parser errors name the cell --------------------------------------------

BASE = {"A": {"facing": "NE"}}


@pytest.mark.parametrize(
    "text, pieces, fragment",
    [
        ("#@.?#", None, "D1"),  # unknown character
        ("#@.#\n#..", None, "A2"),  # ragged rows: row 2 is short
        ("#@A#", None, "C1"),  # mirror letter with no facing
        ("#@AA#", BASE, "D1"),  # same mirror letter twice (second one)
        ("#@*#", None, "C1"),  # * without a crystals entry
        ("#@.E#", {"E": {"facing": "NE", "kind": "track", "track": ["B1", "C1"]}}, "D1"),
        (
            "#@*#",
            {"C1": {"crystals": [{"role": "target", "faces": "EW"}, {"role": "trap", "faces": "W"}]}},
            "C1",
        ),  # overlapping faces
        ("#..#", None, "@"),  # missing entry
        ("#@@#", None, "C1"),  # duplicate entry
        ("#@.$#", None, "D1"),  # filter with no colour
        ("#@+#", {"C1": {"plate": [{"rotate_mirror": "z"}]}}, "C1"),  # plate effect, unknown mirror
        ("#@+#", {"C1": {"plate": [{"open_door": "x"}]}}, "C1"),  # plate effect, unknown door
        ("#@+#", {"C1": {"plate": [{"raise_platform": "A1"}]}}, "C1"),  # plate effect, not a platform
        ("#@.#", {"doors": {"d": ["C1"]}}, "C1"),  # door listed on a non-door cell
        ("#@.#", {"Z9": {"filter": "red"}}, "Z9"),  # pieces key outside the map
    ],
)
def test_parse_errors_name_the_cell(text, pieces, fragment):
    with pytest.raises(ParseError) as exc:
        parse_ascii(text, pieces)
    assert fragment in str(exc.value)


def test_parse_error_is_a_value_error():
    assert issubclass(ParseError, ValueError)


def test_emitter_colour_comes_from_the_pieces_table():
    board = parse_ascii("#@>#", {"C1": {"colour": "red"}})
    assert board.emitters[0].colour == "red"


def test_old_settings_with_mirrored_walls_or_enemies_still_load():
    # both were dropped 2026-12-18: saved links and files that name them must still open
    from mirrorgen.config import parse_config
    cfg = parse_config({"pieces": {"reflective_walls": 1, "enemies": 3}})
    assert not hasattr(cfg.pieces, "enemies") and not hasattr(cfg.pieces, "reflective_walls")
