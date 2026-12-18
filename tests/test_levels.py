"""Random rooms by difficulty (user, 2026-12-17): the page asks for a difficulty (Easy, Medium,
Hard: the old Medium, Hard and Brutal), a length in combat rounds and the party size, and every
Generate makes a new room with random settings that suit the difficulty."""

import pytest

from mirrorgen.config import parse_config
from mirrorgen.levels import LENGTHS, LEVELS, generate_level, level_settings
from tests.test_generator import check_invariants


def test_three_difficulties_shifted_down_one():
    assert list(LEVELS) == ["Easy", "Medium", "Hard"]
    assert LEVELS["Easy"]["min_near_misses"] == 2 and LEVELS["Easy"]["max_near_misses"] == 3  # the old Medium
    assert LEVELS["Medium"]["step_by_step"] == "fails" and LEVELS["Medium"]["near_miss_depth"] == 2  # the old Hard
    assert LEVELS["Hard"]["near_miss_depth"] == 3 and LEVELS["Hard"]["order_traps"] >= 1  # the old Brutal (2 since the designed rooms)


def test_hard_uses_the_designed_rooms():
    # prototype, 2026-12-17: deception by design, not by chance
    assert LEVELS["Hard"]["design"] is True and LEVELS["Hard"]["order_traps"] == 2
    assert not LEVELS["Easy"].get("design") and not LEVELS["Medium"].get("design")


def test_hard_has_a_spare_pivot_mirror():
    # review of room 50344 (2026-12-17): "you have to use most of the mirrors", so it's easy.
    # The user: spares shouldn't be free movers but on tracks, or turn only: options to rule out.
    # (a spare on a track made Hard rooms too rare: see levels.py)
    for s in range(1, 21):
        p = level_settings("Hard", "Normal", 4, s)["pieces"]
        assert p["movable_mirrors"] == 4 and p["spare_pivot_mirrors"] == 1 and p["spare_track_mirrors"] == 0


def test_hard_and_short_is_not_offered():
    # user, 2026-12-17: "I'm fine for hard and short to be disabled. it's a tough combo"
    from mirrorgen.levels import BLOCKED

    assert ("Hard", "Short") in BLOCKED
    with pytest.raises(ValueError):
        level_settings("Hard", "Short", 4, 1)


@pytest.mark.parametrize("level", list(LEVELS))
@pytest.mark.parametrize("length", list(LENGTHS))
@pytest.mark.parametrize("party", [1, 2, 4, 6])
def test_random_settings_are_valid_and_keep_the_choices(level, length, party):
    if (level, length) in {("Hard", "Short")}:
        return
    for seed in range(1, 21):
        raw = level_settings(level, length, party, seed)
        config = parse_config(raw)  # raises on anything invalid
        d = config.difficulty
        for key, value in {**LEVELS[level], **LENGTHS[length]}.items():
            assert getattr(d, key) == value, (seed, key)
        assert d.party_size == party
        assert config.rules.max_players_on_plates <= max(1, party - 1) or not (
            config.pieces.plates + config.pieces.platforms + config.pieces.gates)


def test_random_settings_spell_out_every_setting():
    from dataclasses import fields

    from mirrorgen.config import DifficultyConfig, PieceConfig, RoomConfig
    from mirrorgen.rules import Rules

    raw = level_settings("Medium", "Normal", 4, 1)
    for section, cls in (("room", RoomConfig), ("pieces", PieceConfig), ("rules", Rules), ("difficulty", DifficultyConfig)):
        assert {f.name for f in fields(cls)} <= set(raw[section]), section


def test_random_settings_vary():
    for level in LEVELS:
        draws = [level_settings(level, "Normal", 4, seed) for seed in range(1, 31)]
        shapes = {str(r["room"]["template"]) for r in draws}
        mixes = {tuple(sorted((k, v) for k, v in r["pieces"].items() if isinstance(v, int))) for r in draws}
        assert len(shapes) >= 4 and len(mixes) >= 10, level


def test_harder_levels_bring_more_to_think_about():
    def mean(level, key):
        return sum(level_settings(level, "Normal", 4, s)["pieces"].get(key, 0) for s in range(1, 41)) / 40

    assert mean("Easy", "trap_crystals") <= mean("Medium", "trap_crystals") < mean("Hard", "trap_crystals")
    assert all(level_settings("Hard", "Normal", 4, s)["pieces"]["decoy_mirrors"] == 1 for s in range(1, 11))
    assert all(level_settings("Easy", "Normal", 4, s)["pieces"]["decoy_mirrors"] == 0 for s in range(1, 11))


@pytest.mark.slow
@pytest.mark.parametrize("level", list(LEVELS))
def test_every_level_generates(level):
    for seed in (1, 2):
        puzzle, raw = generate_level(level, "Normal", 4, seed)
        check_invariants(puzzle, parse_config(raw))


def test_hard_keeps_no_answer_mirror_in_place():
    # review of room 196: an answer mirror already standing where it's needed made it easier
    assert level_settings("Hard", "Normal", 4, 1)["difficulty"]["keep_in_place"] == 0
