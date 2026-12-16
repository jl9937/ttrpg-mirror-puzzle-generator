# Mirror puzzle generator

Generates laser-and-mirror room puzzles for a tabletop RPG. The full spec and build order are in `PLAN.md`.

- Section 2 of `PLAN.md` (game rules) is the source of truth. If a rule is unclear or a test disagrees with it, stop and ask. Don't change the rule or weaken the test.
- Work test-first, one milestone at a time (section 8): failing test → code → green → refactor.
- Run tests with `uv run pytest -q -m "not slow"`, and `uv run pytest -q` before finishing a milestone.
- Runtime code uses the Python standard library only. Dev dependencies are `pytest` and `hypothesis`.
- Check every solution independently: apply the layout and call `trace`. Don't trust solver bookkeeping.
- `Hall of Mirrors.pdf` is the original puzzle. Section 5.1 of `PLAN.md` encodes it as the golden fixture.
