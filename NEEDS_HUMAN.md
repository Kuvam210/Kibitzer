# Things I need from the project owner

- Before the real Chess.com live smoke test, replace the `IMPORT_USER_AGENT` placeholder in your local `.env` with a contact email. Chess.com requests contact information in the User-Agent; the importer reads the header from `.env` and will not invent a real email.
- Before running the analysis worker on Windows, set `STOCKFISH_PATH` in `.env` to the installed Stockfish executable. The default command name works only when Stockfish is on `PATH`.
- Add GitHub Actions secrets only when a feature needs them; I do not have access to change repository settings. (`main` is pushed and branch protection is already enabled.)
- For the optional paid M5 coach check, put an OpenAI project API key in the local `.env` as `LLM_API_KEY`. Choose a positive daily cap in USD and set `LLM_DAILY_BUDGET_USD` to that amount. Then set `LLM_PROVIDER=openai`. Keep the key in `.env`. The offline mock works without a key or budget.
- For the M5 human review, open `data/raw/coach_review.m5.csv`. Compare the two explanations to the supplied engine scores and lines. Fill `errors_a` and `errors_b` with the number of factual errors in each answer, including zero when appropriate. Use `preferred` and `notes` for help with ties or ambiguous cases. Keep the review CSV and its private key local, and tell me when the marks are ready to count.
- In M9, fill the `my_label` column in `eval/label_sheet.csv` after it is generated. Only you can provide ground-truth labels.
- Before any M4b rule rewrite, generate `eval/label_sheet.csv` with the command in `eval/README.md` and fill its `my_label` column. Keep both that file and its provenance companion private; held-out labels are required to decide whether a rewrite helps.
