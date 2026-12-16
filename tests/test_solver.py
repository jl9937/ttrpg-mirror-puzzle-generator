import time
from dataclasses import replace

import pytest

from mirrorgen.beam import is_solved, trace
from mirrorgen.board import Terrain, parse_ascii
from mirrorgen.geometry import Diag, Dir, label_to_pos
from mirrorgen.rules import Rules
from mirrorgen.solver import GoalConfig, find_goal_configs, search_goal_configs
from tests.fixtures.hall import HALL_MAP, HALL_PDF_SOLUTION, HALL_PIECES

c = label_to_pos


def apply_config(board, config):
    """Independent re-application of a goal config to the starting board."""
    for mid, (pos, facing) in config.placements.items():
        board = board.with_mirror(mid, pos=pos, facing=facing)
    return board


def assert_valid(board, configs, rules=None):
    """Every config really wins (re-traced independently) and is physically sane."""
    rules = rules or Rules()
    movable = {m.id: m for m in board.mirrors.values() if m.kind in ("movable", "track")}
    for cfg in configs:
        assert set(cfg.placements) == set(movable)  # every movable/track mirror has a place
        final = apply_config(board, cfg)
        assert is_solved(final, rules, cfg.plates_held), cfg
        positions = [pos for pos, _ in cfg.placements.values()]
        assert len(set(positions)) == len(positions)  # nobody shares a cell
        for mid, (pos, _) in cfg.placements.items():
            m = movable[mid]
            assert board.can_hold_mirror(pos), (mid, pos)
            if m.kind == "track":
                assert pos in m.track
        assert cfg.lower_bound_cost >= 0


def mirrors_touched(board, cfg, rules=None):
    final = apply_config(board, cfg).apply_plates(cfg.plates_held)
    cells = trace(final).cells
    return sum(1 for m in final.mirrors.values() if m.pos in cells)


def mk(rows, pieces=None):
    return parse_ascii("\n".join(rows), pieces)


# ---- trivial and small rooms ---------------------------------------------------------


def test_emitter_aimed_at_target_needs_no_mirrors():
    board = mk(["@>..*"], {"E1": {"crystals": [{"role": "target", "faces": "E"}]}})
    assert find_goal_configs(board) == [GoalConfig({}, frozenset(), 0)]


def test_unneeded_mirror_stays_put_at_zero_cost():
    board = mk(["@>..*", ".....", "..A.."], {"E1": {"crystals": [{"role": "target", "faces": "E"}]}, "A": {"facing": "NE"}})
    configs = find_goal_configs(board)
    assert configs == [GoalConfig({"A": (c("C3"), Diag.NE)}, frozenset(), 0)]
    assert_valid(board, configs)


L_ROOM = [
    "#######",
    "#>....#",
    "#.....#",
    "#@.A..#",
    "#.....#",
    "###*###",
]
L_PIECES = {"A": {"facing": "NE"}, "D6": {"crystals": [{"role": "target", "faces": "S"}]}}


def test_l_shaped_room_needs_one_mirror_with_the_right_facing():
    board = mk(L_ROOM, L_PIECES)
    configs = find_goal_configs(board)
    assert [cfg.placements for cfg in configs] == [{"A": (c("D2"), Diag.SW)}]
    assert_valid(board, configs)
    assert configs[0].plates_held == frozenset()
    # 2 pushes north from D4 to D2, and 2 quarter turns from NE to SW
    assert configs[0].lower_bound_cost == 4


GO_ROUND = [
    "#########",
    "#.......#",
    "#..*...<#",
    "#.ABCD..#",
    "#@......#",
    "#########",
]
GO_ROUND_PIECES = {m: {"facing": "NE"} for m in "ABCD"} | {
    "D3": {"crystals": [{"role": "target", "faces": "E"}]}
}


def test_target_that_only_accepts_from_the_west_needs_a_detour():
    board = mk(GO_ROUND, GO_ROUND_PIECES)
    configs = find_goal_configs(board)
    assert configs
    assert_valid(board, configs)
    assert min(mirrors_touched(board, cfg) for cfg in configs) >= 2


