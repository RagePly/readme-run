# readme-run — Scope

## Purpose

`readme-run` makes README instructions **reliable and testable**. It turns the
`sh`/`bash` code fences in a Markdown file into one bash script and runs it, so
the README itself is the test. The main workflow is incremental: edit a step,
re-run that step (or a subset of steps), repeat.

## Users and use cases

- **The README author** checks that the instructions work from top to bottom.
- **Incremental testing:** pick a subset of steps interactively once, then
  re-run exactly that subset with one command while editing.
- **Section testing:** run from a given header onward, or only one section.
- **Handing off a script:** export the generated script to a file to inspect,
  share or run elsewhere.

## In scope (implemented, v0.1.0)

| Area | Behaviour |
|---|---|
| Extraction | Fenced blocks tagged `sh` or `bash` (first word of the info string, case-insensitive), parsed with `markdown-it-py`. Other fences are ignored. |
| Prompt stripping | A leading `$ ` is removed from each line. |
| Execution | All selected blocks become **one** script run with `bash -c`, so variables persist between blocks. Exits with bash's exit code. |
| Strict mode | The script starts with `set -euxo pipefail`: each command is echoed, and the script stops on any error, unset variable or pipe failure. |
| Section markers | Before each block, the most recent header (with its `#` marks) is printed (green on a terminal), without being echoed by `set -x`. |
| Script header | Comment lines at the top of every script: the timestamp, the command line used and the `re-run with:` command. |
| `-i` / `--interactive` | For each block: `a`dd, `s`kip, `p`atch, `f`inish, `q`uit. Then the full script is shown (cyan) and you confirm it with `y`/`n`. |
| Patch mode | `p` asks `a`/`s`/`f`/`q` for each line of a block. Here `f` skips the rest of that block only. Shell syntax is not parsed, so the user picks the lines that belong together. |
| `-r SPEC` / `--rerun` | Runs a selection by position: `1,2:1-3+5,4` (1-based blocks, optional `:lines`, with `-` for ranges and `+` to join them). |
| Re-run hint | Printed after every `-i` session (even after `n` or a failed run) and written into every script header. |
| `-q` / `--from PATTERN` | Skips the blocks before the matching header and runs the rest. Errors if several headers match. |
| `-qq` / `--only PATTERN` | Runs only the blocks directly under the matching header (not its subsections). Errors if several match. With `-i`, behaves like `-q`. |
| `-qa` / `--from-all` | Like `-q`, but starts from the first match when several headers match. |
| `-qqa` / `--only-all` | Like `-qq`, but runs the blocks under every matching header. With `-i`, behaves like `-qa`. |
| Pattern syntax | A case-insensitive glob matched against the header text. `foo` → `*foo*`. A leading `^` matches the whole header: `^foo` → `foo`, `^^foo` → `^foo`. A `^` anywhere else is an ordinary character. |
| Ambiguity error | A red message, then each matching header in white with the matched part shown black on green. |
| Colour | Detected per stream: on for a terminal, off for pipes, files and `TERM=dumb`. `NO_COLOR` and `FORCE_COLOR` override this; `NO_COLOR` wins. Exported scripts are coloured only with `FORCE_COLOR`. |
| `--no-headers` | Leaves out the section markers, also in exported scripts. Kept in the re-run hint. The `-i` prompts still show headers. |
| `--export FILE` | Writes the script (with a shebang, made executable) instead of running it. Works with every other option. |
| `--python` (experimental) | Runs the `python`/`python3`/`py` fences instead of the `sh`/`bash` ones, always all of them, as one script with the `python3` on `PATH`. Works with `--export`; cannot be combined with `-i`, `-r` or `-q*`. Script line N is README line N (other lines become comments), so tracebacks point into the README. |
| Packaging | `pyproject.toml` with a `src/` layout, hatchling build and a `readme-run` console script. Works with `uv run` / `uv tool install`. |

## Out of scope (deliberate non-goals)

- **Safeguards**, such as sandboxing, dry-run defaults or warnings about
  dangerous commands. The tool runs what the README says.
