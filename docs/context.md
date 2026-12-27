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
| Caddy as the proxy, reading a small file that says which shop is live | Switching needs no Docker access and no reload. Until 27 December we changed Caddy's settings instead, which dropped a visitor now and then |
| Test AI-written fixes in GitHub Actions | That code stays away from the server and its secrets |
| SQLite, not Postgres | One service writes to it, so one file is enough |
| Agents are plain functions, not LangGraph | Each agent is one LLM call, and SQLite already saves the progress |
| Build and test locally first, AWS in step 4 | It costs nothing, and AWS free credits have an expiry date |

## The LLM: Grok 4.3 on Amazon Bedrock

The owner first chose Claude Sonnet 5.5, but AWS does not let this account use Claude yet. On
23 December 2026 we moved to Grok 4.3, after a small test: Grok kept to the fixed answer format,
and MiniMax M2.5 did not. The Fixer and Reviewer models are not chosen yet.

- **Settings:** model `xai.grok-4.3` at `https://bedrock-mantle.us-east-1.api.aws/openai/v1`.
- **Request format:** Chat Completions. Many models accept it, so most can be tried by changing
  only the `LLM_*` settings. Claude on Bedrock does not, so moving to it needs a change in
  `llm.py`. Commit `9ce08a0` has a version for Claude.
- **Price:** $1.25 per million input tokens and $2.50 per million output tokens. Thinking counts
  as output.
- **Credits:** not confirmed that the $100 sign-up credit pays for it. Check the AWS bill.

What we learned about the owner's AWS account, which is the new type, on the Free plan:

- [AWS sets its rules](https://docs.aws.amazon.com/accounts/latest/reference/scps-and-rcps-for-projects.md),
  and its home region is Mumbai (`ap-south-1`).
- `bedrock-runtime` accepts a Bedrock API key only in the home region, and `bedrock-mantle` in
  other regions too.
- Claude is refused everywhere we tried: "Operation not allowed" in Mumbai, and "not available
  for this account" in `us-east-1`. Only AWS can change that, through a support case.

Sources: [AWS page for Grok 4.3](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-xai-grok-4-3.html),
[AWS model access](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html),
[AWS credit terms](https://aws.amazon.com/awscredits/).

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
- The Investigator, using fake replies from GitHub and the LLM.

Works when run in Docker on the owner's PC (checked 23 December 2026):

- Two shop versions behind a Caddy proxy. 120 quick switches under heavy load lost none of 13,004
  visits, and an automatic rollback lost none of 13,804 (checked 27 December 2026).
- Memory after that test: about 45 MB for each shop, 45 MB for Rollback and 18 MB for the proxy.
  Rollback still uses about 48 MB with the Investigator.
- Automatic rollback. A version whose orders crash was rolled back in about 4 seconds, and a
  stopped shop in 27 seconds. These are single test runs, not project results.
- It still works when the Rollback container or the proxy is restarted.
- The Investigator, with the real GitHub and Grok 4.3. From the three commits on the branch
  `test/step-3-check`, it named the one that broke orders and explained why, for about $0.004.
  This is one run, not a measured success rate.
- A wrong Bedrock key: the shop still rolls back, and the incident goes to the owner.
- With fake replies: the Investigator finishes even when Rollback is restarted during the call.

Works on a pretend server, an Ubuntu container with 1 GB of memory (checked 23 December 2026):

- The start-up commands from `infra/server.yml`, and `scripts/deploy.py` with real containers: a
  deploy during traffic lost none of 94 requests, and refused, missing and unhealthy versions never
  reached visitors.
- A version that crashed under traffic was rolled back about 1 second after its first error.
- After a full restart, the right version was live again within 3 seconds of the containers starting.
- Everything together, with Docker itself, used about 260 MB.

Docker's clock on this PC jumped about 7 seconds forward and back every few seconds during
these tests, so times saved in incidents can be wrong here. Fix this, or measure on the
server, before recording results in step 6.

The code is on GitHub at https://github.com/Rajageethan/rollback (public). GitHub Actions tests
every push to `main`; see the Actions page there for results.

Written but never run for real: creating the server on AWS, GitHub's sign-in to AWS, and
`.github/workflows/deploy.yml`.

Does not exist yet: the Fixer and Reviewer, and the planted bugs.

## Start here

Step 4 is built but not finished. Next: the owner creates the server with the steps in
`README.md`. After that, run the checks under "On the real
server" in `docs/specs/04-deploy-to-aws.md`, and only then tick step 4 in `CLAUDE.md`.

Keep "Current state" and "Start here" up to date when a build step is finished.
