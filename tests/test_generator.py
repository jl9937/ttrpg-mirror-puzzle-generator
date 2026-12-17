"""M7: config, room templates and the generator (PLAN.md sections 6.4 and 7)."""

import random
from dataclasses import replace
from pathlib import Path

import pytest

from mirrorgen.beam import trace
from mirrorgen.board import Terrain, parse_ascii
from mirrorgen.cli import main
from mirrorgen.config import ConfigError, GenConfig, load_config, parse_config
from mirrorgen.generator import GOAL_NODES, GenerationFailed, beam_spread, fewest_mirrors, generate, idle_cells, idle_terrain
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
        ({"pieces": {"splitters": 1, "targets": 3}}, "targets"),
        ({"pieces": {"pilars": 3}}, "pilars"),
        ({"rules": {"beam_crossing": "sometimes"}}, "beam_crossing"),
        ({"room": {"entry": "E", "doors": ["N", "S"]}}, "entry"),
        ({"difficulty": {"min_mirrors_in_solution": 5}}, "min_mirrors_in_solution"),
        ({"room": {"doors": ["N"], "entry": "N", "exit_door": "locked"}}, "exit door"),
        ({"room": {"doors": ["N"], "entry": "N", "exit_door": "either"}}, "exit door"),
        ({"room": {"exit_door": "ajar"}}, "exit_door"),
        ({"difficulty": {"min_spread": 1.5}}, "min_spread"),
        ({"difficulty": {"min_bends": 6}}, "min_bends"),
        ({"difficulty": {"min_moved_mirrors": 9}}, "min_moved_mirrors"),
        ({"difficulty": {"min_spread": -0.1}}, "min_spread"),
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


def test_room_has_an_exit_door_that_is_not_the_entry():
    room = build_room(cfg(room={"doors": ["N", "E", "S"], "entry": "S", "exit_door": "locked"}), random.Random(2))
    assert room.exit in room.doors and room.exit != "south"


def test_open_rooms_lock_no_door_and_need_only_one():
    room = build_room(cfg(room={"doors": ["N"], "entry": "N", "exit_door": "open"}), random.Random(2))
    assert room.exit == ""


def test_either_gives_some_locked_and_some_open_rooms():
    config = cfg(room={"exit_door": "either"})
    exits = {build_room(config, random.Random(seed)).exit for seed in range(20)}
    assert "" in exits and len(exits) >= 2


def test_default_exit_door_is_either():
    assert load_config(DEFAULT).room.exit_door == "either"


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


def _floor(room):
    return {(x, y) for y in range(room.height) for x in range(room.width) if room.terrain[y][x] is Terrain.FLOOR}


def _reachable(room, start):
    floor, seen, todo = _floor(room), {start}, [start]
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q in floor and q not in seen:
                seen.add(q)
                todo.append(q)
    return seen


def _ring(cells):
    return {(x + dx, y + dy) for x, y in cells for dx in (-1, 0, 1) for dy in (-1, 0, 1)} - set(cells)


@pytest.mark.parametrize("template", ["rectangle", "octagon", "partition", "l_shape", "cross", "notched", "two_rooms"])
@pytest.mark.parametrize("seed", range(8))
def test_interior_walls(template, seed):
    config = cfg(room={"template": template, "interior_walls": 3, "wall_length": [3, 6]})
    room = build_room(config, random.Random(seed))
    assert len(room.interior_walls) == 3
    for seg in room.interior_walls:
        assert 3 <= len(seg) <= 6
        xs, ys = {x for x, _ in seg}, {y for _, y in seg}
        assert len(xs) == 1 or len(ys) == 1  # straight
        assert len(xs) * len(ys) == len(seg) or len(xs) + len(ys) - 1 == len(seg)  # no gaps
        assert all(room.terrain[y][x] is Terrain.WALL for x, y in seg)
    # every floor square can be reached: no sealed pockets
    assert _reachable(room, room.entry) == _floor(room)
    # a one-square gap around each segment, except a spur's end against the outer wall
    door_cells = {p for cells in room.doors.values() for p in cells}
    for i, seg in enumerate(room.interior_walls):
        others = {p for j, s in enumerate(room.interior_walls) if j != i for p in s}
        assert not _ring(seg) & others
        assert not _ring(seg) & ({room.entry} | door_cells)
        touching = [p for p in _ring(seg) if room.terrain[p[1]][p[0]] is not Terrain.FLOOR and p not in others]
        border = [p for p in touching if p[0] in (0, room.width - 1) or p[1] in (0, room.height - 1)]
        assert touching == border  # only the outer wall, never a cut corner or the partition
        assert len(border) in (0, 3)  # free-standing, or a spur meeting the wall end-on


