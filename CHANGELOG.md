# Changelog

All notable changes to this project are recorded here.

## [Unreleased]

## [0.2.0] - 2026-12-03

### Added
- Fixed-depth Stockfish analysis with persisted per-move evidence, move labels, phase and critical-moment tags, per-side accuracy, and a cached serial worker.
- Hand-checked default-depth analysis positions and tests for classification boundaries and cached job processing.

### Changed
- Recorded engine name, version, and search depth with every analysis and included all three in cache matching.
- Pinned local and CI analysis to the official Stockfish 19 release; CI verifies its archive checksum.

## [0.1.0] - 2026-12-01

### Added
- SQLite storage and migrations for imported games, incremental cursors, and archive validators.
- Finished-game PGN parsing, serial public archive importers, and repeatable incremental sync for both supported services.
- Windows `uv` command equivalents, pre-commit hooks, and GitHub Actions checks with Stockfish and pip-audit.

## [0.0.1] - 2026-12-01

### Added
- Initial project scaffolding and engineering quality checks.
