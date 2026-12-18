"""A small map that uses every piece of the ASCII format."""

SINK_MAP = "\n".join(
    [
        "###########",
        "#@..>.....#",
        "#.A.E.$..%#",
        "#a..+.&.o.#",
        "#..=_.\\.s.#",
        "#.*..!./..#",
        "###########",
    ]
)

SINK_PIECES = {
    "A": {"facing": "NE"},
    "E": {"facing": "SW", "kind": "track", "track": ["D3", "E3", "F3"]},
    "a": {"facing": "SE"},
    "s": {"facing": "NW", "kind": "static"},
    "C6": {"crystals": [{"role": "target", "faces": "EN", "colour": "red", "opens": "north"}]},
    "G3": {"filter": "red"},
    "G4": {"platform": "raised"},
    "E4": {"plate": [{"rotate_mirror": "a"}, {"open_door": "north"}]},
    "enemies": [{"pos": "C2", "kind": "ghoul"}],  # dropped 2026-12-18: old files still load
    "doors": {"north": ["J3"]},
}
