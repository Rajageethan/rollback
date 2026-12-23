# Project context

Background for a coding agent joining the project. `CLAUDE.md` has the rules and build
steps, and `architecture.md` has the design. This file explains why they are that way.

Last updated: 23 December 2026

## Why this project exists

It is a resume project for AI and backend engineering roles. It has to show five skills
through real use, not just by name:

| Skill | Where it must be visible |
|---|---|
| Multi-agent system | Investigator, Fixer and Reviewer, each with its own job, inputs and limits |
| REST API | List incidents, view what the agents did, approve or reject a fix |
| CI/CD | GitHub Actions tests every push, deploys to AWS, and tests the Fixer's pull requests |
| AWS | The whole system runs on one EC2 server |
| Working with AI coding agents | Specs before code, project rules, automatic checks, an honest mistake log |

What should set it apart is measured results on 20 planted bugs:

- How often the Investigator names the true cause
- How often the fix passes its test
- How long recovery takes

Never invent or estimate these numbers. They come only from real runs.

## The owner

- Comfortable with Python, FastAPI, LangChain and LangGraph.
- Works on Windows. The project is in `H:\Rollback`. Give PowerShell commands.
- Has no GPU, so LLMs must be hosted, not run locally.
- Wants to keep costs at or near zero. Ask before using anything that costs money.
- Wants plain English, short replies and one next step at a time.

## Decisions already made

| Decision | Reason |
|---|---|
| Build our own small demo shop | There is no existing live app, and planted bugs give us known right answers |
| Roll back using plain rules, not an agent | Recovery must work when the LLM is wrong or offline |
| Three agents, not four | An earlier design had an AI "Decider". The rules replaced it |
| Tests judge the fix; the Reviewer is a second opinion | A test result is stronger evidence than an LLM's view |
| One EC2 server with Docker | AWS is only for hosting. Lambda, SQS and DynamoDB were considered and dropped as unneeded |
| Shop and Rollback in separate containers | Rollback must keep working when the shop crashes |
| Roll back by switching traffic between two running shops | Nearly instant, and Rollback needs no access to Docker |
| Caddy as the proxy | It switches with one web request, so no Docker access or shared files are needed |
| Test AI-written fixes in GitHub Actions | That code stays away from the server and its secrets |
| SQLite, not Postgres | One service writes to it, so one file is enough |
| Build and test locally first, AWS in step 4 | It costs nothing, and AWS free credits have an expiry date |

## The LLM: undecided on purpose

The owner will choose later. Steps 1 and 2 need no LLM, so this blocks nothing yet.

Options looked at in December 2026. Check limits and prices again before relying on them:

- **Groq free plan**, `gpt-oss-120b`: about 100 calls and 200,000 tokens a day, and 8,000
  tokens a minute.
- **Amazon Bedrock**, paid for by new-account AWS credits: also offers `gpt-oss-120b`. Which
  models the credits cover is not confirmed.
- **OpenAI API**: cheap small models, but needs paid credit.

Design for a small, limited model:

- Send the main error and the last few code changes, never the whole log.
- Ask the Investigator to choose between listed changes, in a fixed answer format.
- Allow two fix attempts, then hand over to a human.
- Limit answer length, and the number of calls per incident.
- Save replies so tests and repeat runs do not call the LLM again.

## Current state

Works, with passing tests:

- Shop: `/health`, `/products`, `/orders`, and JSON logs that include the version and the
  traceback of any crash.
- Rollback service: the switch command, the watcher, automatic rollback, and the API for
  deploys and incidents, all saved in SQLite.

Works when run in Docker on the owner's PC (checked 23 December 2026):

- Two shop versions behind a Caddy proxy. Six switches under steady load lost none of 4,515
  requests.
- Memory after that test: about 45 MB for each shop, 45 MB for Rollback and 18 MB for the proxy.

- Automatic rollback. A version whose orders crash was rolled back in about 4 seconds, and a
  stopped shop in 27 seconds. These are single test runs, not project results.
- It still works when the Rollback container or the proxy is restarted.

Docker's clock on this PC jumped about 7 seconds forward and back every few seconds during
these tests, so times saved in incidents can be wrong here. Fix this, or measure on the
server, before recording results in step 6.

Written but never run: the GitHub Actions workflow. The git repo is only
local, and is not on GitHub yet.

Does not exist yet: all agents, AWS deployment and the planted bugs.

## Start here

Build step 3: the Investigator agent.

1. Ask the owner to choose the LLM provider and model.
2. Write the step 3 spec from `docs/specs/_template.md`, and wait for approval before coding.

Keep "Current state" and "Start here" up to date when a build step is finished.