def test_target_walled_in_by_pillars_has_no_solution_and_is_quick():
    rows = [
        "#######",
        "#..o..#",
        "#.o*o.#",
        "#@.o..#",
        "#>....#",
        "#.A...#",
        "#######",
    ]
    board = mk(rows, {"A": {"facing": "NE"}, "D3": {"crystals": [{"role": "target", "faces": "ENSW"}]}})
    start = time.perf_counter()
    assert find_goal_configs(board) == []
    assert time.perf_counter() - start < 1


# ---- what a mirror may stand on ---------------------------------------------------------

HAZARD_ROOM = [
    "###########",
    "#>...H....#",
    "#..ABC....#",
    "#@........#",
    "#####*#####",
]


# (A mirror may now stand on a plate, and fall into a pit: see test_pits_and_plates.py.)
@pytest.mark.parametrize("hazard", ["_", "=", "$", "&", "%"], ids=["pit", "glass", "filter", "platform", "door"])
def test_never_places_a_mirror_on_a_hazard(hazard):
    rows = [r.replace("H", hazard) for r in HAZARD_ROOM]
    pieces = {
        "A": {"facing": "NE"},
        "B": {"facing": "NE"},
        "C": {"facing": "NE"},
        "F5": {"crystals": [{"role": "target", "faces": "S"}]},
        "F2": {"filter": "red"},
    }
    board = mk(rows, pieces)
    configs = find_goal_configs(board)
    assert configs  # the three-mirror detour around the hazard exists
    assert_valid(board, configs)
    for cfg in configs:
        assert c("F2") not in [pos for pos, _ in cfg.placements.values()]
        assert mirrors_touched(board, cfg) <= 3


def test_never_places_on_the_emitter_or_crystal_or_party_entry_cell_is_invalid():
    board = mk(L_ROOM, L_PIECES)
    for cfg in find_goal_configs(board):
        for pos, _ in cfg.placements.values():
            assert board.terrain_at(pos) is Terrain.FLOOR
            assert pos not in board.emitter_at and pos not in board.crystals_at


TRACK_ROOM = [
    "#######",
    "#>.T..#",
    "#@....#",
    "#.....#",
    "####*##",
]


def track_board(track):
    pieces = {
        "T": {"facing": "NE", "kind": "track", "track": track},
        "E5": {"crystals": [{"role": "target", "faces": "S"}]},
    }
    return mk(TRACK_ROOM, pieces)


def test_track_mirror_is_placed_on_its_track():
    board = track_board(["C2", "D2", "E2"])
    configs = find_goal_configs(board)
    assert [cfg.placements for cfg in configs] == [{"T": (c("E2"), Diag.SW)}]
    assert_valid(board, configs)


def test_track_mirror_that_cannot_reach_the_turning_cell_gives_no_solution():
    assert find_goal_configs(track_board(["C2", "D2"])) == []


# ---- leftover mirrors -------------------------------------------------------------------------

PARKING_ROOM = [
    "#######",
    "#>....#",
    "#.....#",
    "#@.BA.#",
    "#.....#",
    "###*###",
]


def test_a_leftover_mirror_in_the_beam_is_parked_elsewhere():
    pieces = {
        "A": {"facing": "NE"},
        "B": {"facing": "NE"},
        "D6": {"crystals": [{"role": "target", "faces": "S"}]},
    }
    board = mk(PARKING_ROOM, pieces)
    configs = find_goal_configs(board)
    assert len(configs) == 2
    assert_valid(board, configs)
    b_start = board.mirrors["B"].pos
    first, second = configs  # cheapest first
    # cheapest: B (already in the beam's column) takes the turning cell and A stays put
    assert first.placements["B"][0] == c("D2")
    assert first.placements["A"][0] == board.mirrors["A"].pos
    # otherwise A takes it, and B, which sits in the final beam, must be parked elsewhere
    assert second.placements["A"][0] == c("D2")
    assert second.placements["B"][0] != b_start
    assert first.lower_bound_cost < second.lower_bound_cost


# ---- plates, splitters, blocking ------------------------------------------------------------------


def plate_board():
    text = ["@....", ">+a..", "..*.."]
    pieces = {
        "a": {"facing": "SE"},
        "B2": {"plate": [{"rotate_mirror": "a"}]},
        "C3": {"crystals": [{"role": "target", "faces": "S"}]},
    }
    return mk(text, pieces)


