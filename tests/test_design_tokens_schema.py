# SPDX-FileCopyrightText: 2026 WSHAPER <42714629+WSHAPER@users.noreply.github.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The published design-tokens JSON Schema pinned to the strict parser.

The schema at ``schema/design-tokens.schema.json`` is the
machine-readable contract for apps that WRITE a tokens file; this
module keeps it honest: the schema's key set is asserted directly
against the parser's ``TOKEN_KEYS``, and over a corpus that includes
the tokens fixture and the hostile documents ``tests/test_design_tokens.py``
uses, every document ``parse_design_tokens`` accepts must validate
against the schema, and every JSON-representable document it rejects
with ``DesignTokensError`` must fail validation. The corpus pins the
parser's exact leniency, not just its
strictness: leading/trailing whitespace is stripped before every value
check (the corpus carries the Unicode corners of that strip set), the
font-family cap counts the STRIPPED name, and an explicit null behaves
like an absent key.

Two classes of hostile value stay outside the corpus on purpose: NaN
and Infinity are not JSON (``json.dumps`` refuses to emit them, and NaN
would slip past the schema's minimum and maximum besides, since every
comparison with NaN is false — the dedicated test below asserts that
boundary), and a JSON integer too large for ``float()`` raises
``OverflowError`` out of the parser instead of ``DesignTokensError``
(a pre-existing parser edge recorded for a follow-up, outside this
schema pin). The corpus therefore covers exactly the documents that
are both JSON-representable and answered by the parser with either
tokens or ``DesignTokensError``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from marp_slides.design_tokens import (
    DESIGN_TOKENS_SCHEMA_PATH,
    TOKEN_KEYS,
    DesignTokensError,
    parse_design_tokens,
)

jsonschema = pytest.importorskip(
    "jsonschema",
    reason=(
        "the design-tokens schema parity pin needs jsonschema; it is "
        "pinned in requirements_dev.txt (pip install -r "
        "requirements_dev.txt enables this module)"
    ),
)

REPO_ROOT = Path(__file__).resolve().parent.parent

#: The published artifact, resolved through the parser module's
#: constant so moving either side breaks loudly here.
SCHEMA_PATH = REPO_ROOT / DESIGN_TOKENS_SCHEMA_PATH

#: The tokens fixture under fixtures/ — the README's documented example
#: file, the one document a consumer can copy verbatim.
FIXTURE_PATH = REPO_ROOT / "fixtures" / "design-tokens.json"

#: A full valid v1 file, the shape the README documents.
FULL_FILE = {
    "color": "#3a1b5d",
    "color_text": "#f5f0e8",
    "font_family": "IBM Plex Sans",
}

#: Every invalid color the parser tests use (plus a list shape),
#: asserted against BOTH color keys: the text color validates like any
#: other color.
_INVALID_COLORS = [
    "red",
    "#12345",
    "#1234567",
    "rgb(1, 2, 3)",
    "",
    123,
    ["#ffffff"],
]

#: Every injection-shaped font name the parser tests use.
_INVALID_FONTS = [
    "",  # empty
    "   ",  # whitespace only
    '"Quoted"',  # breaks the CSS string
    "back\\slash",  # the CSS escape
    "</style>",  # breaks out of the HTML <style> element
    "a{b}",  # braces
    "a;b",  # semicolon
    "line\nbreak",  # control character
    "x" * 129,  # past the cap
    42,  # not a string
]

#: Documents the parser accepts. The whitespace-padded and null
#: spellings pin the strip() semantics: whitespace is tolerated around
#: values (U+00A0 and U+001C are in the strip set, a U+FEFF BOM is
#: not), and explicit nulls behave exactly like absent keys.
ACCEPTED: list[object] = [
    {},  # the empty file: every stock default
    dict(FULL_FILE),
    {**FULL_FILE, "scrim_opacity": 0.8},
    {"color": "#123456"},  # partial file: derived text color
    {"color": "#f5f5f5"},  # light brand color: dark text derived
    {"color": "#1a1a2e"},  # dark brand color: white text derived
    {"color": "#1AF", "color_text": "#FfFfFf"},  # short form, mixed case
    {"color": "#ABC"},
    {"color": " #1aF "},  # padded, short form, mixed case
    {"color": "#abc\n"},  # trailing newline
    {"color": "\t#ABCDEF  "},
    {"color": "\xa0#ffffff\xa0"},  # NBSP: strippable whitespace
    {"color": "\x1c#ffffff"},  # U+001C: stripped by Python, not by \s
    {"color": "#f5f5f5", "color_text": "#ffffff"},  # low contrast: honored
    {"color": None, "color_text": None, "font_family": None, "scrim_opacity": None},
    {"color_text": "#FfFfFf"},  # text color alone: color stays stock
    {"font_family": "Atkinson Hyperlegible"},
    {"font_family": "Noto Sans"},
    {"font_family": "Boss's New"},  # apostrophes are name punctuation
    {"font_family": "  Noto Sans  "},  # padded name
    {"font_family": "x" * 128},  # exactly at the cap
    {"font_family": "x" * 128 + "   "},  # the cap counts the STRIPPED name
    {"font_family": "  " + "x" * 128},
    {"font_family": "😀" * 128},  # astral plane: the cap counts code points
    {"font_family": "x */ /* @theme gaia */ y"},  # hostile but inert
    {"font_family": "a\u2028b"},  # U+2028 is a name char, not a control
    {"font_family": "Inter"},
    {"scrim_opacity": 0.8},
    {"scrim_opacity": 0.55},
    {"scrim_opacity": 0},
    {"scrim_opacity": 0.0},
    {"scrim_opacity": -0.0},
    {"scrim_opacity": 1},
    {"scrim_opacity": 1.0},
]

