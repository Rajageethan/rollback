# Coding agent log

Where the coding agent was wrong, how it was caught, and what changed.
Only real entries.

| Date | What it got wrong | How it was caught | What changed |
|---|---|---|---|
| 23 Dec 2026 | Set both shops to build the same image, so `docker compose up --build` failed | Running it for real in Docker | Only `shop-a` builds the image, and `shop-b` reuses it |
| 23 Dec 2026 | A shop that stopped near the end of its watch period was not rolled back, because the third failed check came too late | Stopping the shop for real in Docker | Rollback now goes by when the checks started failing, with a test |
| 23 Dec 2026 | Wrote a test for "no rollback, so no investigation" that passed even with that rule removed | Breaking the rule on purpose to see if the test failed | The test also checks that GitHub is never asked |
| 23 Dec 2026 | Blamed a spend limit for the refused Bedrock key, and tested only US regions | The owner said the account is in Asia | Checked the Asian regions: the key works in Mumbai, and Claude is blocked for the whole account |
| 23 Dec 2026 | Called a version good after 10 minutes even if nobody had used it, and allowed deploying the same version twice. Rollback then went back to a broken copy | The owner tested deploys by hand on the pretend server | The watch time starts after 20 visits have worked, and a version that is already live is refused |
| 23 Dec 2026 | Proposed "10 minutes and 20 visits", which would still have failed the owner's test | Going through the owner's steps again before writing the code | The 10 minutes start at the 20th visit |
| 27 Dec 2026 | Switched shops by changing the proxy's settings, which can drop a visitor at that moment. Called it safe after only six switches | One visit got no answer during a rollback on the real server | The proxy reads a small file instead. Tested with 120 switches under heavy load |
