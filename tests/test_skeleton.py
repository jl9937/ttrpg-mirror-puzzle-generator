import subprocess
import sys


def test_package_imports():
    import mirrorgen

    assert mirrorgen.__name__ == "mirrorgen"


def test_cli_help_exits_zero():
    proc = subprocess.run(
        [sys.executable, "-m", "mirrorgen", "--help"], capture_output=True, text=True
    )
    assert proc.returncode == 0
    assert "mirrorgen" in proc.stdout
