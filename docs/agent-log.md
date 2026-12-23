# Coding agent log

Where the coding agent was wrong, how it was caught, and what changed.
Only real entries.

| Date | What it got wrong | How it was caught | What changed |
|---|---|---|---|
| 23 Dec 2026 | Set both shops to build the same image, so `docker compose up --build` failed | Running it for real in Docker | Only `shop-a` builds the image, and `shop-b` reuses it |
| 23 Dec 2026 | A shop that stopped near the end of its watch period was not rolled back, because the third failed check came too late | Stopping the shop for real in Docker | Rollback now goes by when the checks started failing, with a test |
| 23 Dec 2026 | Wrote a test for "no rollback, so no investigation" that passed even with that rule removed | Breaking the rule on purpose to see if the test failed | The test also checks that GitHub is never asked |
