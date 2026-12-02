# Changelog

All notable changes to this project are recorded here.

## [Unreleased]

### Added
- Fixed-depth Stockfish analysis with persisted per-move evidence, move labels, phase and critical-moment tags, per-side accuracy, and a cached serial worker.

## [0.1.0] - 2026-12-01

### Added
- SQLite storage and migrations for imported games, incremental cursors, and archive validators.
- Finished-game PGN parsing, serial public archive importers, and repeatable incremental sync for both supported services.
- Windows `uv` command equivalents, pre-commit hooks, and GitHub Actions checks with Stockfish and pip-audit.

## [0.0.1] - 2026-12-01

### Added
- Initial project scaffolding and engineering quality checks.
