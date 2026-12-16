"""M8: each extra element placed by the generator, in a puzzle that still keeps every invariant."""

from __future__ import annotations

import pytest

from mirrorgen.beam import trace
from mirrorgen.board import Terrain
from mirrorgen.config import ConfigError
from mirrorgen.generator import generate
from mirrorgen.gm_notes import gm_notes
from tests.test_generator import cfg, check_invariants


def feat(pieces=None, rules=None, room=None):
    """The fast test settings plus some extra pieces."""
    return cfg(
        room={"interior_walls": 3, **(room or {})},
        pieces=pieces or {},
        rules=rules or {},
        difficulty={"min_actions": 4, "max_actions": 16, "min_mirrors_in_solution": 2, "max_attempts": 300, "min_bends": 3},
    )


def solved(p):
    final = p.final_board()
    return final, trace(final)


@pytest.mark.parametrize("seed", [1, 2])
def test_enemies_wait_near_the_beam_but_not_in_it(seed):
    config = feat(pieces={"enemies": 3})
    p = generate(config, seed)
    check_invariants(p, config)
    b = p.board
    assert [e.id for e in b.enemies] == ["E1", "E2", "E3"]
    assert len({e.pos for e in b.enemies}) == 3
    report = p.safety()
    beam_cells = set(report.start.cells).union(*(set(s.beam.cells) for s in report.steps))
    mirror_cells = {m.pos for m in b.mirrors.values()} | {m.pos for m in p.final_board().mirrors.values()}
    for e in b.enemies:
        assert b.is_walkable(e.pos) and e.pos != b.entry and e.pos not in mirror_cells
        assert e.pos not in set(report.start.cells)  # nobody starts in the beam
        assert any(max(abs(e.pos[0] - x), abs(e.pos[1] - y)) <= 2 for x, y in beam_cells)
    assert "Enemy E1" in gm_notes(p)


@pytest.mark.parametrize("seed", [1, 2])
def test_static_mirrors_steer_the_solution_and_never_move(seed):
    config = feat(pieces={"movable_mirrors": 3, "static_mirrors": 1})
    p = generate(config, seed)
    check_invariants(p, config)
    statics = [m for m in p.board.mirrors.values() if m.kind == "static"]
    assert len(statics) == 1
    _, end = solved(p)
    assert all(m.pos in end.cells for m in statics)
    assert not {a.mirror_id for a in p.plan} & {m.id for m in statics}


def test_reflective_walls_stand_against_a_wall_and_steer_the_solution():
    config = feat(pieces={"movable_mirrors": 3, "reflective_walls": 1})
    p = generate(config, 1)
    check_invariants(p, config)
    b = p.board
    walls = [m for m in b.mirrors.values() if m.kind == "reflective_wall"]
    assert len(walls) == 1
    _, end = solved(p)
    for m in walls:
        assert m.pos in end.cells
        backs = [d.reverse.step(m.pos) for d in m.facing.components]
        assert any(b.terrain_at(q) is Terrain.WALL for q in backs)


@pytest.mark.parametrize("seed", [1, 2])
def test_track_mirrors_slide_along_a_straight_track(seed):
    config = feat(pieces={"movable_mirrors": 3, "track_mirrors": 1})
    p = generate(config, seed)
    check_invariants(p, config)
    tracks = [m for m in p.board.mirrors.values() if m.kind == "track"]
    assert len(tracks) == 1
    t = tracks[0]
    end_pos = p.final_board().mirrors[t.id].pos
    assert t.pos in t.track and end_pos in t.track and t.pos != end_pos
    xs, ys = {x for x, _ in t.track}, {y for _, y in t.track}
    assert len(xs) == 1 or len(ys) == 1
    span = max(xs) - min(xs) + max(ys) - min(ys) + 1
    assert span == len(t.track)  # no gaps


def test_a_pressure_plate_turns_a_static_mirror_into_place():
    config = feat(pieces={"movable_mirrors": 3, "static_mirrors": 1, "plates": 1})
    p = generate(config, 1)
    check_invariants(p, config)
    b = p.board
    assert len(b.plates) == 1
    plate = b.plates[0]
    statics = {m.id for m in b.mirrors.values() if m.kind == "static"}
    assert [e.kind for e in plate.effects] == ["rotate_mirror"] and plate.effects[0].target in statics
    assert p.plates_held == frozenset({plate.id})
    _, end = solved(p)
    assert plate.pos not in end.cells
    assert "must stand on plate 1 at" in gm_notes(p)


