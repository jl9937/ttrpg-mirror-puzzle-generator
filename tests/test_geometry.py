import pytest

from mirrorgen.geometry import Diag, Dir, label_to_pos, pos_to_label


def test_dir_vectors():
    assert (Dir.N.dx, Dir.N.dy) == (0, -1)
    assert (Dir.E.dx, Dir.E.dy) == (1, 0)
    assert (Dir.S.dx, Dir.S.dy) == (0, 1)
    assert (Dir.W.dx, Dir.W.dy) == (-1, 0)


@pytest.mark.parametrize(
    "d, rev, cw, ccw",
    [
        (Dir.N, Dir.S, Dir.E, Dir.W),
        (Dir.E, Dir.W, Dir.S, Dir.N),
        (Dir.S, Dir.N, Dir.W, Dir.E),
        (Dir.W, Dir.E, Dir.N, Dir.S),
    ],
)
def test_dir_reverse_cw_ccw(d, rev, cw, ccw):
    assert d.reverse is rev
    assert d.cw is cw
    assert d.ccw is ccw


def test_diag_components():
    assert Diag.NE.components == frozenset({Dir.N, Dir.E})
    assert Diag.NW.components == frozenset({Dir.N, Dir.W})
    assert Diag.SE.components == frozenset({Dir.S, Dir.E})
    assert Diag.SW.components == frozenset({Dir.S, Dir.W})


def test_diag_cw_cycles_through_all_four():
    seen = [Diag.NE]
    for _ in range(4):
        seen.append(seen[-1].cw)
    assert seen == [Diag.NE, Diag.SE, Diag.SW, Diag.NW, Diag.NE]


def test_diag_ccw_is_inverse_of_cw():
    for d in Diag:
        assert d.cw.ccw is d
        assert d.ccw.cw is d


@pytest.mark.parametrize(
    "label, pos",
    [
        ("A1", (0, 0)),
        ("W15", (22, 14)),
        ("Z1", (25, 0)),
        ("AA1", (26, 0)),
        ("AB2", (27, 1)),
        ("I8", (8, 7)),
    ],
)
def test_label_round_trip(label, pos):
    assert label_to_pos(label) == pos
    assert pos_to_label(pos) == label


def test_label_accepts_lowercase():
    assert label_to_pos("i8") == (8, 7)
    assert label_to_pos("aa1") == (26, 0)


@pytest.mark.parametrize("bad", ["A0", "1A", "", "A", "7", "A-1", "A1B", "A 1"])
def test_bad_labels_raise(bad):
    with pytest.raises(ValueError):
        label_to_pos(bad)
