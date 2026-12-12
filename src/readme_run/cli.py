import argparse
import fnmatch
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime
from typing import List, NamedTuple, NoReturn, Optional, TextIO, Tuple

from markdown_it import MarkdownIt

LANGS = {"sh", "bash"}
PYTHON_LANGS = {"python", "python3", "py"}
HEADER = "set -euxo pipefail\n"
# Runs argv[2] as __main__ under the file name argv[1], so that tracebacks quote
# the README. Binds no names: an import missing from the README must stay missing.
PYTHON_RUNNER = ("exec(compile(__import__('sys').argv.pop(), "
                 "__import__('sys').argv.pop(), 'exec'))")
GREEN = "\033[32m"
CYAN = "\033[36m"
RED = "\033[31m"
WHITE = "\033[37m"
HIGHLIGHT = "\033[30;42m"  # black on green
RESET = "\033[0m"


class Block(NamedTuple):
    heading: Optional[str]
    code: str
    section: int  # index of the most recent header in the README, -1 if none


# A selection is a list of (block index, line indices or None for the whole
# block), all 0-based internally. Spec strings are 1-based, e.g. "1,2:1-3+5,4".
Selection = List[Tuple[int, Optional[List[int]]]]


def use_color(stream: Optional[TextIO]) -> bool:
    """Color only what goes to a terminal (None: not a stream, so never), unless
    the environment overrides it. See https://no-color.org and
    https://force-color.org; NO_COLOR wins."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return stream is not None and stream.isatty() and os.environ.get("TERM") != "dumb"


def paint(color: str, text: str, stream: Optional[TextIO] = None) -> str:
    """`text` in `color` if `stream` (default: stdout) should be colored."""
    return f"{color}{text}{RESET}" if use_color(stream or sys.stdout) else text


def fail(message: str) -> NoReturn:
    print(paint(RED, f"readme-run: {message}", sys.stderr), file=sys.stderr)
    sys.exit(1)


def fence_lang(info: str) -> str:
    return info.split()[0].lower() if info.strip() else ""


def extract_blocks(markdown: str) -> Tuple[List[Block], List[Tuple[int, str]]]:
    """Return the sh/bash blocks and (level, text) of every header, in order."""
    tokens = MarkdownIt().parse(markdown)
    blocks = []
    headers: List[Tuple[int, str]] = []
    heading = None
    for i, tok in enumerate(tokens):
        if tok.type == "heading_open":
            level = int(tok.tag[1:])
            headers.append((level, tokens[i + 1].content))
            heading = "#" * level + " " + headers[-1][1]
            continue
        if tok.type != "fence":
            continue
        if fence_lang(tok.info) not in LANGS:
            continue
        lines = [l[2:] if l.startswith("$ ") else l for l in tok.content.splitlines()]
        blocks.append(Block(heading, "\n".join(lines) + "\n", len(headers) - 1))
    return blocks, headers


def expand_pattern(pattern: str) -> str:
    """A leading '^' is removed and the rest must match the whole header;
    otherwise the pattern matches anywhere ('foo' -> '*foo*')."""
    if pattern.startswith("^"):
        return pattern[1:]
    if not pattern.startswith("*"):
        pattern = "*" + pattern
    if not pattern.endswith("*"):
        pattern = pattern + "*"
    return pattern


def header_regex(glob: str) -> "re.Pattern[str]":
    """Compile `glob` into a case-insensitive full-match regex whose group 'm'
    is the part of the header worth highlighting (the glob minus its
    surrounding '*')."""
    core, pre, post = glob, "", ""
    if core.startswith("*"):
        core, pre = core[1:], ".*?"
    if core.endswith("*"):
        core, post = core[:-1], ".*"
    # fnmatch.translate gives '(?s:...)\Z' ('\z' on newer Pythons); drop the anchor.
    core_re = re.sub(r"\\[Zz]$", "", fnmatch.translate(core)) if core else ""
    return re.compile(f"(?s:{pre})(?P<m>{core_re})(?s:{post})", re.IGNORECASE)


def find_headers(headers: List[Tuple[int, str]], pattern: str, unique: bool) -> List[int]:
    """Indices of headers matching `pattern` (see expand_pattern). Fails if
    none match, or if `unique` and several do (listing them, match highlighted)."""
    glob = expand_pattern(pattern)
    regex = header_regex(glob)
    matches = [n for n, (_, text) in enumerate(headers) if regex.fullmatch(text)]
    if not matches:
        fail(f"no header matches {pattern!r} (as glob {glob!r})")
    if unique and len(matches) > 1:
        print(paint(RED, f"readme-run: {len(matches)} headers match {pattern!r} "
                         f"(as glob {glob!r}):", sys.stderr), file=sys.stderr)
        for n in matches:
            level, text = headers[n]
            m = regex.fullmatch(text)
            a, b = m.span("m")
            print(paint(WHITE, f"{'#' * level} {text[:a]}", sys.stderr)
                  + paint(HIGHLIGHT, text[a:b], sys.stderr)
                  + paint(WHITE, text[b:], sys.stderr), file=sys.stderr)
        sys.exit(1)
    return matches


def print_heading(heading: str, color: bool) -> str:
    style = r"\033[32m%s\033[0m\n" if color else r"%s\n"
    # Turn tracing off silently so the printf itself isn't echoed, then back on.
    return (
        "{ set +x; } 2>/dev/null\n"
        f"printf '{style}' {shlex.quote(heading)}\n"
        "set -x\n"
    )


def build_script(blocks: List[Block], preamble: str = "", color: bool = False,
                 show_headers: bool = True) -> str:
    parts = [HEADER]
    for block in blocks:
        if show_headers and block.heading is not None:
            parts.append(print_heading(block.heading, color))
        parts.append(block.code)
    return preamble + "\n".join(parts)


def build_python_script(markdown: str, color: bool = False,
                        show_headers: bool = True) -> Optional[str]:
    """Return a Python script made of every python block, or None if there are none.

    Line N of the script is line N of the README: everything that isn't Python
    becomes a comment, and each opening fence becomes the header marker."""
    lines = [f"# {line}".rstrip() for line in markdown.split("\n")]
    tokens = MarkdownIt().parse(markdown)
    heading = None
    found = False
    for i, tok in enumerate(tokens):
        if tok.type == "heading_open":
            heading = "#" * int(tok.tag[1:]) + " " + tokens[i + 1].content
        elif tok.type == "fence" and fence_lang(tok.info) in PYTHON_LANGS:
            found = True
            start = tok.map[0]
            # A __future__ import must be the first statement, so no marker there.
            if show_headers and heading is not None and not re.search(
                    r"^from\s+__future__\s", tok.content, re.MULTILINE):
                # Via builtins, as READMEs may rebind print ('from rich import print').
                marker = f"{GREEN}{heading}{RESET}" if color else heading
                lines[start] = f"__import__('builtins').print({marker!r}, flush=True)"
            code = tok.content.split("\n")[:-1]
            lines[start + 1:start + 1 + len(code)] = code
    return "\n".join(lines) + "\n" if found else None


def run_python(script: str, filename: str) -> int:
    # From PATH, not sys.executable: that is readme-run's own environment.
    python = shutil.which("python3") or shutil.which("python")
    if python is None:
        fail("no python3 or python on PATH")
    return subprocess.run([python, "-c", PYTHON_RUNNER, filename, script]).returncode


def write_script(path: str, script: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(script)
    os.chmod(path, os.stat(path).st_mode | 0o111)


def apply_selection(blocks: List[Block], selection: Selection) -> List[Block]:
    result = []
    for b, lines in selection:
        if b >= len(blocks):
            fail(f"block {b + 1} does not exist (README has {len(blocks)})")
        block = blocks[b]
        if lines is not None:
            code_lines = block.code.splitlines()
            for l in lines:
                if l >= len(code_lines):
                    fail(f"line {l + 1} of block {b + 1} does not exist "
                         f"(block has {len(code_lines)})")
            block = block._replace(code="".join(code_lines[l] + "\n" for l in lines))
        result.append(block)
    return result


def format_ranges(nums: List[int]) -> str:
    """[0,1,2,4] -> '1-3+5' (1-based)."""
    parts = []
    start = prev = nums[0]
    for n in nums[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        parts.append(str(start + 1) if start == prev else f"{start + 1}-{prev + 1}")
        if n is not None:
            start = prev = n
    return "+".join(parts)


def format_spec(selection: Selection) -> str:
    return ",".join(
        str(b + 1) if lines is None else f"{b + 1}:{format_ranges(lines)}"
        for b, lines in selection
    )


def parse_position(text: str) -> int:
    """'1' -> 0. Raises ValueError for anything below 1."""
    n = int(text)
    if n < 1:
        raise ValueError(f"positions start at 1, got {n}")
    return n - 1


def parse_ranges(text: str) -> List[int]:
    nums = []
    for part in text.split("+"):
        lo, _, hi = part.partition("-")
        first, last = parse_position(lo), parse_position(hi or lo)
        if last < first:
            raise ValueError(f"reversed range {part!r}")
        nums.extend(range(first, last + 1))
    return nums


def parse_spec(spec: str) -> Selection:
    selection: Selection = []
    for item in filter(None, spec.split(",")):
        block, _, lines = item.partition(":")
        selection.append((parse_position(block), parse_ranges(lines) if lines else None))
    return selection


def ask(prompt: str, choices: dict) -> str:
    """Prompt until the answer matches a key in `choices`; return its value."""
    while True:
        try:
            answer = input(prompt).strip().lower()
        except EOFError:
            print()
            sys.exit(1)
        if answer in choices:
            return choices[answer]


LINE_CHOICES = {
    "a": "add", "add": "add",
    "s": "skip", "skip": "skip",
    "f": "finish", "finish": "finish",
    "q": "quit", "quit": "quit",
}
BLOCK_CHOICES = {**LINE_CHOICES, "p": "patch", "patch": "patch"}


def patch_block(code: str) -> List[int]:
    """Ask about each line; 'finish' skips this line and the rest of the block."""
    lines = code.splitlines()
    kept = []
    for n, line in enumerate(lines):
        print(f"  line {n + 1}/{len(lines)}: {paint(CYAN, line)}")
        choice = ask("  [a]dd, [s]kip, [f]inish, [q]uit? ", LINE_CHOICES)
        if choice == "add":
            kept.append(n)
        elif choice == "finish":
            break
        elif choice == "quit":
            sys.exit(1)
    return kept


def select_interactively(blocks: List[Block], candidates: List[int]) -> Selection:
    selection: Selection = []
    for n in candidates:
        block = blocks[n]
        print(f"\n--- block {n + 1}/{len(blocks)} ---")
        if block.heading is not None:
            print(paint(GREEN, block.heading))
        print(paint(CYAN, block.code), end="")
        choice = ask("[a]dd, [s]kip, [p]atch, [f]inish, [q]uit? ", BLOCK_CHOICES)
        if choice == "add":
            selection.append((n, None))
        elif choice == "patch":
            lines = patch_block(block.code)
            if lines:
                selection.append((n, lines))
        elif choice == "finish":
            break
        elif choice == "quit":
            sys.exit(1)
    return selection


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run all sh/bash code fences in a README as a single script."
    )
    parser.add_argument("readme", nargs="?", default="README.md", help="default: README.md")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "-i", "--interactive", action="store_true",
        help="choose which blocks to run, then confirm the full script",
    )
    mode.add_argument(
        "-r", "--rerun", metavar="SPEC",
        help="run a selection printed by a previous -i run, e.g. '1,2:1-3+5,4' "
             "(1-based block numbers, optionally :lines)",
    )
    start = parser.add_mutually_exclusive_group()
    # (only: run just the blocks under the matched headers; unique: error if
    # several headers match)
    header_modes = {
        "from_header": dict(only=False, unique=True),
        "only_header": dict(only=True, unique=True),
        "from_all": dict(only=False, unique=False),
        "only_all": dict(only=True, unique=False),
    }
    start.add_argument(
        "-q", "--from", dest="from_header", metavar="PATTERN",
        help="skip blocks before the header matching PATTERN and run the rest; "
             "PATTERN is a case-insensitive glob matching anywhere in the header, "
             "or the whole header with a leading '^'; error if several match",
    )
    start.add_argument(
        "-qq", "--only", dest="only_header", metavar="PATTERN",
        help="like -q, but only run the blocks directly under the matching header "
             "(with -i, behaves like -q)",
    )
    start.add_argument(
        "-qa", "--from-all", dest="from_all", metavar="PATTERN",
        help="like -q, but start from the first match if several headers match",
    )
    start.add_argument(
        "-qqa", "--only-all", dest="only_all", metavar="PATTERN",
        help="like -qq, but run the blocks under every matching header "
             "(with -i, behaves like -qa)",
    )
    parser.add_argument(
        "--export", metavar="FILE",
        help="write the script to FILE (executable, with a shebang) instead of running it",
    )
    parser.add_argument(
        "--python", action="store_true",
        help="experimental: run the python code fences instead of the sh/bash ones, "
             "always all of them, as one script (cannot be combined with -i, -r or -q*)",
    )
    parser.add_argument(
        "--no-headers", action="store_true",
        help="don't print each block's header before running it",
    )
    args = parser.parse_args()
    header_mode = next(((header_modes[d], getattr(args, d)) for d in header_modes
                        if getattr(args, d) is not None), None)
    if args.rerun is not None and header_mode:
        parser.error("-r cannot be combined with -q/-qq/-qa/-qqa")
    if args.python and (args.interactive or args.rerun is not None or header_mode):
        parser.error("--python always runs every python block, as later blocks may "
                     "depend on earlier ones; it cannot be combined with "
                     "-i/-r/-q/-qq/-qa/-qqa")

    with open(args.readme, encoding="utf-8") as f:
        markdown = f.read()
    preamble = (
        f"# {datetime.now().astimezone().isoformat(sep=' ', timespec='seconds')}\n"
        f"# {shlex.join(['readme-run'] + sys.argv[1:])}\n"
    )
    # An exported script may end up anywhere, so it is only colored on request.
    color = use_color(None if args.export else sys.stdout)

    if args.python:
        script = build_python_script(markdown, color, show_headers=not args.no_headers)
        if script is None:
            fail(f"no python blocks in {args.readme}")
        if args.export:
            write_script(args.export, "#!/usr/bin/env python3\n" + preamble + script)
            sys.exit(0)
        sys.exit(run_python(script, args.readme))

    blocks, headers = extract_blocks(markdown)

    # Blocks eligible to run (or to be offered in -i), as indices into `blocks`.
    candidates = list(range(len(blocks)))
    if header_mode:
        opts, pattern = header_mode
        matches = find_headers(headers, pattern, unique=opts["unique"])
        if opts["only"] and not args.interactive:
            candidates = [n for n in candidates if blocks[n].section in matches]
            if not candidates:
                fail(f"no sh/bash blocks directly under headers matching {pattern!r}")
        else:
            candidates = [n for n in candidates if blocks[n].section >= matches[0]]

    if args.interactive:
        selection = select_interactively(blocks, candidates)
    elif args.rerun is not None:
        try:
            selection = parse_spec(args.rerun)
        except ValueError:
            parser.error(f"invalid -r spec: {args.rerun!r}")
    else:
        selection = [(n, None) for n in candidates]

    export = f"--export {shlex.quote(args.export)} " if args.export else ""
    no_headers = "--no-headers " if args.no_headers else ""
    rerun_hint = "re-run with: readme-run {}{}-r {} {}".format(
        export, no_headers, shlex.quote(format_spec(selection)), shlex.quote(args.readme))
    preamble += f"# {rerun_hint}\n"
    script = build_script(apply_selection(blocks, selection), preamble, color,
                          show_headers=not args.no_headers)

    if args.interactive:
        print("\n--- script ---")
        print(paint(CYAN, script), end="")
        print("--------------")
        question = f"Export this script to {args.export}?" if args.export else "Run this script?"
        if ask(f"{question} [y/n] ", {"y": True, "yes": True, "n": False, "no": False}) is False:
            print(rerun_hint)
            sys.exit(1)

    if args.export:
        write_script(args.export, "#!/usr/bin/env bash\n" + script)
        returncode = 0
    else:
        returncode = subprocess.run(["bash", "-c", script]).returncode
    if args.interactive:
        print(rerun_hint)
    sys.exit(returncode)


if __name__ == "__main__":
    main()
