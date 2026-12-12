"""--python: end-to-end runs of python blocks."""

import os
import subprocess
import sys

import pytest

from readme_run.cli import build_python_script

README = """\
# First

```python
import math
x = 2
```

```sh
echo shell
```

## It's "second"

1. Nested:

   ```py title=demo
   def double(n):
       return 2 * n

   print("value", double(x), math.floor(1.5))
   ```
"""


@pytest.fixture
def cli(tmp_path):
    def run(*args, readme=README, stdin="", **env):
        (tmp_path / "README.md").write_text(readme, encoding="utf-8")
        inherited = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
        return subprocess.run(
            [sys.executable, "-m", "readme_run.cli", "--python", *args],
            cwd=tmp_path, input=stdin, capture_output=True, text=True, timeout=30,
            env={**inherited, **env},
        )
    return run


def test_runs_only_python_blocks_with_shared_state(cli):
    result = cli()
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "# First\n"
        "## It's \"second\"\n"
        "value 4 1\n"
    )


def test_markers_are_colored_when_forced(cli):
    assert "\033[32m# First\033[0m\n" in cli(FORCE_COLOR="1").stdout


def test_no_headers_leaves_out_the_markers(cli):
    result = cli("--no-headers")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "value 4 1\n"


def test_script_lines_match_readme_lines():
    script = build_python_script(README).split("\n")
    readme = README.split("\n")
    assert script[3] == readme[3] == "import math"
    assert script[8] == "# echo shell"
    assert script[19] == "print(\"value\", double(x), math.floor(1.5))"
    assert readme[19].strip() == script[19]


def test_traceback_points_into_the_readme(cli):
    result = cli(readme="# T\n\n```python\nx = 1\n```\n\ntext\n\n```python\nx / 0\n```\n")
    assert result.returncode == 1
    assert 'File "README.md", line 10, in <module>\n    x / 0\n' in result.stderr


def test_stops_at_first_exception_and_keeps_exit_code(cli):
    result = cli(readme="```python\nprint('a')\nraise SystemExit(7)\n```\n```python\nprint('b')\n```\n")
    assert result.returncode == 7
    assert result.stdout == "a\n"


def test_runner_leaks_no_names(cli):
    result = cli(readme="```python\nprint(sys.argv)\n```\n")
    assert result.returncode == 1
    assert "NameError" in result.stderr


def test_script_can_read_stdin_and_import_from_cwd(cli, tmp_path):
    (tmp_path / "local_mod.py").write_text("NAME = 'local'\n")
    result = cli(readme="```python\nimport local_mod\nprint(local_mod.NAME, input())\n```\n",
                 stdin="typed\n")
    assert result.stdout == "local typed\n"


def test_future_import_in_first_block(cli):
    result = cli(readme="# T\n```python\nfrom __future__ import annotations\nx: Nope = 1\n"
                        "print(x)\n```\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_rebinding_print_does_not_break_markers(cli):
    result = cli(readme="# T\n```python\nprint = None\n```\n```python\ny = 1\n```\n")
    assert result.returncode == 0, result.stderr


def test_no_python_blocks_is_an_error(cli):
    result = cli(readme="```sh\necho hi\n```\n")
    assert result.returncode == 1
    assert "no python blocks in README.md" in result.stderr


@pytest.mark.parametrize("args", [
    ["-i"], ["-r", "1"], ["-q", "x"], ["-qq", "x"], ["-qa", "x"], ["-qqa", "x"],
])
def test_selection_options_are_rejected(cli, args):
    result = cli(*args)
    assert result.returncode == 2
    assert "always runs every python block" in result.stderr


def test_export(cli, tmp_path):
    result = cli("--export", "out.py")
    assert (result.returncode, result.stdout) == (0, "")
    script = tmp_path / "out.py"
    assert script.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3\n# ")
    assert os.access(script, os.X_OK)
    exported = subprocess.run([str(script)], capture_output=True, text=True, timeout=30)
    assert exported.returncode == 0, exported.stderr
    assert exported.stdout.endswith("value 4 1\n")
