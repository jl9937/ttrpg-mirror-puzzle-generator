"""Command line: `python -m mirrorgen generate --config configs/default.toml`."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from mirrorgen.config import ConfigError, load_config
from mirrorgen.generator import GenerationFailed, generate
from mirrorgen.output import write_index, write_puzzle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mirrorgen",
        description="Generate laser-and-mirror room puzzles for a tabletop RPG.",
    )
    sub = parser.add_subparsers(dest="command")
    gen = sub.add_parser("generate", help="generate puzzles from a config file")
    gen.add_argument("--config", required=True, type=Path, help="TOML settings file")
    gen.add_argument("--seed", type=int, help="first seed (default: the config's seed)")
    gen.add_argument("--count", type=int, help="how many puzzles (default: the config's count)")
    gen.add_argument("--out", type=Path, default=Path("out"), help="output folder (default: out)")
    idx = sub.add_parser("index", help="write index.html showing every puzzle in a folder")
    idx.add_argument("folder", type=Path, nargs="?", default=Path("out"))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "index":
        print(write_index(args.folder))
        return 0
    if args.command != "generate":
        parser.print_help()
        return 0
    try:
        config = load_config(args.config)
    except (ConfigError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    first = config.seed if args.seed is None else args.seed
    count = config.count if args.count is None else args.count
    failed = 0
    for seed in range(first, first + count):
        start = time.perf_counter()
        try:
            puzzle = generate(config, seed)
        except GenerationFailed as e:
            print(f"seed {seed}: {e}", file=sys.stderr)
            failed += 1
            continue
        folder = write_puzzle(puzzle, args.out)
        print(f"{folder}: {puzzle.cost} actions ({puzzle.pushes} pushes) in {time.perf_counter() - start:.1f}s")
    print(write_index(args.out))
    return 1 if failed else 0
