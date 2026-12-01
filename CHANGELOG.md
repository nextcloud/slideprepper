<!--
SPDX-FileCopyrightText: 2026 WSHAPER <42714629+WSHAPER@users.noreply.github.com>
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- "Generate a slide deck" (`slideprepper:slide_deck_generation`) TaskProcessing task type, which turns a user prompt into every deliverable by default (editable PPTX, standalone HTML presentation and PDF, plus the retained Marp Markdown source), narrowed per task with the `output_format` and `theme` inputs.
- "Re-render deck" (`slideprepper:re_render`) TaskProcessing task type, which rebuilds a deck from an edited Markdown source with no language model involved.
- Image inputs as Nextcloud file ids, access-checked by the server for the requesting user (PNG and JPEG, and WebP accepted via PNG transcode on ingest).
- Resumable generation: failed attempts keep their completed slides as a draft checkpoint, and a follow-up task continues from it.
- Deliverables and drafts written to the requesting user's Files, each deck in its own `SlidePrepper/<deck-stem>/` subdirectory.
- Slide overflow gates measured in headless Chromium, with per-slide density budgeting in the authoring prompt.
- File-picker inputs in the task forms: the re-render deck source, design tokens, custom theme CSS and the per-deck background image, all picked from the user's Files.
- User background images: the branded theme uses the task owner's saved background image, falling back to the admin's.
- Design tokens: a JSON file in the task owner's Files re-brands the `nextcloud` theme — colors, font family and the scrim opacity over the background image — with strict schema validation and fail-soft discovery.
- Custom Marp themes: a CSS file in the task owner's Files, validated by a fixed probe deck (the geometry gatekeeper) and a static lint before any render.
- Admin settings form (declarative settings, also settable with occ) layered over the environment fallbacks, with a 30-second read-through cache in the worker loop.

### Changed

- The platform identity was renamed to SlidePrepper (`slideprepper` app id, `SlidePrepper` namespace); the Python package keeps the historical `marp_slides` module name.

<!-- Links -->

[Unreleased]: https://github.com/nextcloud/slideprepper/commits/main
