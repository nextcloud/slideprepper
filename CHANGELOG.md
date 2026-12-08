# Changelog

All notable changes to this repository's published contracts are
documented in this file. It begins with the publication of the
design-tokens schema; from here on, every change to that schema's key
set or to what a key accepts lands here in the same change, so an app
that mirrors the contract to write `SlidePrepper/design-tokens.json`
can update its mirror before writing a file SlidePrepper would ignore.

## [Unreleased]

### Added

- Published the design-tokens writer contract as a JSON Schema:
  `schema/design-tokens.schema.json` (draft 2020-12, `$id`
  `urn:nextcloud:slideprepper:design-tokens:v1`). v1 keys: `color`,
  `color_text`, `font_family`, `scrim_opacity` — every key optional, an
  explicit `null` behaves like an absent key, unknown keys are invalid.
