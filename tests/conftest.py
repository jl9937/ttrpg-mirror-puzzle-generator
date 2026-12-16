from pathlib import Path

import pytest

SNAPSHOTS = Path(__file__).parent / "snapshots"


def pytest_addoption(parser):
    parser.addoption("--update-snapshots", action="store_true", help="rewrite tests/snapshots from current output")


@pytest.fixture
def snapshot(request):
    """snapshot(name, text): compare text with tests/snapshots/<name>, or rewrite it."""
    update = request.config.getoption("--update-snapshots")

    def check(name: str, text: str) -> None:
        path = SNAPSHOTS / name
        if update or not path.exists():
            if not update:
                pytest.fail(f"no snapshot {name}: run pytest --update-snapshots and review the file")
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
            return
        assert text == path.read_text(), f"{name} changed; if intended, rerun with --update-snapshots"

    return check
