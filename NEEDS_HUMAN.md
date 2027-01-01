# Things I need from the project owner

- Before the real Chess.com live smoke test, replace the `IMPORT_USER_AGENT` placeholder in your local `.env` with a contact email. Chess.com requests contact information in the User-Agent; the importer reads the header from `.env` and will not invent a real email.
- Before running the analysis worker on Windows, set `STOCKFISH_PATH` in `.env` to the installed Stockfish executable. The default command name works only when Stockfish is on `PATH`.
- Add GitHub Actions secrets only when a feature needs them; I do not have access to change repository settings. (`main` is pushed and branch protection is already enabled.)
- Review the three updated Groq examples before the 30-position M5 review runs. Only 2 of the 50 usable tune positions currently have glossary notes backed by a comparative consequence, so a 30-position comparison of the effect of notes needs more eligible tune positions.
- Once the live M5 review is ready, compare both explanations with the supplied engine scores and lines. Fill `errors_a` and `errors_b` with the number of factual errors, including zero where appropriate. Use `preferred` and `notes` for ties or ambiguous cases. Keep the review and private key local, and report when the marks are ready to count.
- In M9, fill the `my_label` column in `eval/label_sheet.csv` after it is generated. Only you can provide ground-truth labels.
- Before any M4b rule rewrite, generate `eval/label_sheet.csv` with the command in `eval/README.md` and fill its `my_label` column. Keep both that file and its provenance companion private; held-out labels are required to decide whether a rewrite helps.
