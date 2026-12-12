# readme-run

Run the instructions in a README, so you know they work.

`readme-run` collects the `sh` and `bash` code fences in a Markdown file into
one bash script and runs it. It stops at the first command that fails. While
you edit a step, you can re-run just that step or any subset of steps.

> **Warning:** the commands run for real, on your machine, with no sandbox or
> dry run. Read a README before you run it, or use `-i` or `--export` to see the
> script first.

## Install

You need bash, Python 3.9 or later, and [uv](https://docs.astral.sh/uv/). From a
checkout of this repository:

```console
$ uv tool install .
```

To try it without installing, use `uv run readme-run` in the checkout.

## Usage

```console
$ readme-run                   # run every block in ./README.md
$ readme-run docs/setup.md     # run another file
$ readme-run -i                # choose blocks, review the script, confirm
$ readme-run -r 1,3            # run only blocks 1 and 3
$ readme-run -q install        # start at the header matching "install"
$ readme-run -qq install       # run only that section
$ readme-run --export setup.sh # write the script instead of running it
$ readme-run --no-headers      # don't print the header above each block
```

The exit code is the script's own, so `readme-run` also works as a CI check.

### Pick steps, then repeat them

`readme-run -i` shows each block and asks what to do with it:

| Key | Action |
|---|---|
| `a` | Add the block |
| `s` | Skip it |
| `p` | Patch: choose line by line. Here `f` skips the rest of this block only |
| `f` | Finish: skip this block and all later ones |
| `q` | Quit without running anything |

You then see the full script and confirm it. Afterwards, `readme-run` prints a
command that repeats the same selection without prompting:

```console
re-run with: readme-run -r 1,2:1-3+5 README.md
```

That spec means all of block 1, then lines 1–3 and 5 of block 2. Blocks and
lines are counted from 1.

Specs are positional by design: they select whatever is at those positions now.
If you add or remove blocks or lines above your selection, update the spec or
run `-i` again.

### Select by header

| Option | Runs | If several headers match |
|---|---|---|
| `-q`, `--from` | Everything from the header onward | Error |
| `-qa`, `--from-all` | Everything from the header onward | Starts at the first match |
| `-qq`, `--only` | Blocks directly under the header, not its subsections | Error |
| `-qqa`, `--only-all` | Blocks directly under the header, not its subsections | Runs every matching section |

Patterns are case-insensitive globs that match anywhere in the header. Start
with `^` to match the whole header: `^install` matches "Install" but not
"Install from source". Quote patterns that contain `*` or `?`.

With `-i`, these options only set where the prompts start, so `-qq` acts like
`-q` and `-qqa` like `-qa`. They can't be combined with `-r`.

## How blocks are run

- Only fences tagged `sh` or `bash` run. Others, such as `console`, are ignored.
- All selected blocks form one script, so variables and `cd` carry over from
  block to block.
- The script starts with `set -euxo pipefail`: commands are echoed, and any
  error, unset variable or pipe failure stops the run.
- A leading `$ ` is removed from each line. Every other line runs too, so keep
  sample output out of `sh` and `bash` blocks.

## Python blocks (experimental)

```console
$ readme-run --python                  # run every python block in ./README.md
$ readme-run --python --export demo.py # write the Python script instead
$ uv run readme-run --python           # use the current uv project's environment
```

`--python` treats the file as a very simple notebook. It runs the fences tagged
`python`, `python3` or `py` *instead of* the `sh` and `bash` ones:

- All Python blocks form one script, so imports and variables carry over.
- There is no way to run only some blocks, because later blocks may depend on
  earlier ones. `-i`, `-r` and the `-q` family are rejected.
- The script runs with the first `python3` on your `PATH`, so activate your
  virtual environment first, or use `uv run`.
- It stops at the first uncaught exception. Tracebacks show README line numbers.
- Only printed output appears. Unlike in a notebook, the value of a block's last
  expression isn't shown.
- Code is run as written, so `>>> ` prompts are syntax errors.

For Python language server support inside the fences, see the Neovim plugin
`readme-run-notebook.nvim`.

## Color

Output is colored only when it goes to a terminal, so pipes, logs and editors get
plain text. Scripts written with `--export` are plain too. To override this, set
one of these to any non-empty value:

| Variable | Effect |
|---|---|
| `NO_COLOR` | Never use color. Wins if both are set |
| `FORCE_COLOR` | Always use color, also in exported scripts |

## Development

Install the dependencies and run the tests:

```sh
uv sync
uv run pytest
```

These are the only runnable blocks in this file, so `uv run readme-run` in the
checkout runs the test suite.

[SCOPE.md](SCOPE.md) covers the design, known limitations and backlog.

## License

[0BSD](LICENSE): do anything you like with this code, no attribution needed.

The dependencies, [markdown-it-py](https://github.com/executablebooks/markdown-it-py)
and [mdurl](https://github.com/executablebooks/mdurl), are installed separately
and keep their own MIT licenses. If you redistribute them, include their license
notices.
