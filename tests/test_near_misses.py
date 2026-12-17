"""Near misses: mirror layouts that look right until the end, then fail (review 2026-12-16:
"there should be several 'almost' solutions ... quite different in their initial steps").

A near miss is counted once per first bend (the square of the first mirror and the way it
sends the beam), so variations of the same idea count once. First bends that lead to a real
solution are not near misses.
"""

from mirrorgen.board import parse_ascii
from mirrorgen.geometry import Dir, label_to_pos
from mirrorgen.near_miss import deception_score, near_misses

c = label_to_pos

# The beam fires east along row 3; the target is in the bottom wall at E6. One mirror.
ROOM = [
    "#########",
    "#@......#",
    ">.......#",
    "#.....A.#",
    "#.......#",
    "####*####",
]


def board(rows=ROOM, faces="S", extra=None):
    pieces = {"A": {"facing": "NE"}, "E6": {"crystals": [{"role": "target", "faces": faces}]}, **(extra or {})}
    return parse_ascii("\n".join(rows), pieces)


def test_turning_down_next_to_the_target_just_misses():
    found = {(m.first, m.turn, m.kind) for m in near_misses(board())}
    # turning south at D3 or F3 ends the beam at D5 or F5, 2 squares from the target
    assert found == {(c(x), Dir.S, "misses") for x in ("D3", "F3")}
    assert deception_score(board()) == 2  # D3 and F3 are not neighbours


def test_the_real_first_bend_is_not_a_near_miss():
    assert c("E3") not in {m.first for m in near_misses(board())}


def test_arriving_on_the_wrong_side():
    # a target lit only from below can't be lit from above
    found = {(m.first, m.kind) for m in near_misses(board(faces="N"))}
    assert (c("E3"), "wrong side") in found


def test_a_route_one_mirror_too_long():
    rows = ["#########", "#@......#", ">.......#", "#.......#", "*......A#", "#########"]
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "A5": {"crystals": [{"role": "target", "faces": "W"}]}})
    misses = near_misses(b)
    # down and back west reaches the target, but that takes two mirrors and the room has one
    assert {m.first for m in misses if m.kind == "one short"} == {c(x + "3") for x in "BCDEFGH"}


def test_the_mirror_would_have_to_stand_in_a_pit():
    rows = list(ROOM)
    rows[2] = ">..._...#"  # a pit at E3, where the one mirror would have to go
    found = {(m.first, m.kind) for m in near_misses(board(rows))}
    assert (c("E3"), "no stand") in found


def test_rooms_with_two_beams_have_no_score():
    rows = ["#########", "#@......#", ">.......#", "#.......#", ">......A#", "####*####"]
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "E6": {"crystals": [{"role": "target", "faces": "S"}]}})
    assert deception_score(b) is None


def test_a_bend_the_party_cannot_push_a_mirror_into_is_a_near_miss():
    rows = list(ROOM)
    rows[3], rows[4] = "#.......#", "#......A#"  # A is stuck in the corner at H5
    found = {(m.first, m.turn, m.kind) for m in near_misses(board(rows))}
    assert (c("E3"), Dir.S, "can't push") in found


def test_a_mirror_that_can_be_pushed_there_is_a_real_solution():
    assert c("E3") not in {m.first for m in near_misses(board())}


# --- turning other routes into near misses ------------------------------------------------

from mirrorgen.near_miss import plant_lures, real_routes


def test_real_routes_lists_each_working_first_bend_with_its_turns():
    routes = real_routes(board())
    assert routes == {(c("E3"), Dir.S): [c("E3")]}


def test_a_pit_on_the_last_turn_of_another_route_makes_it_a_near_miss():
    # a wide room: many first bends work with two mirrors
    rows = ["##########", "#@.......#", ">........#", "#........#", "#.....AB.#", "#........#", "#####*####"]
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "B": {"facing": "NE"},
                                      "F7": {"crystals": [{"role": "target", "faces": "S"}]}})
    keep = {c("F3")}  # the real solution's mirror squares stay clear
    before = deception_score(b)
    pits = plant_lures(b, keep, want=3, rng=__import__("random").Random(1))
    rows2 = [list(r) for r in rows]
    for x, y in pits:
        assert (x, y) not in keep
        rows2[y][x] = "_"
    after = parse_ascii("\n".join("".join(r) for r in rows2), {"A": {"facing": "NE"}, "B": {"facing": "NE"},
                                                                "F7": {"crystals": [{"role": "target", "faces": "S"}]}})
    assert (c("F3"), Dir.S) in real_routes(after)  # still solvable the intended way
    assert deception_score(after) >= min(before + len(pits), 3)


def test_neighbouring_bends_that_fail_the_same_way_are_one_idea():
    rows = ["#########", "#@......#", ">.......#", "#.......#", "*.....A.#", "#########"]
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "A5": {"crystals": [{"role": "target", "faces": "W"}]}})
    # turning south anywhere along row 3 is "one short": one idea; turning north fails another way
    assert sum(1 for m in near_misses(b) if m.kind == "one short") == 7
    assert deception_score(b) <= 2


# --- difficulty by reasoning (agreed with the user 2026-12-17) -----------------------------
# Easy: working from the light source one redirect at a time solves it, and no trap goes off.
# Medium: 2-3 near misses that only fail after a few mirrors. Hard/Brutal: more of them, and
# the plain step-by-step approach must fail (the first idea is not the answer).

from mirrorgen.near_miss import first_idea


def test_a_near_miss_knows_how_many_mirrors_go_in_before_it_fails():
    # one mirror: turning south at D3 or F3 fails as soon as that mirror is placed
    assert {m.depth for m in near_misses(board())} == {1}
    assert deception_score(board(), min_depth=2) == 0