def test_plate_needed_to_rotate_a_static_mirror():
    board = plate_board()
    configs = find_goal_configs(board)
    assert configs == [GoalConfig({}, frozenset({"B2"}), 0)]
    assert_valid(board, configs)


def test_plate_solution_needs_a_player_slot():
    assert find_goal_configs(plate_board(), Rules(max_players_on_plates=0)) == []


SPLIT_ROOM = [
    "#####*###",
    "#.......#",
    "#.A.....#",
    "#..../.<#",
    "#@......#",
    "#..b.c..#",
    "#########",
]
SPLIT_PIECES = {
    "A": {"facing": "NE"},
    "b": {"facing": "NE"},
    "c": {"facing": "NW"},
    "F1": {"crystals": [{"role": "target", "faces": "N"}]},
}


def test_one_mirror_hit_from_both_accepting_sides_by_two_splitter_branches():
    board = mk(SPLIT_ROOM, SPLIT_PIECES)
    configs = find_goal_configs(board)
    assert [cfg.placements for cfg in configs] == [{"A": (c("D4"), Diag.SE)}]
    assert_valid(board, configs)
    final = apply_config(board, configs[0])
    arriving = {s.dir for s in trace(final).segments if s.end == c("D4")}
    assert arriving == {Dir.W, Dir.N}  # the splitter's two branches reach A from east and from south


BLOCK_ROOM = [
    "###!###",
    "!.....!",
    "!.A...!",
    ">../..*",
    "#@....#",
    "#######",
]
BLOCK_PIECES = {"A": {"facing": "SE"}, "G4": {"crystals": [{"role": "target", "faces": "E"}]}}


def test_blocking_placement_stops_a_splitter_branch_heading_for_a_trap():
    board = mk(BLOCK_ROOM, BLOCK_PIECES)
    configs = find_goal_configs(board)  # splitter present, so blocking placements are on by default
    assert configs
    assert_valid(board, configs)
    assert all(cfg.placements["A"][0] in (c("D2"), c("D3")) for cfg in configs)
    assert find_goal_configs(board, Rules(allow_blocking_placements=False)) == []


def test_pull_rule_drops_the_push_distance_bound():
    board = mk(L_ROOM, L_PIECES)
    (cfg,) = find_goal_configs(board, Rules(allow_pull=True))
    assert cfg.lower_bound_cost == 2  # only the two quarter turns are certain


# ---- Hall -------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def hall():
    return parse_ascii(HALL_MAP, HALL_PIECES)


@pytest.fixture(scope="module")
def hall_configs(hall):
    return find_goal_configs(hall)


def test_hall_has_independently_verified_solutions(hall, hall_configs):
    assert hall_configs
    assert_valid(hall, hall_configs)


def test_hall_results_contain_the_pdf_solution(hall_configs):
    pdf = {mid: (c(label), Diag[facing]) for mid, (label, facing) in HALL_PDF_SOLUTION.items()}
    assert any(cfg.placements == pdf for cfg in hall_configs)
    best = min(cfg.lower_bound_cost for cfg in hall_configs)
    assert best <= 12  # the PDF solution costs 8 pushes + 4 turns


def test_hall_results_are_sorted_by_lower_bound(hall_configs):
    costs = [cfg.lower_bound_cost for cfg in hall_configs]
    assert costs == sorted(costs)


def test_hall_search_is_deterministic(hall, hall_configs):
    assert find_goal_configs(hall) == hall_configs


def test_hall_search_is_fast(hall):
    start = time.perf_counter()
    find_goal_configs(hall)
    assert time.perf_counter() - start < 2


def test_node_limit_stops_the_search_without_error(hall):
    assert isinstance(find_goal_configs(hall, max_nodes=5), list)


def test_goal_search_reports_that_it_finished(hall, hall_configs):
    result = search_goal_configs(hall)
    assert result.complete
    assert result.configs == hall_configs


def test_goal_search_reports_when_the_node_limit_cut_it_short(hall):
    result = search_goal_configs(hall, max_nodes=5)
    assert not result.complete
    assert result.configs == find_goal_configs(hall, max_nodes=5)
