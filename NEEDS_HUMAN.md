# Things I need from the project owner

- Before the real Chess.com live smoke test, replace the `IMPORT_USER_AGENT` placeholder in your local `.env` with a contact email. Chess.com requests contact information in the User-Agent; the importer reads the header from `.env` and will not invent a real email.
- Before running the analysis worker on Windows, set `STOCKFISH_PATH` in `.env` to the installed Stockfish executable. The default command name works only when Stockfish is on `PATH`.
- Push the merged `main` branch to `origin` to trigger remote CI, and enable branch protection for `main`. Add GitHub Actions secrets only when a feature needs them; I do not have access to change repository settings.
- Provide an LLM API key only if you want to test a paid provider; the mock provider should be used for local tests.
- In M9, fill the `my_label` column in `eval/label_sheet.csv` after it is generated. Only you can provide ground-truth labels.