- **Parsing shell syntax.** Multi-line strings and `\` continuations are the
  user's responsibility in patch mode.
- **Shells other than bash**, and fence tags other than `sh`/`bash` (and Python
  with `--python`).
- **Selecting Python blocks.** Blocks depend on the ones before them, so a subset
  is not a valid script in general. `--python` runs all of them or nothing.
- **Mixing shell and Python blocks in one run.**
- **Adapting re-run specs to README edits.** `-r` is positional by design: it
  runs whatever is at those positions now. It does not track blocks or warn when
  they move. After adding or removing blocks or lines, the user picks a new spec.
- **Running blocks in separate processes.** A single script is required, so
  that state persists.
- **Executing commands on remote machines or in containers.**

## Design principles

1. **One selection model.** `-i`, `-r`, `-q*` and the default all produce the
   same selection (`(block, lines | all)` pairs), and one code path builds the
   script from it. Re-runs therefore cannot drift from the original run.
2. **The README is the source of truth.** No sidecar config. The only extra
   state is the re-run spec, which lives in the user's shell history or in
   the script header.
3. **Fail loudly.** Strict bash mode. Ambiguous header patterns, bad specs and
   missing blocks or lines are errors, not guesses.
4. **Minimal dependencies.** The standard library plus `markdown-it-py`.

## Known limitations and risks

| # | Limitation | Impact | Possible mitigation |
|---|---|---|---|
| L2 | The pytest suite only runs by hand; there is no CI. | Regressions can slip in | Add CI (see Backlog B3). |
| L3 | Every line of a `sh`/`bash` block is executed. In a console-style block (`$ cmd` followed by sample output), the output lines run too. | Surprising failures | Document it. Optionally support `console` blocks where only `$ ` lines run. |
| L4 | Headers are matched against their **raw Markdown** text, so `` `foo` `` includes the backticks. | Patterns can miss | Match against the rendered plain text. |
| L5 | The header comment records `readme-run -i …`, which prompts again if run. The `re-run with:` line is the reproducible one. | Minor confusion | Leave as is, or label the line "invoked as". |
| L6 | With `-i --export`, the re-run hint includes `--export FILE`, so the hint exports rather than runs. | Minor | Intended. Revisit if it proves annoying. |
| L7 | `uv run` has not been verified end-to-end in CI. It works locally (checked 2026-12-12 on Python 3.9, 3.13 and 3.14). | Packaging bugs | Add a CI job that runs `uv run readme-run` against a fixture README. |

## Backlog / candidate work

| ID | Item | Priority |
|---|---|---|
| B3 | CI (GitHub Actions) running the pytest suite and a `uv run` smoke test | Medium |
| B6 | Optional: let `-r` combine with `-q*` to filter a spec | Low |
| B7 | Optional: `--export -` to write the script to stdout | Low |

## Open questions

- Should `shell`, `console` or `zsh` fences be included, or stay excluded?
- Should a non-interactive run (`-q`, plain) also print the re-run hint at the
  end, and not only write it into the script header?
- Should `-qq` (non-`-a`) count subsection blocks as "under" a header, if
  that is ever requested?

## Change history

| Date | Change |
|---|---|
| 2026-10-20 | Initial tool: extract sh/bash fences, strip `$ `, one script with `set -euxo pipefail`. Green header markers. `subprocess` instead of `os.system`. |
| 2026-10-22 | `argparse`. `-i` with add/skip/finish/quit and a confirm step. Cyan script display. Patch mode. `-r` re-run specs and the re-run hint. |
| 2026-10-30 | `-q`/`-qq` header selection, the `^` pattern syntax, ambiguity errors with highlighting, `-qa`/`-qqa`, red error messages. |
| 2026-11-17 | `--export`. Script header with timestamp, command line and re-run line. |
| 2026-12-12 | This scope document. README. pytest suite (backlog item B1, now done). `-r` rejects zero and reversed ranges. 0BSD license. Self-test that runs our own README (B4, now done). |
| 2026-12-12 | Colour is detected automatically, with `NO_COLOR`/`FORCE_COLOR` as overrides (B5, now done). |
| 2026-12-12 | `--no-headers`. |
| 2026-12-12 | Experimental `--python` (branch `experimental-python`). |

## Project layout

```
readme-run/
├── pyproject.toml          # package metadata, readme-run entry point
├── README.md               # user documentation
├── LICENSE                 # 0BSD
├── SCOPE.md                # this file
├── src/readme_run/
│   ├── __init__.py
│   └── cli.py              # all logic
└── tests/
    ├── test_units.py       # extraction, specs, header patterns
    ├── test_cli.py         # end-to-end runs through bash
    ├── test_python.py      # --python
    └── test_own_readme.py  # runs README.md under readme-run
```
