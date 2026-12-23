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
| Agents are plain functions, not LangGraph | Each agent is one LLM call, and SQLite already saves the progress |
| Build and test locally first, AWS in step 4 | It costs nothing, and AWS free credits have an expiry date |

## The LLM: Claude Sonnet 5.5 on Amazon Bedrock

The owner chose this for the Investigator on 23 December 2026. The Fixer and Reviewer models
are not chosen yet. Nothing below has been tried with a real call.

- **Model ID:** `global.anthropic.claude-sonnet-5-5` on the `bedrock-runtime` endpoint. AWS
  recommends that endpoint for new apps. `global.` works from most regions, and regional IDs
  such as `us.` cost 10% more.
- **Price:** $2 per million input tokens and $10 per million output tokens. This is Anthropic's
  own list price. The Bedrock price could not be read from the AWS page, so check it there.
- **Credits:** plan as if new-account credits do not pay for it. Claude is billed through AWS
  Marketplace, and the general AWS credit terms exclude Marketplace.
- **Access:** needs a valid payment method on the AWS account. The first call subscribes the
  account to the model, and accepts its licence terms.
- **Request rules:** `temperature`, forced tool use and `thinking: disabled` are rejected.
  Thinking counts as output tokens. Use structured outputs for the fixed answer format, and
  check `stop_reason` before reading the answer, because the model can refuse.

Sources: [AWS model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5-5.html),
[AWS model access](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html),
[AWS credit terms](https://aws.amazon.com/awscredits/),
[Anthropic prices](https://platform.claude.com/docs/en/about-claude/pricing).

Keep the calls small, for cost:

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
- The Investigator, using fake replies from GitHub and Claude.

Works when run in Docker on the owner's PC (checked 23 December 2026):

- Two shop versions behind a Caddy proxy. Six switches under steady load lost none of 4,515
  requests.
- Memory after that test: about 45 MB for each shop, 45 MB for Rollback and 18 MB for the proxy.
  Rollback has used about 100 MB since step 3, because of the `anthropic` package.

- Automatic rollback. A version whose orders crash was rolled back in about 4 seconds, and a
  stopped shop in 27 seconds. These are single test runs, not project results.
- It still works when the Rollback container or the proxy is restarted.
- The Investigator, with fake GitHub and Claude replies: it named the right commit after a real
  rollback, even though Rollback was restarted during the call.

Docker's clock on this PC jumped about 7 seconds forward and back every few seconds during
these tests, so times saved in incidents can be wrong here. Fix this, or measure on the
server, before recording results in step 6.

The code is on GitHub at https://github.com/Rajageethan/rollback (public). GitHub Actions tests
every push to `main`; see the Actions page there for results.

Written but never run: a real call to Claude.

Does not exist yet: the Fixer and Reviewer, AWS deployment and the planted bugs.

## Start here

Finish step 3: the code is built, but the real check in `docs/specs/03-investigator.md` is not
done. It needs these from the owner:

1. A Bedrock API key in `.env`, on an AWS account with a payment method.
2. Approval for the real calls, because they cost money.

Keep "Current state" and "Start here" up to date when a build step is finished.