@pytest.mark.parametrize("seed", [1, 2])
def test_a_colour_filter_on_the_path_colours_the_target(seed):
    config = feat(pieces={"filters": 2})
    p = generate(config, seed)
    check_invariants(p, config)
    b = p.board
    assert len(b.filters) == 2 and len(set(b.filters.values())) == 2
    target = next(c for c in b.crystals if c.role == "target")
    assert target.colour in set(b.filters.values()) and target.colour != b.emitters[0].colour
    _, end = solved(p)
    assert any(pos in end.cells and colour == target.colour for pos, colour in b.filters.items())


def test_a_filter_works_with_a_pressure_plate():
    config = feat(pieces={"movable_mirrors": 3, "static_mirrors": 1, "plates": 1, "filters": 1})
    p = generate(config, 1)
    check_invariants(p, config)
    assert p.plates_held and p.board.filters


def test_index_page_for_an_empty_folder(tmp_path):
    from mirrorgen.output import write_index

    page = write_index(tmp_path / "nothing-yet")
    assert "Mirror puzzles (0)" in page.read_text()


def test_a_splitter_feeds_two_targets():
    config = feat(pieces={"splitters": 1, "targets": 2})
    p = generate(config, 2)  # seed 1 takes about 13 s; the slow test below covers more seeds
    check_invariants(p, config)
    b = p.board
    assert len(b.splitters) == 1
    assert len([c for c in b.crystals if c.role == "target"]) == 2
    _, end = solved(p)
    assert b.splitters[0].pos in end.cells


def test_two_emitters_whose_beams_must_not_cross():
    config = feat(pieces={"emitters": 2, "targets": 2}, rules={"beam_crossing": "forbidden"})
    p = generate(config, 1)
    check_invariants(p, config)
    assert len(p.board.emitters) == 2
    _, end = solved(p)
    assert not end.crossings


ALL_FEATURES = [
    {"pieces": {"enemies": 3}},
    {"pieces": {"movable_mirrors": 3, "static_mirrors": 1, "plates": 1}},
    {"pieces": {"movable_mirrors": 3, "reflective_walls": 1}},
    {"pieces": {"movable_mirrors": 3, "track_mirrors": 1}},
    {"pieces": {"filters": 2}},
    {"pieces": {"splitters": 1, "targets": 2}},
    {"pieces": {"emitters": 2, "targets": 2}, "rules": {"beam_crossing": "forbidden"}},
    {"pieces": {"movable_mirrors": 4, "track_mirrors": 1, "static_mirrors": 1, "filters": 1, "enemies": 2}, "room": {"template": "partition"}},
]


@pytest.mark.slow
@pytest.mark.parametrize("sections", ALL_FEATURES)
def test_every_feature_over_more_seeds(sections):
    config = feat(**sections)
    for seed in range(3, 9):
        check_invariants(generate(config, seed), config)


@pytest.mark.parametrize(
    "pieces, words",
    [
        ({"targets": 2}, "second beam"),
        ({"emitters": 3}, "emitters"),
        ({"targets": 3, "emitters": 2}, "targets"),
        ({"plates": 1}, "plates"),
        ({"filters": 4}, "filters"),
        ({"movable_mirrors": 6, "static_mirrors": 3}, "8 mirrors"),
        ({"enemies": 13}, "enemies"),
    ],
)
def test_bad_feature_settings(pieces, words):
    with pytest.raises(ConfigError, match=words):
        cfg(pieces=pieces)


def test_gm_notes_and_maps_explain_every_feature():
    import xml.etree.ElementTree as ET

    from mirrorgen.render_svg import svg_map

    config = feat(pieces={"movable_mirrors": 3, "track_mirrors": 1, "static_mirrors": 1, "plates": 1, "filters": 2})
    p = generate(config, 1)
    notes = gm_notes(p)
    b = p.board
    plate = b.plates[0]
    static = next(m for m in b.mirrors.values() if m.kind == "static")
    assert "Pressure plate 1 at " in notes and f"fixed mirror {static.id} turns" in notes
    for pos, colour in b.filters.items():
        assert f"{colour.capitalize()} stained glass at " in notes
    track = next(m for m in b.mirrors.values() if m.kind == "track")
    assert f"| {track.id} (track " in notes
    assert "can only be pushed along its track" in notes
    svg = ET.fromstring(svg_map(p.final_board(), held=p.plates_held))
    classes = [g.get("class") for g in svg.iter("{http://www.w3.org/2000/svg}g")]
    assert "plate-held" in classes


def test_gm_notes_describe_a_splitter():
    p = generate(feat(pieces={"splitters": 1, "targets": 2}), 2)
    assert "Beam splitter at " in gm_notes(p)
