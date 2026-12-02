# SPDX-FileCopyrightText: 2026 WSHAPER <42714629+WSHAPER@users.noreply.github.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Design tokens v1: a small JSON file in the task owner's Files that
re-brands the generated ``nextcloud`` theme.

The org-branding scenario: an organization wants its decks in ITS
colors and font without the instance admin repainting the whole
Nextcloud. The owner drops a tokens file at a conventional path
(default ``SlidePrepper/design-tokens.json``, admin-adjustable through
``SLIDEPREPPER_DESIGN_TOKENS_PATH``), and every deck that owner
generates (authoring task, chat tool schedule and re-render alike: they
all resolve the branded theme through the same
:func:`marp_slides.task_worker._resolve_theming_values` seam) carries
the token branding INSTEAD of the instance theming for every axis the
tokens own: colors and the font replace their instance-derived
counterparts outright (the file does not merge with them), while the
instance background IMAGE survives under a scrim of the token color,
so org branding composes with the instance's imagery instead of
erasing it.

A generation task can also name a tokens file PER DECK through the
optional ``tokens_file`` input (a picked file id, resolved by
:func:`read_design_tokens_by_id` through this same parse chain): the
picked file overrides the conventional path for that one task, and an
unusable picked file falls back to the conventional chain rather than
failing the deck.

v1 is deliberately shallow: two colors, one font family and a scrim
opacity, exactly the branding surface the generated theme CSS
parameterizes today (see
:func:`marp_slides.theming.generate_theme_css`). No raw CSS, no sizes,
no spacing: slide geometry stays template-fixed so the per-slide
overflow guarantee survives custom branding. A token font resolves BY
FAMILY NAME through CSS with the bundled Inter as the fallback; no font
file is fetched (a v1 limitation: a font the render environment does
not have installed silently falls through to Inter).

Fail-soft by contract, because a branding file must never fail a deck:

- a MISSING file is exactly today's behavior: the instance theming (or
  its stock defaults) applies, one DEBUG log line;
- a MALFORMED file (not JSON, not an object, unknown keys, invalid
  values, oversize) is ignored the same way with one WARNING naming the
  file and the precise parse error, and the instance theming applies;
- an UNREADABLE pair (an explicit ``color_text`` on the brand color
  below the WCAG large-text floor) keeps the file but logs one WARNING
  naming the file and the measured contrast: a branding choice is the
  owner's to make, but a deck that passes every gate and ships hard to
  read must at least leave a trace. The derived pairing (absent
  ``color_text``) always clears the floor, because it picks whichever of
  black/white contrasts more;
- a DAV read error (no impersonation, unreachable namespace) degrades
  like a missing file: DEBUG, never a task failure.

The schema validates STRICTLY (:func:`parse_design_tokens`): unknown
keys are a file error, so a typo'd key cannot silently no-op. The same
strictness is the injection guard: a font family name may only carry
characters that are inert both inside the CSS string it is interpolated
into (no quotes, no backslash) and inside a ``<style>`` element of the
HTML deliverable (no angle brackets), so a tokens file can smuggle
neither CSS nor HTML.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from typing import Any

from .theming import (
    THEMING_DEFAULTS,
    WCAG_LARGE_TEXT_CONTRAST_FLOOR,
    ThemingValues,
    contrast_ratio,
    wcag_text_color,
)

LOGGER = logging.getLogger("marp_slides.design_tokens")

#: Knob values that disable token discovery instance-wide (an
#: organization whose decks must always carry the instance theming has a
#: lever that does not depend on every user deleting their file).
#: Case-insensitive.
DISABLED_TOKENS_PATHS = ("-", "off")

#: The token keys of schema v1, derived from what the theme CSS
#: parameterizes: the slide background color, its paired text color,
#: the slide font family, and the scrim opacity over a background
#: image (the manual override of the auto-computed alpha). Nothing
#: else is steerable in v1.
TOKEN_KEYS = ("color", "color_text", "font_family", "scrim_opacity")

#: Path of the published JSON Schema (draft 2020-12) of the tokens
#: file, relative to the repository root: the machine-readable
#: contract for apps that WRITE a tokens file. Nothing in the app
#: loads it — the strict parser below IS the runtime validation.
DESIGN_TOKENS_SCHEMA_PATH = "evals/schema/design-tokens.schema.json"