def test_interior_walls_are_deterministic_and_off_by_default():
    config = cfg(room={"interior_walls": 4})
    a, b = build_room(config, random.Random(5)), build_room(config, random.Random(5))
    assert a.interior_walls == b.interior_walls
    assert build_room(cfg(room={"interior_walls": 0}), random.Random(5)).interior_walls == []


@pytest.mark.parametrize(
    "room, words",
    [({"interior_walls": -1}, "interior_walls"), ({"wall_length": [5, 3]}, "wall_length"),
     ({"wall_length": [1, 3]}, "wall_length"), ({"interior_walls": 2, "wall_length": [3, 30]}, "wall_length")],
)
def test_bad_interior_wall_settings(room, words):
    with pytest.raises(ConfigError, match=words):
        cfg(room=room)


# ---- generator ---------------------------------------------------------------------------

FAST = cfg(room={"interior_walls": 3}, difficulty={"min_actions": 4, "max_actions": 16, "min_mirrors_in_solution": 2, "max_attempts": 400})


# ---- spread ------------------------------------------------------------------------------

SPREAD_ROOM = [
    "#########",
    "#@......#",
    "#.......#",
    "#.......#",
    "#.......#",
    "#########",
]


def test_beam_spread_is_the_smaller_share_of_rows_and_columns_the_beam_crosses():
    board = parse_ascii("\n".join(SPREAD_ROOM))
    # the inside is 7 columns by 4 rows
    straight = [(x, 1) for x in range(1, 8)]  # all the columns, one row
    assert beam_spread(board, straight) == pytest.approx(1 / 4)
    bent = straight + [(7, y) for y in range(1, 5)]  # then down the whole east side
    assert beam_spread(board, bent) == pytest.approx(1.0)
    half = [(x, 2) for x in range(1, 5)] + [(4, 3)]  # 4 of 7 columns, 2 of 4 rows
    assert beam_spread(board, half) == pytest.approx(min(4 / 7, 2 / 4))
    assert beam_spread(board, []) == 0
    # cells in the wall (the beam source, a crystal) don't widen it
    assert beam_spread(board, [(0, 1), (1, 1), (8, 1)]) == pytest.approx(min(1 / 7, 1 / 4))


# fewest_mirrors: the fewest movable mirrors that could light the target, put anywhere a mirror can stand
@pytest.mark.parametrize("rows, pieces, n", [
    (["#####", "#@..#", ">...*", "#####"], {"E3": {"crystals": [{"role": "target", "faces": "E"}]}}, 0),
    (["###*#", "#@..#", ">...#", "#####"], {"D1": {"crystals": [{"role": "target", "faces": "N"}]}}, 1),
    # a winding corridor: east, north, west, south, west, north = five turns
    (["#*#####", "#@#...#", "#.#.#.#", "#...#.#", "#####.#", "#>....#", "#######"],
     {"B1": {"crystals": [{"role": "target", "faces": "N"}]}}, 5),
    # a fixed mirror turns the beam for free
    (["###*#", "#@..#", ">..a#", "#####"], {"D1": {"crystals": [{"role": "target", "faces": "N"}]}, "a": {"facing": "NW", "kind": "static"}}, 0),
    # movable mirrors don't count: they can be moved
    (["###*#", "#@..#", ">.A.#", "#####"], {"D1": {"crystals": [{"role": "target", "faces": "N"}]}, "A": {"facing": "SE"}}, 1),
    # no way at all
    (["#*###", "#o..#", "#@..#", ">...#", "#####"], {"B1": {"crystals": [{"role": "target", "faces": "N"}]}}, None),
])
def test_fewest_mirrors(rows, pieces, n):
    assert fewest_mirrors(parse_ascii("\n".join(rows), pieces)) == n


