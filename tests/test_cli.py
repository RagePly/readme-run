"""End-to-end: run the CLI in a subprocess, with real bash and real stdin."""

import os
import pty
import re
import subprocess
import sys

import pytest

# Every block echoes a distinct name, so stdout shows exactly what ran.
README = """\
```sh
echo intro
```

# Setup

```sh
$ echo setup-1
$ echo setup-2
$ echo setup-3
```

## Setup extras

```bash
echo extras
```

# Usage

```python
print("ignored")
```

```sh
echo usage
```

# Empty
"""
SETUP = ["setup-1", "setup-2", "setup-3"]
ALL = ["intro", *SETUP, "extras", "usage"]


@pytest.fixture
def cli(tmp_path):
    """Run readme-run in a directory whose README.md holds `readme`."""
    def run(*args, readme=README, stdin="", **env):
        (tmp_path / "README.md").write_text(readme, encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "readme_run.cli", *args],
            cwd=tmp_path, input=stdin, capture_output=True, text=True, timeout=30,
            env=color_env(**env),
        )
    return run


def color_env(**env):
    """The environment without the caller's color overrides, plus `env`."""
    inherited = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
    return {**inherited, "TERM": "xterm", **env}


def ran(result):
    """The names echoed by the script, without prompts and header markers."""
    # Piped answers aren't echoed, so output starts on the confirm prompt's line.
    output = result.stdout.rpartition("[y/n] ")[2]
    return [line for line in output.splitlines() if line in ALL]


def fence(code):
    return f"```sh\n{code}\n```\n"


# --- execution ---


def test_runs_every_block_in_order(cli):
    result = cli()
    assert result.returncode == 0
    assert ran(result) == ALL


def test_readme_path_argument(cli, tmp_path):
    (tmp_path / "other file.md").write_text(fence("echo usage"), encoding="utf-8")
    assert ran(cli("other file.md")) == ["usage"]


def test_state_persists_between_blocks(cli):
    result = cli(readme=fence("x=usage") + fence('echo "$x"'))
    assert ran(result) == ["usage"]


def test_exit_code_is_the_scripts(cli):
    assert cli(readme=fence("exit 7")).returncode == 7


@pytest.mark.parametrize("failure", ["false", 'echo "$unset_variable"', "false | true"])
def test_strict_mode_stops_at_first_failure(cli, failure):
    result = cli(readme=fence(f"echo intro\n{failure}\necho usage"))
    assert result.returncode != 0
    assert ran(result) == ["intro"]


def test_commands_are_traced_but_header_markers_are_not(cli):
    result = cli(readme="## It's $HOME\n" + fence("echo usage"), FORCE_COLOR="1")
    assert "\033[32m## It's $HOME\033[0m\n" in result.stdout
    assert result.stderr == "+ echo usage\n"


def test_no_headers_leaves_out_the_markers(cli):
    assert "# Usage\n" in cli("-qq", "usage").stdout
    result = cli("-qq", "usage", "--no-headers")
    assert result.returncode == 0
    assert result.stdout == "usage\n"


def test_no_headers_applies_to_exports_and_is_kept_in_the_hint(cli, tmp_path):
    cli("-qq", "usage", "--no-headers", "--export", "out.sh")
    script = (tmp_path / "out.sh").read_text(encoding="utf-8")
    assert "printf" not in script
    assert "# re-run with: readme-run --export out.sh --no-headers -r 4 README.md\n" in script


# --- -q / -qq / -qa / -qqa ---


@pytest.mark.parametrize("args, expected", [
    (["-q", "^setup"], [*SETUP, "extras", "usage"]),
    (["--from", "extras"], ["extras", "usage"]),
    (["-qq", "^setup"], SETUP),
    (["--only", "usage"], ["usage"]),
    (["-qa", "setup"], [*SETUP, "extras", "usage"]),
    (["--from-all", "extras"], ["extras", "usage"]),
    (["-qqa", "setup"], [*SETUP, "extras"]),
    (["--only-all", "usage"], ["usage"]),
])
def test_header_selection(cli, args, expected):
    result = cli(*args)
    assert result.returncode == 0
    assert ran(result) == expected


@pytest.mark.parametrize("option", ["-q", "-qq"])
def test_ambiguous_header_is_an_error(cli, option):
    result = cli(option, "setup", FORCE_COLOR="1")
    assert result.returncode == 1
    assert ran(result) == []
    assert "2 headers match 'setup'" in result.stderr
    # White header, with the matched part black on green.
    assert "\033[37m# \033[0m\033[30;42mSetup\033[0m\033[37m\033[0m\n" in result.stderr
    assert "\033[37m## \033[0m\033[30;42mSetup\033[0m\033[37m extras\033[0m\n" in result.stderr