#: Raw-byte cap for the tokens file. Three keys never need more than a
#: few hundred bytes; anything past this cap is a wrong file (or a
#: hostile one) and is rejected as malformed rather than parsed.
MAX_TOKENS_BYTES = 64 * 1024

#: Strict color format: ``#RRGGBB`` or the ``#RGB`` short form, both
#: case-insensitive (the same shapes :func:`marp_slides.theming._rgb`
#: widens). Everything else ('red', 'rgb(...)', a bare int) is a file
#: error.
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")

#: ``#RGB`` short-form digit count (the other length the color parser
#: accepts besides the 6-digit ``#RRGGBB``).
_SHORT_HEX_DIGITS = 3

#: The control-character bounds a font family name rejects: C0 controls
#: (below 32) and DEL (127).
_CONTROL_CHAR_MAX = 32
_DEL_CHAR = 127

#: Font family name cap: real family names are short ("Atkinson
#: Hyperlegible", "Noto Sans"); the cap keeps a pathological blob from
#: riding the theme CSS.
_MAX_FONT_FAMILY_CHARS = 128

#: Characters a font family name must never carry. Double quote and
#: backslash break out of the quoted CSS string the name is interpolated
#: into; angle brackets would close the ``<style>`` element of the
#: standalone HTML deliverable (HTML parsing inside <style> does not
#: respect CSS string quoting); braces and semicolon are inert there
#: but belong to no family name, so they are rejected on the same
#: whitelist discipline. Control characters are rejected outright.
_FORBIDDEN_FONT_CHARS = set('"\\`<>{};')


class DesignTokensError(ValueError):
    """A design tokens file failed strict schema validation; the message
    is precise (it names the offending key/value) and safe to log."""


@dataclass(frozen=True)
class DesignTokens:
    """The validated v1 tokens: the branding values a tokens file
    contributes. Every field is always set: an absent color keeps the
    stock theming default and an absent text color is DERIVED from the
    effective color's luminance (never the instance theming: the file
    replaces instance-derived branding, so a partial file is partial
    stock-or-derived branding, not a mix of two sources). The one
    optional field is ``scrim_opacity``: None means the theme's
    contrast solve computes the scrim alpha, and a chosen value (the
    manual override) rides the values into the background-image rule."""

    color: str
    color_text: str
    font_family: str
    scrim_opacity: float | None = None

    def overlay(self, base: ThemingValues) -> ThemingValues:
        """Apply the tokens OVER the instance-derived values: the token
        colors and font win, and the background IMAGE survives them (a
        token-branded deck still carries the instance photo, under a
        scrim of the token color instead of the instance color, so the
        org palette composes with the instance's imagery rather than
        erasing it). A plain-COLOR background is itself a color choice,
        and colors are the tokens' domain: it is cleared, so the flat
        token color covers every slide with its coherent derived-or-
        explicit text pairing (there is no scrim to mediate a token text
        color over an admin-chosen hex, and no warning path would catch
        the mismatch). The cache-buster survives with the image URL it
        belongs to. Every instance-specific field the CSS does not
        consume is still cleared rather than leaked (an instance slogan
        in an org deck would be a branding bug if a future consumer ever
        surfaced it), and the unused element-color fields go
        token-coherent for the same reason. Returns a new values object;
        ``base`` is untouched."""
        return replace(
            base,
            color=self.color,
            color_text=self.color_text,
            color_element_bright=self.color,
            color_element_dark=self.color,
            background=("" if base.background.startswith("#") else base.background),
            background_text=self.color_text,
            slogan="",
            name="",
            font_family=self.font_family,
            scrim_opacity=self.scrim_opacity,
        )