IDLE_ROOM = [
    "##########",
    "#@.......#",
    ">.A.....o#",
    "#........#",
    "#.....o..#",
    "#........#",
    "#_......=#",
    "##*#######",
]
IDLE_PIECES = {"A": {"facing": "SW"}, "C8": {"crystals": [{"role": "target", "faces": "S"}]}}


def test_idle_terrain_is_what_no_beam_or_push_comes_near():
    board = parse_ascii("\n".join(IDLE_ROOM), IDLE_PIECES)
    # the beam runs B3-C3, turns at A (C3) and runs down column C to the target: the pit at B7
    # is next to it; the pillars at I3 and G5 and the glass at I7 are nowhere near
    assert set(idle_cells(board, [])) == {(8, 2), (6, 4), (8, 6)}
    # a mirror pushed along row 5 brings the pillar at G5 into play
    moved = board.with_mirror("A", pos=(5, 4))
    assert set(idle_cells(moved, [])) >= {(8, 6)}


def test_default_spread_and_a_spread_room():
    assert load_config(DEFAULT).difficulty.min_spread == 0.5
    config = replace(FAST, difficulty=replace(FAST.difficulty, min_spread=0.6))
    for seed in (1, 2, 3):
        p = generate(config, seed)
        final = p.final_board()
        assert beam_spread(final, trace(final).cells) >= 0.6


@pytest.mark.slow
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
    assert search_goal_configs(board, p.rules, max_nodes=GOAL_NODES).configs  # the generator's own budget
    # the start does not win, light a target or set off a trap
    start = trace(board)
    assert not start.lit and not start.triggered
    assert board.entry not in start.cells  # the party doesn't walk in through the beam
    # cost in range, proven cheapest
    d = config.difficulty
    assert d.min_actions <= p.cost <= d.max_actions
    assert p.party_size == d.party_size and p.speed == d.speed
    assert d.min_rounds <= p.rounds().rounds <= d.max_rounds
    assert p.proven_cheapest
    # the requested pieces are there
    movable = [m for m in board.mirrors.values() if m.kind == "movable"]
    assert len(movable) == config.pieces.movable_mirrors
    pillars = sum(row.count(Terrain.PILLAR) for row in board.terrain)
    assert pillars == config.pieces.pillars
    traps = [c for c in board.crystals if c.role == "trap" and len(c.faces) == 4]
    assert len(traps) == config.pieces.trap_crystals
    assert len(board.filters) == config.pieces.filters  # none hidden under a mirror
    # enough mirrors really steer the beam in the solution
    on_beam = [m for m in final.mirrors.values() if m.kind in ("movable", "track") and m.pos in end.cells]
    assert len(on_beam) >= d.min_mirrors_in_solution
    # the solved beam spreads across the room, not along one edge
    assert beam_spread(final, end.cells) >= d.min_spread
    # no shortcut: however the mirrors are placed, the target needs at least min_bends of them
    if len(board.emitters) == 1 and len(board.crystals_at) and not board.splitters:
        assert fewest_mirrors(board) >= d.min_bends
    # the party has to push or turn several mirrors, not one or two
    assert len({a.mirror_id for a in p.plan}) >= d.min_moved_mirrors
    # every pit, glass wall and pillar plays a part (review 2026-12-16: "fun terrain but nothing done with it")
    assert not idle_terrain(p)
    # a locked exit: every target opens the same door, which is not the entry door.
    # An open room: no target opens anything.
    entry_door = next(did for did, cells in board.doors.items() if any(abs(board.entry[0] - x) + abs(board.entry[1] - y) == 1 for x, y in cells))
    exits = {c.opens for c in board.crystals if c.role == "target"}
    if config.room.exit_door == "open":
        assert exits == {None}
    elif config.room.exit_door == "locked":
        assert len(exits) == 1 and None not in exits and entry_door not in exits and exits <= set(board.doors)
    else:
        assert exits == {None} or (len(exits) == 1 and entry_door not in exits and exits <= set(board.doors))
    # interior walls really are there: count solid squares inside the outer wall
    # (crystals and the beam source sit on wall squares, so count those too)
    def inner_solid(terrain, extra=()):
        h, w = len(terrain), len(terrain[0])
        solid = {(x, y) for y in range(h) for x in range(w) if terrain[y][x] is Terrain.WALL} | set(extra)
        return sum(1 for x, y in solid if 0 < x < w - 1 and 0 < y < h - 1)
    on_walls = [c.pos for c in board.crystals] + [e.pos for e in board.emitters]
    added = config.room.interior_walls * config.room.wall_length[0]
    if config.room.template in ("rectangle", "octagon", "partition"):  # shapes that come out the same every time
        bare = build_room(replace(config, room=replace(config.room, interior_walls=0)), random.Random(0))
        assert inner_solid(board.terrain, on_walls) >= inner_solid(bare.terrain) + added
    else:  # a random shape: the strict check is test_interior_walls
        assert inner_solid(board.terrain, on_walls) >= added


