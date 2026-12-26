# Things I need from the project owner

- Before the real Chess.com live smoke test, replace the `IMPORT_USER_AGENT` placeholder in your local `.env` with a contact email. Chess.com requests contact information in the User-Agent; the importer reads the header from `.env` and will not invent a real email.
- Before running the analysis worker on Windows, set `STOCKFISH_PATH` in `.env` to the installed Stockfish executable. The default command name works only when Stockfish is on `PATH`.
- Add GitHub Actions secrets only when a feature needs them; I do not have access to change repository settings. (`main` is pushed and branch protection is already enabled.)
- Provide an LLM API key only if you want to test a paid provider; the mock provider should be used for local tests.
- In M9, fill the `my_label` column in `eval/label_sheet.csv` after it is generated. Only you can provide ground-truth labels.
- For detector v2, import and analyze your real games before I can measure the share of moves labeled mistake/blunder or the deeper-pass cost. Both are **not measured** yet because the configured personal database has 0 games and 0 completed analyses. Run your existing import and analysis worker commands, then ask me to rerun those measurements.
- Before any M4b rule rewrite, generate `eval/label_sheet.csv` with the command in `eval/README.md` and fill its `my_label` column. Keep both that file and its provenance companion private; held-out labels are required to decide whether a rewrite helps.