def parse_design_tokens(document: object) -> DesignTokens:
    """Strictly validate a parsed tokens document and build the
    :class:`DesignTokens`.

    Raises :class:`DesignTokensError` for everything outside the v1
    schema: a non-object root, unknown keys (listed in the message, so a
    typo names itself), malformed colors, a scrim opacity that is not a
    number between 0.0 and 1.0, or a font family name that is
    empty, oversize, or carries characters forbidden by the injection
    guard. Colors normalize to the lowercase 6-digit form (the short
    ``#RGB`` form widens) so the generated CSS carries one shape. An
    absent ``color_text`` is derived from the effective color's
    luminance (:func:`marp_slides.theming.wcag_text_color`), so a light
    brand color automatically pairs with dark text.
    """
    if not isinstance(document, dict):
        raise DesignTokensError(
            f"the design tokens file must contain a JSON object, got "
            f"{type(document).__name__}"
        )
    unknown = sorted(str(key) for key in document if key not in TOKEN_KEYS)
    if unknown:
        raise DesignTokensError(
            f"unknown design token key(s) {', '.join(unknown)}; the v1 "
            f"schema accepts exactly {', '.join(TOKEN_KEYS)}"
        )
    color = _parse_color(document.get("color"), "color", THEMING_DEFAULTS["color"])
    color_text = _derive_or_parse_color_text(document.get("color_text"), color)
    font_family = _parse_font_family(document.get("font_family"))
    scrim_opacity = _parse_scrim_opacity(document.get("scrim_opacity"))
    return DesignTokens(
        color=color,
        color_text=color_text,
        font_family=font_family,
        scrim_opacity=scrim_opacity,
    )


def _derive_or_parse_color_text(value: object, color: str) -> str:
    """The paired text color: an EXPLICIT value validates like any other
    color; an ABSENT value is DERIVED from the luminance of the effective
    ``color`` (dark text on light backgrounds, white on dark), the same
    derivation Nextcloud's theming applies when a primary color is set
    without a text color. The stock white is never paired blindly with a
    light token color: ``{"color": "#f5f5f5"}`` must not render white on
    near-white (the deck would pass every gate and ship unreadable)."""
    if value is None:
        return wcag_text_color(color)
    return _parse_color(value, "color_text", THEMING_DEFAULTS["color-text"])


def _parse_color(value: object, key: str, default: str) -> str:
    """One token color: ``#RRGGBB``/``#RGB``, normalized to lowercase
    6-digit; absent keeps the stock default; anything else is a file
    error naming the key and the value."""
    if value is None:
        return default
    if not isinstance(value, str) or _HEX_COLOR_RE.match(value.strip()) is None:
        raise DesignTokensError(
            f"the design token {key!r} must be a '#RRGGBB' (or '#RGB') "
            f"hex color string, got {value!r}"
        )
    digits = value.strip().removeprefix("#").lower()
    if len(digits) == _SHORT_HEX_DIGITS:
        digits = "".join(ch * 2 for ch in digits)
    return f"#{digits}"