@pytest.mark.parametrize("option", ["-q", "-qq", "-qa", "-qqa"])
def test_unmatched_header_is_an_error(cli, option):
    result = cli(option, "nope")
    assert result.returncode == 1
    assert "no header matches 'nope'" in result.stderr


@pytest.mark.parametrize("option", ["-qq", "-qqa"])
def test_only_section_without_blocks_is_an_error(cli, option):
    result = cli(option, "empty")
    assert result.returncode == 1
    assert "no sh/bash blocks directly under" in result.stderr


# --- -r ---


def test_rerun_selects_blocks_and_lines(cli):
    result = cli("-r", "4,2:1+3")
    assert result.returncode == 0
    assert ran(result) == ["usage", "setup-1", "setup-3"]


@pytest.mark.parametrize("spec, message", [
    ("5", "block 5 does not exist (README has 4)"),
    ("2:4", "line 4 of block 2 does not exist (block has 3)"),
])
def test_rerun_missing_target_is_an_error(cli, spec, message):
    result = cli("-r", spec)
    assert result.returncode == 1
    assert ran(result) == []
    assert message in result.stderr


@pytest.mark.parametrize("spec", ["x", "0", "2:0", "2:3-1"])
def test_rerun_invalid_spec_is_a_usage_error(cli, spec):
    result = cli("-r", spec)
    assert result.returncode == 2
    assert ran(result) == []
    assert f"invalid -r spec: '{spec}'" in result.stderr


@pytest.mark.parametrize("other", [["-i"], ["-q", "x"], ["-qq", "x"], ["-qa", "x"], ["-qqa", "x"]])
def test_rerun_conflicts_with_other_selections(cli, other):
    assert cli("-r", "1", *other).returncode == 2


# --- script header and --export ---


def test_export_writes_an_executable_script_without_running_it(cli, tmp_path):
    result = cli("-qq", "^setup", "--export", "out.sh")
    assert result.returncode == 0
    assert ran(result) == []

    script = tmp_path / "out.sh"
    assert os.access(script, os.X_OK)
    exported = subprocess.run([str(script)], capture_output=True, text=True, timeout=30)
    assert exported.returncode == 0
    assert ran(exported) == SETUP


def test_script_header(cli, tmp_path):
    cli("-qq", "^setup", "--export", "my script.sh")
    lines = (tmp_path / "my script.sh").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    assert re.fullmatch(r"# \d{4}-\d\d-\d\d \d\d:\d\d:\d\d[+-]\d\d:\d\d", lines[1])
    assert lines[2:5] == [
        "# readme-run -qq '^setup' --export 'my script.sh'",
        "# re-run with: readme-run --export 'my script.sh' -r 2 README.md",
        "set -euxo pipefail",
    ]


# --- color ---


def run_in_terminal(tmp_path, *args, **env):
    """Like `cli`, but with stdout and stderr on a terminal. Returns the output."""
    (tmp_path / "README.md").write_text(README, encoding="utf-8")
    parent, child = pty.openpty()
    process = subprocess.Popen(
        [sys.executable, "-m", "readme_run.cli", *args],
        cwd=tmp_path, stdin=subprocess.DEVNULL, stdout=child, stderr=child,
        env=color_env(**env),
    )
    os.close(child)
    output = b""
    while True:
        try:
            chunk = os.read(parent, 4096)
        except OSError:  # Linux reports the closed terminal as an error
            break
        if not chunk:
            break
        output += chunk
    os.close(parent)
    process.wait(timeout=30)
    return output.decode()


@pytest.mark.parametrize("env, colored", [
    ({}, True),
    ({"TERM": "dumb"}, False),
    ({"NO_COLOR": "1"}, False),
    ({"NO_COLOR": ""}, True),
    ({"NO_COLOR": "1", "FORCE_COLOR": "1"}, False),
])
@pytest.mark.parametrize("args", [["-qq", "usage"], ["-q", "nope"], ["-q", "setup"]])
def test_color_on_a_terminal(tmp_path, args, env, colored):
    output = run_in_terminal(tmp_path, *args, **env)
    assert "Usage" in output or "readme-run: " in output
    assert ("\033[" in output) == colored