def test_a_wrong_side_found_only_after_two_mirrors():
    rows = ["#########", "#@....AB#", ">.......#", "#.......#", "*.......#", "#########"]
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "B": {"facing": "NE"},
                                      "A5": {"crystals": [{"role": "target", "faces": "S"}]}})
    late = [m for m in near_misses(b) if m.kind == "wrong side"]
    assert late and {m.depth for m in late} == {2}  # down, then west into the target's back
    assert deception_score(b, min_depth=2) >= 1


def test_the_first_idea_from_the_light_source():
    # along the beam from the source: D3 (a near miss that fails at once) comes before E3 (real)
    assert first_idea(board(), min_depth=1) == "near miss"
    # counting only near misses that fail after 2+ mirrors, the first idea is the real one
    assert first_idea(board(), min_depth=2) == "real"


# ---- working backwards from the target (review 2026-12-17: "solved it from the target") ----

def test_the_reversed_room_fires_from_the_target_at_the_source():
    from mirrorgen.near_miss import reversed_boards

    (rev,) = reversed_boards(board())
    (e,) = rev.emitters
    assert e.pos == c("E6") and e.dir == Dir.N  # lit from above (beam going S): fire back north
    (t,) = [x for x in rev.crystals if x.role == "target"]
    assert t.pos == c("A3") and t.faces == frozenset({Dir.W})  # the source fired east: arrive going west


def test_a_target_lit_from_two_sides_gives_two_reversed_rooms():
    from mirrorgen.near_miss import reversed_boards

    rows = list(ROOM)
    rows[4] = "#...*...#"  # a target standing free mid-room at E5
    rows[5] = "#.......#"
    rows.append("#########")
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "E5": {"crystals": [{"role": "target", "faces": "SN"}]}})
    assert {r.emitters[0].dir for r in reversed_boards(b)} == {Dir.N, Dir.S}


def test_working_back_from_the_target_first_meets_a_near_miss():
    from mirrorgen.near_miss import backward_idea

    # back from E6 going north, the first square (E5) turned west ends the beam 2 squares from
    # the source: a near miss before the real bend at E3
    assert backward_idea(board()) == "near miss"


def test_working_back_is_real_when_the_first_square_back_works():
    from mirrorgen.near_miss import backward_idea

    rows = ["#########", "#@......#", "#.....A.#", ">.......#", "####*####"]  # E4 is the first square back
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "E5": {"crystals": [{"role": "target", "faces": "S"}]}})
    assert backward_idea(b) == "real"


# ---- colour (review 2026-12-17: glass the beam passes anyway decides nothing) ----------------

def test_a_route_that_misses_the_stained_glass_is_a_wrong_colour_near_miss():
    from mirrorgen.near_miss import real_routes

    # the target wants gold; the glass is at E4, below the real bend at E3. Turning south at E3
    # passes it. A route that reaches E6 without the glass arrives green.
    rows = ["#########", "#@..B.C.#", ">.......#", "#..o..A.#", "#..o$...#", "#.......#", "####*####"]  # pillars keep column C from row 4 and 5
    pieces = {"A": {"facing": "NE"}, "B": {"facing": "NE"}, "C": {"facing": "NE"}, "E5": {"filter": "gold"},
              "E7": {"crystals": [{"role": "target", "faces": "S", "colour": "gold"}]}}
    b = parse_ascii("\n".join(rows), pieces)
    found = {(m.first, m.turn, m.kind) for m in near_misses(b)}
    # down column E from E3 passes the glass: real. Down at C3, east along row 6, south at E6:
    # 3 mirrors, and green
    assert (c("E3"), Dir.S) in real_routes(b)
    assert any(kind == "wrong colour" for _, _, kind in found)


def test_without_a_colour_the_same_route_is_real():
    from mirrorgen.near_miss import real_routes

    rows = ["#########", "#@..B.C.#", ">.......#", "#..o..A.#", "#..o....#", "#.......#", "####*####"]
    pieces = {"A": {"facing": "NE"}, "B": {"facing": "NE"}, "C": {"facing": "NE"}, "E7": {"crystals": [{"role": "target", "faces": "S"}]}}
    b = parse_ascii("\n".join(rows), pieces)
    assert not any(m.kind == "wrong colour" for m in near_misses(b))
    assert (c("C3"), Dir.S) in real_routes(b)


def test_working_back_follows_a_pivot_next_to_the_target():
    # review 2026-12-17 (room 50240): the target's only way in was a pivot mirror; turning it
    # gave the route away, but the check stopped at the pivot and saw no ideas at all
    from mirrorgen.near_miss import backward_idea, reversed_boards

    rows = ["#########", "#@......#", "#.....A.#", ">.......#", "####....#", "#...P*###", "#########"]  # E5 turned west hits D5, far from the source
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "P": {"facing": "NE", "kind": "pivot"},
                                     "F6": {"crystals": [{"role": "target", "faces": "E"}]}})
    dirs = {r.emitters[0].dir for r in reversed_boards(b)}
    assert Dir.N in dirs  # the pivot at E6 sends the reversed beam up column E
    assert backward_idea(b) == "real"  # E4 turned west reaches the source


def test_plant_lures_reports_the_routes_it_spoiled():
    rows = ["##########", "#@.......#", ">........#", "#........#", "#.....AB.#", "#........#", "#####*####"]
    b = parse_ascii("\n".join(rows), {"A": {"facing": "NE"}, "B": {"facing": "NE"},
                                      "F7": {"crystals": [{"role": "target", "faces": "S"}]}})
    routes: list = []
    pits = plant_lures(b, {c("F3")}, want=3, rng=__import__("random").Random(1), routes_out=routes)
    assert [t[-1] for t in routes] == pits  # each pit sits on the last turn of its route