#: Documents the parser rejects. NaN and Infinity are deliberately
#: absent (not JSON — see the module docstring and the dedicated test).
REJECTED: list[object] = [
    [],  # not an object
    "a string",
    42,
    None,
    {**FULL_FILE, "primary": "#000000"},  # unknown key
    {**FULL_FILE, "colour": "#000000"},  # the typo the strictness names
    {**FULL_FILE, "primary": 1, "secondary": 2},
    {"color": "#123456 extra"},  # whitespace inside a value is not stripped
    {"color": "\ufeff#ffffff"},  # BOM: not strippable, not a hex digit
    {"font_family": "x" * 63 + "\t" + "x" * 64},  # a control char inside
    {"font_family": " \t "},  # whitespace only, controls included
    {"scrim_opacity": 1.5},
    {"scrim_opacity": -0.1},
    {"scrim_opacity": "banana"},
    {"scrim_opacity": "0.5"},
    {"scrim_opacity": True},
    {"scrim_opacity": False},
    {"scrim_opacity": [0.5]},
]
REJECTED += [{"color": value} for value in _INVALID_COLORS]
REJECTED += [{"color_text": value} for value in _INVALID_COLORS]
REJECTED += [{"font_family": value} for value in _INVALID_FONTS]

_SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
_VALIDATOR = jsonschema.Draft202012Validator(_SCHEMA)


def test_schema_is_a_legal_draft_2020_12_document() -> None:
    """The artifact must be a legal 2020-12 schema: the meta-schema
    check catches a typo'd keyword or an uncompilable pattern here,
    instead of shipping a silently broken contract."""
    jsonschema.Draft202012Validator.check_schema(_SCHEMA)
    assert _SCHEMA["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_schema_lives_at_the_published_path() -> None:
    """The path constant is the single in-repository source of the
    published path; a move of the file must change it (and this test)."""
    assert DESIGN_TOKENS_SCHEMA_PATH == "schema/design-tokens.schema.json"
    assert SCHEMA_PATH.is_file()


def test_schema_key_set_is_exactly_the_token_keys() -> None:
    """The drift a corpus cannot see: a new parser key with no schema
    property keeps every corpus row green (``additionalProperties:
    false`` rejects the key and no corpus row uses it), exactly how a
    stale consumer mirror went unnoticed before this schema existed.
    The key sets are therefore pinned to each other directly; the
    corpus pins what each key accepts."""
    assert set(_SCHEMA["properties"]) == set(TOKEN_KEYS)


def test_schema_identifies_itself_as_v1() -> None:
    """The ``$id`` is the version identity a consumer's mirror records;
    a v2 schema must carry a new one, never silently replace this."""
    assert _SCHEMA["$id"] == "urn:nextcloud:slideprepper:design-tokens:v1"


def test_changelog_records_the_schema_and_every_key() -> None:
    """The publication's second half: schema changes are recorded in
    the changelog so a mirror can be updated in the same change. The
    pin makes a key-set change (or a new published path) without a
    matching changelog line a failure here, not a silent stale mirror."""
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert DESIGN_TOKENS_SCHEMA_PATH in changelog
    for key in TOKEN_KEYS:
        assert f"`{key}`" in changelog, key


@pytest.mark.parametrize("document", ACCEPTED)
def test_accepted_documents_validate(document: object) -> None:
    """Every document the parser accepts must validate: the corpus
    asserts its own label (parse must not raise), so a document that
    stopped being accepted fails here instead of quietly switching
    sides."""
    parse_design_tokens(document)
    errors = sorted(error.message for error in _VALIDATOR.iter_errors(document))
    assert errors == [], errors


@pytest.mark.parametrize("document", REJECTED)
def test_rejected_documents_fail_validation(document: object) -> None:
    """Every JSON-representable document the parser rejects must fail
    validation: strict means a typo'd key or a smuggled value cannot
    pass the published contract either."""
    with pytest.raises(DesignTokensError):
        parse_design_tokens(document)
    assert not _VALIDATOR.is_valid(document)


def test_fixture_file_parses_validates_and_is_the_readme_example() -> None:
    """The tokens fixture under fixtures/ is the README's example file:
    the parser accepts it, the schema validates it, and the README's
    Design tokens example block is pinned to it, so a consumer copying
    either starts from a working file."""
    document = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    parse_design_tokens(document)
    assert _VALIDATOR.is_valid(document)
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("## Design tokens", 1)[1]
    example = section.split("```json", 1)[1].split("```", 1)[0]
    assert json.loads(example) == document


def test_non_json_hostile_values_stay_outside_the_schema_corpus() -> None:
    """The carve-out boundary is exactly "what json.dumps will emit":
    NaN and Infinity are not JSON, so they cannot be corpus rows; the
    parser's rejection of both is pinned in test_design_tokens.py."""
    for value in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            json.dumps({"scrim_opacity": value}, allow_nan=False)