@pytest.mark.parametrize("env, colored", [
    ({}, False),
    ({"FORCE_COLOR": "1"}, True),
    ({"FORCE_COLOR": ""}, False),
    ({"NO_COLOR": "1", "FORCE_COLOR": "1"}, False),
])
def test_color_when_piped(cli, env, colored):
    assert ("\033[" in cli("-qq", "usage", **env).stdout) == colored
    assert ("\033[" in cli("-q", "setup", **env).stderr) == colored
    shown = cli("-i", stdin=answers("a", "p", "a", "f", "f", "n"), **env).stdout
    assert ("\033[" in shown) == colored


@pytest.mark.parametrize("env, colored", [({}, False), ({"FORCE_COLOR": "1"}, True)])
def test_exported_script_is_plain_unless_forced(tmp_path, env, colored):
    run_in_terminal(tmp_path, "--export", "out.sh", **env)
    assert ("\\033[" in (tmp_path / "out.sh").read_text(encoding="utf-8")) == colored


# --- -i ---


def answers(*keys):
    return "".join(key + "\n" for key in keys)


@pytest.mark.parametrize("keys, expected, spec", [
    ("aaaa", ALL, "1,2,3,4"),
    ("saas", [*SETUP, "extras"], "2,3"),
    ("af", ["intro"], "1"),
    # Patch block 2 by line, then finish at block 3.
    ("sp" "asa" "f", ["setup-1", "setup-3"], "2:1+3"),
    # 'f' while patching only ends that block.
    ("sp" "af" "sa", ["setup-1", "usage"], "2:1,4"),
    # A patch that keeps no lines drops the block.
    ("ap" "sss" "f", ["intro"], "1"),
])
def test_interactive_selection_and_rerun_hint(cli, keys, expected, spec):
    result = cli("-i", stdin=answers(*keys, "y"))
    assert result.returncode == 0
    assert ran(result) == expected
    assert result.stdout.endswith(f"re-run with: readme-run -r {spec} README.md\n")
    # The hint must reproduce the run.
    assert ran(cli("-r", spec)) == expected


def test_interactive_accepts_words_and_asks_again_on_bad_input(cli):
    result = cli("-i", stdin=answers("what", "", " ADD ", "finish", "maybe", "yes"))
    assert result.returncode == 0
    assert ran(result) == ["intro"]


def test_interactive_shows_script_before_confirming(cli):
    result = cli("-i", stdin=answers("a", "f", "n"), FORCE_COLOR="1")
    shown = result.stdout.split("--- script ---\n")[1].split("--------------")[0]
    assert shown.startswith("\033[36m# ")
    assert "set -euxo pipefail\n" in shown
    assert "echo intro\n" in shown


def test_interactive_declining_prints_hint_without_running(cli):
    result = cli("-i", stdin=answers("a", "f", "n"))
    assert result.returncode == 1
    assert result.stdout.endswith("re-run with: readme-run -r 1 README.md\n")
    assert result.stderr == ""  # no trace, so nothing ran


def test_interactive_prints_hint_after_failed_run(cli):
    result = cli("-i", readme=fence("exit 7"), stdin=answers("a", "y"))
    assert result.returncode == 7
    assert result.stdout.endswith("re-run with: readme-run -r 1 README.md\n")


@pytest.mark.parametrize("stdin", [
    answers("a", "q"),
    answers("a", "p", "a", "q"),
    answers("a"),  # end of input
])
def test_interactive_quit_runs_nothing(cli, stdin):
    result = cli("-i", stdin=stdin)
    assert result.returncode == 1
    assert "--- script ---" not in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize("option, pattern", [
    ("-q", "^setup"), ("-qq", "^setup"), ("-qa", "setup"), ("-qqa", "setup"),
])
def test_interactive_with_header_offers_everything_from_there(cli, option, pattern):
    result = cli("-i", option, pattern, stdin=answers("s", "a", "a", "y"))
    assert re.findall(r"--- block (\d)/4 ---", result.stdout) == ["2", "3", "4"]
    assert ran(result) == ["extras", "usage"]


def test_interactive_export(cli, tmp_path):
    result = cli("-i", "--export", "out.sh", stdin=answers("a", "f", "y"))
    assert result.returncode == 0
    assert "Export this script to out.sh? [y/n]" in result.stdout
    assert result.stdout.endswith(
        "re-run with: readme-run --export out.sh -r 1 README.md\n")
    assert "echo intro\n" in (tmp_path / "out.sh").read_text(encoding="utf-8")


def test_interactive_export_declined_writes_nothing(cli, tmp_path):
    assert cli("-i", "--export", "out.sh", stdin=answers("a", "f", "n")).returncode == 1
    assert not (tmp_path / "out.sh").exists()
