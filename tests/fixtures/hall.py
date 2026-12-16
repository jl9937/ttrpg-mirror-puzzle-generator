"""Golden fixture: the PDF's Hall of Mirrors (PLAN.md section 5.1)."""

HALL_MAP = "\n".join(
    [
        "#############%%########",
        "####.........@.....####",
        "##!.................!##",
        "##.......a........B..##",
        "#....o..#...o...o.....#",
        "#.......#.............#",
        "#..C....#.............#",
        "#.......*.........A..<#",
        "#..D....#.............#",
        "#.......#.............#",
        "#....o..#...o...o.....#",
        "##.......b...........##",
        "##!.................!##",
        "####...............####",
        "#############%%########",
    ]
)

HALL_PIECES = {
    "A": {"facing": "NE"},
    "B": {"facing": "SW"},
    "C": {"facing": "NW"},
    "D": {"facing": "SW"},
    "a": {"facing": "SE", "kind": "reflective_wall"},
    "b": {"facing": "NE", "kind": "reflective_wall"},
    "I8": {
        "crystals": [
            {"role": "target", "faces": "E"},
            {"role": "trap", "faces": "W"},
        ]
    },
    "doors": {"north": ["N1", "O1"], "south": ["N15", "O15"]},
}

# The PDF's solution layout: mirror id -> (cell label, facing).
HALL_PDF_SOLUTION = {
    "A": ("S8", "NE"),
    "B": ("S3", "SW"),
    "C": ("E3", "SE"),
    "D": ("E8", "NE"),
}