@pytest.mark.parametrize("template, exit_door", [("octagon", "locked"), ("rectangle", "open"), ("partition", "either"),
                                                  ("l_shape", "either"), ("cross", "locked"), ("notched", "open"),
                                                  ("two_rooms", "either")])
def test_generated_puzzles_keep_every_invariant(template, exit_door):
    config = replace(FAST, room=replace(FAST.room, template=template, exit_door=exit_door))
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


def test_push_estimate_counts_pushes_and_turns_to_put_each_mirror_back():
    from mirrorgen.generator import push_estimate
    from mirrorgen.geometry import Diag

    rows = ["#######", "#@....#", ">.....#", "#..A..#", "#.....#", "#######"]
    board = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}})
    # A at D4 must go back to D3 (one push north from D5) facing SE (one quarter turn)
    assert push_estimate(board, {"A": ((3, 2), Diag.SE)}) == 2
    assert push_estimate(board, {"A": ((3, 3), Diag.NE)}) == 0


# --- loosening (user, 2026-12-17: "if we can't find a room in 250, we should loosen something") --


def test_loosening_strips_optional_elements_and_never_the_difficulty():
    from mirrorgen.generator import _loosen

    config = cfg(difficulty={"min_near_misses": 6, "min_actions": 12, "max_actions": 30}, room={"interior_walls": 1},
                 pieces={"pillars": 2})
    looser, what = _loosen(config, "too few near misses")
    assert looser.room.interior_walls == 0 and "walls" in what.lower()
    looser, what = _loosen(looser, "too easy")
    assert looser.pieces.pillars == 1
    while (got := _loosen(looser, "too few near misses")) is not None:
        looser = got[0]
    # nothing optional left: the difficulty asked for is untouched
    assert (looser.difficulty.min_near_misses, looser.difficulty.min_actions) == (6, 12)
    assert looser.pieces.trap_crystals == config.pieces.trap_crystals


def test_with_nothing_optional_left_the_generator_fails_rather_than_go_easy():
    relaxed = []
    config = cfg(difficulty={"min_near_misses": 20, "max_attempts": 60, "relax_after": 10})  # 20: never met
    with pytest.raises(GenerationFailed):
        generate(config, 1, relaxed=relaxed)
    assert relaxed and not any("near misses" in r.lower() for r in relaxed)


def test_relax_after_zero_never_loosens():
    config = cfg(difficulty={"min_actions": 60, "max_actions": 60, "max_attempts": 5, "relax_after": 0})
    with pytest.raises(GenerationFailed):
        generate(config, 1, relaxed=[])


def test_fast_boards_match_a_full_parse(monkeypatch):
    """_Layout.board swaps mirrors into a board parsed once; with CHECK_BOARDS every board it
    makes is compared with a full parse of the layout (it raises on any difference)."""
    import mirrorgen.generator as g

    monkeypatch.setattr(g, "CHECK_BOARDS", True)
    config = replace(FAST, pieces=replace(FAST.pieces, trap_crystals=2, glass=1, pits=1))
    check_invariants(generate(config, 1), config)
