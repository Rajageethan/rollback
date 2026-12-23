# Rollback

AI agents that handle bad deployments. When a new version of the demo shop starts
failing, the system finds the change that caused it, rolls back to the last good
version, and opens a pull request with a fix. A human approves the fix.

This is a portfolio project. The owner must be able to explain every part of it in an
interview, so prefer simple code over clever code.

At the start of a session, read `docs/context.md` for the background, past decisions and
current state. Read `docs/architecture.md` before making design changes.

## Layout

- `shop/`: the demo shop we break on purpose. Docker runs two copies, `shop-a` and `shop-b`.
- `proxy/`: settings for the proxy that sends visitors to the live shop. Port 8000.
- `rollback/`: the service that watches, rolls back and runs the agents. Port 8001.
- `scripts/`: small helper scripts: sending traffic to the shop, and the deploy script the server runs.
- `infra/`: the AWS server, as one CloudFormation file, and the script that sets it up.
- `bugs/`: the planted bugs used to measure the agents.
- `docs/specs/`: one short spec per feature, written before the code.
- `docs/agent-log.md`: where the coding agent was wrong and how it was caught.

`shop/` and `rollback/` are separate uv projects. Never import one from the other.

## Commands

Run these inside `shop/` or `rollback/`:

- Install: `uv sync`
- Test: `uv run pytest`
- Check: `uv run ruff check .` and `uv run ruff format .`
- Add a package: `uv add <name>`. Do not edit dependencies by hand.

Run everything from the root: `docker compose up --build`

Switch visitors to the other shop: `docker compose exec rollback python -m rollback.proxy b`
(once a version is deployed through the API, the watcher undoes switches made this way)

Send the shop traffic: `python scripts/traffic.py 60`

Test the deploy script: `uvx pytest scripts`

## How to work

1. Work on one build step at a time. Do not start the next one unasked.
2. For a new feature, copy `docs/specs/_template.md`, fill it in, and get the owner's
   approval before writing code.
3. Write or update tests with the code. Tests and ruff must pass before you say it is done.
4. Never weaken or delete a test to make it pass. Say what is wrong instead.
5. When the owner rejects or corrects your work, add a line to `docs/agent-log.md`.
6. Explain things in plain English and give one next step at a time.

## Rules that must hold

- Rollback is decided by plain code, not an LLM. It must work when the LLM is down.
- An AI-written fix is never merged or released without human approval.
- Detecting errors and collecting logs is plain code.
- Tests must not call a real LLM. Use saved or fake replies.
- Every incident has a hard limit on LLM calls.
- Secrets live only in `.env`. Never print or commit them.
- `bugs/` holds the answers. The agents must never be able to read it.

## Build steps

- [x] 0. Scaffolding
- [x] 1. Docker: run two shop versions and switch between them by hand
- [x] 2. Watcher and automatic rollback, no LLM
- [x] 3. Investigator agent
- [ ] 4. GitHub Actions deploys to one AWS EC2 server
- [ ] 5. Fixer and Reviewer agents, with approval through the REST API
- [ ] 6. 20 planted bugs and measured results

## Not decided yet

Ask the owner. Do not pick one silently.

- The model for the Fixer and Reviewer. The Investigator uses Grok 4.3 on Amazon
  Bedrock (see `docs/context.md`). Keep it swappable through `LLM_*` settings.
