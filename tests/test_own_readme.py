"""Self-test: this project's README must run cleanly under readme-run."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
NESTED = "README_RUN_SELF_TEST"


# The README runs this suite, so the inner run must not start another one.
@pytest.mark.skipif(NESTED in os.environ, reason="already inside the self-test")
def test_own_readme_runs():
    result = subprocess.run(
        [sys.executable, "-m", "readme_run.cli"],
        cwd=ROOT, env={**os.environ, NESTED: "1"},
        capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # Guard against passing because no block was found.
    assert "+ uv run pytest\n" in result.stderr
