"""M7: config, room templates and the generator (PLAN.md sections 6.4 and 7)."""

import random
from dataclasses import replace
from pathlib import Path

import pytest

from mirrorgen.beam import trace
from mirrorgen.board import Terrain
from mirrorgen.cli import main
from mirrorgen.config import ConfigError, GenConfig, load_config, parse_config
from mirrorgen.generator import GenerationFailed, generate
from mirrorgen.geometry import Diag
from mirrorgen.plancheck import check_plan
from mirrorgen.puzzle_io import to_json
from mirrorgen.solver import search_goal_configs
from mirrorgen.templates import build_room

DEFAULT = Path(__file__).parent.parent / "configs" / "default.toml"


def cfg(**sections) -> GenConfig:
    """The default config with some sections overridden: cfg(difficulty={"min_actions": 8})."""
    raw = {"room": {}, "pieces": {}, "rules": {}, "difficulty": {}}
    for k, v in sections.items():
        if isinstance(v, dict):
            raw[k].update(v)
        else:
            raw[k] = v
    return parse_config(raw)


# ---- config ------------------------------------------------------------------------------


def test_default_config_loads():
    c = load_config(DEFAULT)
    assert c.room.template == "octagon"
    assert c.pieces.movable_mirrors == 4
    assert c.difficulty.min_actions <= c.difficulty.max_actions


@pytest.mark.parametrize(
    "sections, words",
    [
        ({"difficulty": {"min_actions": 20, "max_actions": 6}}, "min_actions"),
        ({"pieces": {"pillars": -1}}, "pillars"),
        ({"room": {"template": "circle"}}, "template"),
        ({"room": {"width": 9, "height": 9}, "pieces": {"pillars": 40}}, "too small"),
        ({"pieces": {"splitters": 1}}, "not supported"),
        ({"pieces": {"pilars": 3}}, "pilars"),
        ({"rules": {"beam_crossing": "sometimes"}}, "beam_crossing"),
        ({"room": {"entry": "E", "doors": ["N", "S"]}}, "entry"),
        ({"difficulty": {"min_mirrors_in_solution": 5}}, "min_mirrors_in_solution"),
    ],
)
def test_bad_config_is_a_clear_error(sections, words):
    with pytest.raises(ConfigError, match=words):
        cfg(**sections)


# ---- templates ---------------------------------------------------------------------------


def test_octagon_cuts_its_corners():
    room = build_room(cfg(room={"template": "octagon", "corner_cut": 3}), random.Random(1))
    t = room.terrain
    assert t[1][1] == t[1][3] == t[3][1] == Terrain.WALL  # inside the NW cut
    assert t[1][4] == t[4][1] == Terrain.FLOOR  # just outside it
    assert t[room.height - 2][room.width - 2] == Terrain.WALL  # SE cut


def test_rectangle_has_no_cut():
    room = build_room(cfg(room={"template": "rectangle"}), random.Random(1))
    assert room.terrain[1][1] == Terrain.FLOOR


def test_doors_and_entry():
    room = build_room(cfg(room={"doors": ["N", "S"], "entry": "S"}), random.Random(1))
    door_rows = {y for cells in room.doors.values() for (_, y) in cells}
    assert door_rows == {0, room.height - 1}
    assert room.entry[1] == room.height - 2


def test_partition_has_a_middle_wall_with_reflective_ends_and_a_statue_target():
    room = build_room(cfg(room={"template": "partition"}), random.Random(3))
    x = room.partition_x
    column = [room.terrain[y][x] for y in range(4, room.height - 4)]
    assert all(t in (Terrain.WALL,) for t in column)
    ends = [m for m in room.fixed_mirrors if m.kind == "reflective_wall"]
    assert len(ends) == 2
    assert {m.pos[1] for m in ends} == {3, room.height - 4}
    assert room.statue is not None and room.statue[0] == x


def test_reflective_corners_when_the_rule_is_on():
    room = build_room(cfg(room={"template": "octagon"}, rules={"diagonal_walls_reflect": True}), random.Random(1))
    corners = [m for m in room.fixed_mirrors if m.kind == "reflective_wall"]
    assert len(corners) == 4 * 3  # three diagonal cells per cut corner, corner_cut = 3
    nw = [m for m in corners if m.pos[0] < 5 and m.pos[1] < 5]
    assert {m.facing for m in nw} == {Diag.SE}


# ---- generator ---------------------------------------------------------------------------

FAST = cfg(difficulty={"min_actions": 4, "max_actions": 16, "min_mirrors_in_solution": 2, "max_attempts": 200})


def test_same_seed_same_puzzle_and_different_seed_different_puzzle():
    a = generate(FAST, 11)
    assert to_json(a) == to_json(generate(FAST, 11))
    assert to_json(a) != to_json(generate(FAST, 12))


def check_invariants(p, config: GenConfig):
    board = p.board
    # solvable, and the plan is legal and reaches its goal (independent checker)
    final = check_plan(board, list(p.plan), p.goal, p.rules)
    end = trace(final)
    assert set(end.lit) == {c.id for c in board.crystals if c.role == "target"}
    assert not end.triggered
    assert search_goal_configs(board, p.rules).configs
    # the start does not win, light a target or set off a trap
    start = trace(board)
    assert not start.lit and not start.triggered
    # cost in range, proven cheapest
    d = config.difficulty
    assert d.min_actions <= p.cost <= d.max_actions
    assert p.proven_cheapest
    # the requested pieces are there
    movable = [m for m in board.mirrors.values() if m.kind == "movable"]
    assert len(movable) == config.pieces.movable_mirrors
    pillars = sum(row.count(Terrain.PILLAR) for row in board.terrain)
    assert pillars == config.pieces.pillars
    traps = [c for c in board.crystals if c.role == "trap" and len(c.faces) == 4]
    assert len(traps) == config.pieces.trap_crystals
    # enough mirrors really steer the beam in the solution
    on_beam = [m for m in final.mirrors.values() if m.kind == "movable" and m.pos in end.cells]
    assert len(on_beam) >= d.min_mirrors_in_solution


@pytest.mark.parametrize("template", ["octagon", "rectangle", "partition"])
def test_generated_puzzles_keep_every_invariant(template):
    config = replace(FAST, room=replace(FAST.room, template=template))
    for seed in (1, 2):
        check_invariants(generate(config, seed), config)


@pytest.mark.slow
def test_invariants_over_thirty_seeds():
    config = load_config(DEFAULT)
    for seed in range(30):
        check_invariants(generate(config, seed), config)


def test_impossible_settings_fail_with_reasons():
    config = cfg(difficulty={"min_actions": 60, "max_actions": 70, "max_attempts": 3})
    with pytest.raises(GenerationFailed) as err:
        generate(config, 1)
    assert sum(err.value.reasons.values()) == 3
    assert "3 attempts" in str(err.value)


# ---- CLI ---------------------------------------------------------------------------------


def test_cli_generates_puzzle_folders(tmp_path):
    toml = tmp_path / "c.toml"
    toml.write_text(DEFAULT.read_text().replace('name = "hall"', 'name = "test"'))
    assert main(["generate", "--config", str(toml), "--seed", "5", "--count", "2", "--out", str(tmp_path / "out")]) == 0
    folders = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert folders == ["index.html", "test-5", "test-6"]  # plus a page showing them all
    assert (tmp_path / "out" / "test-5" / "solution.svg").exists()