def _parse_font_family(value: object) -> str:
    """The token font family: a non-empty name (after stripping) of at
    most :data:`_MAX_FONT_FAMILY_CHARS` characters, none of them in the
    injection-guard set and none a control character; absent keeps the
    stock Inter-first stack (represented as the empty string)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DesignTokensError(
            f"the design token 'font_family' must be a font family name "
            f"string, got {value!r}"
        )
    name = value.strip()
    if not name or len(name) > _MAX_FONT_FAMILY_CHARS:
        raise DesignTokensError(
            f"the design token 'font_family' must be a font family name "
            f"of 1 to {_MAX_FONT_FAMILY_CHARS} characters"
        )
    for char in name:
        if (
            char in _FORBIDDEN_FONT_CHARS
            or ord(char) < _CONTROL_CHAR_MAX
            or ord(char) == _DEL_CHAR
        ):
            raise DesignTokensError(
                f"the design token 'font_family' {name!r} carries a "
                f"character family names cannot have ({char!r}); quotes, "
                "backslashes, angle brackets, braces and semicolons are "
                "rejected on purpose"
            )
    return name


def _parse_scrim_opacity(value: object) -> float | None:
    """The scrim opacity knob: a JSON number between 0.0 and 1.0
    (endpoints included; ``0`` and ``1`` widen to the float forms).
    Absent means None, the theme's contrast solve computes the alpha.
    Everything else is a file error naming the value: a boolean is not
    a number (JSON ``true`` must not ride the CSS as ``1.0``), a
    string is not a number (``"0.5"`` rejects rather than parses,
    because silently coercing shapes hides what the file actually
    says), and NaN/Infinity fail the range test. Out-of-range values
    are rejected rather than clamped for the same reason: a clamped
    opacity would log nothing and render something the owner never
    wrote."""
    if value is None:
        return None
    hint = (
        "the design token 'scrim_opacity' must be a number between "
        f"0.0 and 1.0, got {value!r}"
    )
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DesignTokensError(hint)
    opacity = float(value)
    if not 0.0 <= opacity <= 1.0:
        raise DesignTokensError(hint)
    return opacity


def read_design_tokens(nc: Any, path: str) -> DesignTokens | None:
    """Read the task owner's tokens file over DAV and validate it;
    fail-soft by the module contract (None on any problem, never a
    raise).

    Runs under the TASK'S AMBIENT DAV IMPERSONATION: ``process_task``
    stamps the task owner on the session before the pipeline starts and
    nothing inside a task body re-points it, so a plain ``by_path``
    lookup resolves inside the owner's Files without threading the user
    id through every measurement helper. A session without
    impersonation (or a DAV outage) fails like a missing file: DEBUG,
    instance theming, deck proceeds.

    The read is STATELESS; the task worker memoises it once per task
    (see :func:`marp_slides.task_worker._task_design_tokens`), so this
    function still guards its own memory: the reported size from the
    ``by_path`` result is checked against the byte cap BEFORE the
    download, because ``download`` buffers the whole file into worker
    memory (the post-download length check stays as a backstop for a
    lying or missing size report), exactly like the deck-image fetch.

    A path of ``-`` or ``off`` (case-insensitive, the instance-wide off
    switch) returns None immediately: no DAV call at all.
    """
    normalized = path.strip()
    if not normalized:
        LOGGER.debug("no design tokens path configured; instance theming applies")
        return None
    if normalized.lower() in DISABLED_TOKENS_PATHS:
        LOGGER.debug(
            "design tokens discovery is disabled ('%s'); instance theming applies",
            path,
        )
        return None
    files = getattr(nc, "files", None)
    by_path = getattr(files, "by_path", None)
    download = getattr(files, "download", None)
    if by_path is None or download is None:
        LOGGER.debug("no Files API available; design tokens do not apply")
        return None
    try:
        node = by_path(path)
    except Exception as exc:  # noqa: BLE001 - an unreadable namespace is an absent file
        LOGGER.debug(
            "design tokens lookup at '%s' failed (%s); instance theming applies",
            path,
            exc,
        )
        return None
    if node is None or getattr(node, "is_dir", False):
        LOGGER.debug("no design tokens file at '%s'; instance theming applies", path)
        return None
    data = _download_tokens_node(download, node, path)
    return None if data is None else _tokens_from_bytes(data, path)


def read_design_tokens_by_id(nc: Any, file_id: int) -> tuple[DesignTokens | None, str]:
    """Read a PICKED tokens file by its Nextcloud file id (the generation
    task's optional ``tokens_file`` input): the same size cap, the same
    download seam and the SAME strict parse chain as
    :func:`read_design_tokens`, differing only in how the node is found
    (``by_id`` for an id the server already resolved and access-checked
    at schedule time, not ``by_path`` under the ambient impersonation).

    Returns ``(tokens, label)``: the validated tokens (None on any
    problem, never a raise, so the caller falls back to the
    conventional-path file) and the label naming the picked file (its
    Files path, its name, or a file-id fallback) for the caller's logs.
    A picked file is EXPECTED to exist, so an unresolvable id or a
    folder is one WARNING, not the by-path read's DEBUG: the owner
    deliberately chose this file and silence would hide why the deck
    did not carry it."""
    files = getattr(nc, "files", None)
    by_id = getattr(files, "by_id", None)
    download = getattr(files, "download", None)
    if by_id is None or download is None:
        LOGGER.debug("no Files API available; the picked design tokens file is skipped")
        return None, f"file id {file_id}"
    try:
        node = by_id(file_id)
    except Exception as exc:  # noqa: BLE001 - a branding file must never fail a task
        LOGGER.warning(
            "the picked design tokens file (file id %s) could not be looked up "
            "(%s); the conventional-path file applies",
            file_id,
            exc,
        )
        return None, f"file id {file_id}"
    label = _picked_file_label(node, file_id)
    if node is None or getattr(node, "is_dir", False):
        LOGGER.warning(
            "the picked design tokens file (file id %s) is not a readable "
            "file; the conventional-path file applies",
            file_id,
        )
        return None, label
    data = _download_tokens_node(download, node, label)
    if data is None:
        return None, label
    return _tokens_from_bytes(data, label), label


def _picked_file_label(node: Any, file_id: int) -> str:
    """The label naming a picked file in messages: its Files path when
    the node exposes one, its name otherwise, a file-id fallback when
    even those are absent."""
    user_path = str(getattr(node, "user_path", "") or "").strip().strip("/")
    if user_path:
        return user_path
    name = str(getattr(node, "name", "") or "").strip()
    return name or f"file id {file_id}"


def _download_tokens_node(download: Any, node: Any, label: str) -> bytes | None:
    """The shared read tail of both tokens readers: the pre-download size
    cap and the download itself, fail-soft with ``label`` naming the
    file (None on either problem)."""
    reported = getattr(getattr(node, "info", None), "content_length", None)
    if isinstance(reported, int) and reported > MAX_TOKENS_BYTES:
        _warn_oversize(label, reported)
        return None
    try:
        return bytes(download(node))
    except Exception as exc:  # noqa: BLE001 - a branding file must never fail a task
        LOGGER.warning(
            "the design tokens file '%s' could not be read (%s); the "
            "instance theming applies",
            label,
            exc,
        )
        return None


def _warn_oversize(path: str, size: int) -> None:
    """The oversize WARNING (shared by the pre-download size check and the
    post-download backstop): the file is ignored, the instance theming
    applies."""
    LOGGER.warning(
        "the design tokens file '%s' is %d bytes (the cap is %d) and is "
        "ignored; the instance theming applies",
        path,
        size,
        MAX_TOKENS_BYTES,
    )


def _tokens_from_bytes(data: bytes, path: str) -> DesignTokens | None:
    """Decode and strictly validate the downloaded tokens bytes; the
    malformed paths (oversize, not UTF-8/JSON, schema violation) each
    log one WARNING naming the file and the precise reason and return
    None so the caller's fail-soft contract holds. The oversize check is
    the BACKSTOP: the caller already refuses oversize nodes before the
    download, and this catches a lying or absent size report."""
    if len(data) > MAX_TOKENS_BYTES:
        _warn_oversize(path, len(data))
        return None
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        LOGGER.warning(
            "the design tokens file '%s' is not valid JSON and is ignored "
            "(%s); the instance theming applies",
            path,
            exc,
        )
        return None
    try:
        tokens = parse_design_tokens(document)
    except DesignTokensError as exc:
        LOGGER.warning(
            "the design tokens file '%s' is ignored (%s); the instance theming applies",
            path,
            exc,
        )
        return None
    _warn_unreadable_pair(tokens, path)
    return tokens


def _warn_unreadable_pair(tokens: DesignTokens, path: str) -> None:
    """WARNING (not a file error) when the effective color pair falls
    below the WCAG large-text floor: the file is still honored (fail-soft
    by the module contract; a branding choice is the owner's to make),
    but such a deck passes every gate and ships hard to read, so the
    decision must at least be visible in the log. Only an EXPLICIT pair
    can land here: the derived pairing picks whichever of black/white
    contrasts more, which never drops below ~4.5:1."""
    ratio = contrast_ratio(tokens.color, tokens.color_text)
    if ratio < WCAG_LARGE_TEXT_CONTRAST_FLOOR:
        LOGGER.warning(
            "the design tokens file '%s' pairs %s text on %s (contrast "
            "%.2f:1, the WCAG large-text floor is %.1f:1); the file is "
            "honored but the deck may be hard to read",
            path,
            tokens.color_text,
            tokens.color,
            ratio,
            WCAG_LARGE_TEXT_CONTRAST_FLOOR,
        )
