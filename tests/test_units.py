"""The pure functions: extraction, specs and header patterns."""

import pytest

from readme_run.cli import (
    Block,
    apply_selection,
    expand_pattern,
    extract_blocks,
    find_headers,
    format_spec,
    parse_spec,
)


# --- extraction ---


@pytest.mark.parametrize("info, extracted", [
    ("sh", True),
    ("bash", True),
    ("BASH", True),
    ("sh title=setup", True),
    ("", False),
    ("shell", False),
    ("console", False),
    ("zsh", False),
    ("python", False),
])
def test_only_sh_and_bash_fences_are_extracted(info, extracted):
    blocks, _ = extract_blocks(f"```{info}\ntrue\n```\n")
    assert [b.code for b in blocks] == (["true\n"] if extracted else [])


def test_indented_code_is_not_extracted():
    assert extract_blocks("text\n\n    rm important\n") == ([], [])


def test_fence_inside_list_is_dedented():
    blocks, _ = extract_blocks("1. Step\n\n   ```sh\n   echo hi\n   ```\n")
    assert [b.code for b in blocks] == ["echo hi\n"]


@pytest.mark.parametrize("line, expected", [
    ("$ echo hi", "echo hi"),
    ("echo hi", "echo hi"),
    ("$ $ echo hi", "$ echo hi"),
    ("$HOME/bin/tool", "$HOME/bin/tool"),
    ("  $ echo hi", "  $ echo hi"),
    ("echo a $ b", "echo a $ b"),
])
def test_prompt_stripping(line, expected):
    blocks, _ = extract_blocks(f"```sh\n{line}\n```\n")
    assert blocks[0].code == expected + "\n"


def test_prompt_is_stripped_from_every_line():
    blocks, _ = extract_blocks("```sh\n$ one\ntwo\n$ three\n```\n")
    assert blocks[0].code == "one\ntwo\nthree\n"


def test_blocks_record_their_most_recent_header():
    blocks, headers = extract_blocks(
        "```sh\na\n```\n# One\n## Two\n```sh\nb\n```\n```sh\nc\n```\n"
    )
    assert headers == [(1, "One"), (2, "Two")]
    assert blocks == [
        Block(None, "a\n", -1),
        Block("## Two", "b\n", 1),
        Block("## Two", "c\n", 1),
    ]


# --- specs ---


@pytest.mark.parametrize("spec, selection", [
    ("", []),
    ("1", [(0, None)]),
    ("1,3", [(0, None), (2, None)]),
    ("2:1", [(1, [0])]),
    ("2:1-3", [(1, [0, 1, 2])]),
    ("1,2:1-3+5,4", [(0, None), (1, [0, 1, 2, 4]), (3, None)]),
    ("3,1", [(2, None), (0, None)]),
    ("1:3+1", [(0, [2, 0])]),
])
def test_spec_round_trip(spec, selection):
    assert parse_spec(spec) == selection
    assert format_spec(selection) == spec


@pytest.mark.parametrize("spec, canonical", [
    ("1,,2,", "1,2"),
    ("1:1+2+3", "1:1-3"),
    ("1:2-2", "1:2"),
])
def test_spec_is_normalised(spec, canonical):
    assert format_spec(parse_spec(spec)) == canonical


@pytest.mark.parametrize("spec", ["x", "1:x", "1:1-x", "1:1++2", "1-2"])
def test_malformed_spec_is_rejected(spec):
    with pytest.raises(ValueError):
        parse_spec(spec)


@pytest.mark.xfail(strict=True, reason="SCOPE.md B8: out-of-range specs are accepted")
@pytest.mark.parametrize("spec", ["0", "1:0", "1:0-1", "1:2-1"])
def test_zero_and_reversed_ranges_are_rejected(spec):
    with pytest.raises(ValueError):
        parse_spec(spec)


def test_apply_selection_picks_blocks_and_lines_in_order():
    blocks = [Block("# A", "a1\na2\na3\n", 0), Block(None, "b1\n", -1)]
    picked = apply_selection(blocks, [(1, None), (0, [0, 2])])
    assert picked == [Block(None, "b1\n", -1), Block("# A", "a1\na3\n", 0)]


# --- header patterns ---


@pytest.mark.parametrize("pattern, glob", [
    ("foo", "*foo*"),
    ("*foo", "*foo*"),
    ("foo*", "*foo*"),
    ("*foo*", "*foo*"),
    ("f*o", "*f*o*"),
    ("^foo", "foo"),
    ("^foo*", "foo*"),
    ("^^foo", "^foo"),
    ("a^b", "*a^b*"),
    ("*", "*"),
    ("^", ""),
])
def test_expand_pattern(pattern, glob):
    assert expand_pattern(pattern) == glob


@pytest.mark.parametrize("pattern, expected", [
    ("install", ["Install", "Install from source", "Uninstall"]),
    ("^install", ["Install"]),
    ("^install*", ["Install", "Install from source"]),
    ("^*install", ["Install", "Uninstall"]),
    ("i*source", ["Install from source"]),
    ("v?.0", ["v1.0"]),
    ("v[12].0", ["v1.0"]),
    ("^^caret", ["^caret"]),
    (".", ["v1.0"]),
])
def test_find_headers(pattern, expected):
    texts = ["Install", "Install from source", "Uninstall", "v1.0", "^caret"]
    found = find_headers([(2, t) for t in texts], pattern, unique=False)
    assert [texts[n] for n in found] == expected
