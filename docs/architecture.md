# Architecture

**Status:** approved by the owner, 23 December 2026

When a new shop version starts failing, plain code switches visitors back to the last good
version. Three agents then find the cause and propose a fix, and a human approves it.
Everything runs on one AWS EC2 server, in separate containers.

```mermaid
flowchart LR
  Visitors --> Proxy
  subgraph EC2[AWS EC2 server]
    Proxy -->|live| A[Shop A: last good]
    Proxy -.->|after a switch| B[Shop B: new version]
    A -->|logs| R[Rollback service]
    B -->|logs| R
    R -->|switch traffic| Proxy
    R --- DB[(SQLite)]
  end
  R -->|draft pull request| GH[GitHub and Actions]
  GH -->|test results| R
  GH -->|deploy to the idle shop| EC2
  Owner -->|approve or reject| R
```

## The parts

| Part | Job | Uses an LLM? |
|---|---|---|
| Proxy | Sends all visitors to one of the two shops | No |
| Shop A and Shop B | Two slots for the demo shop. One is live, the other is idle | No |
| Watcher | Counts server errors in the live version's log, and checks its health | No |
| Rollback rules | Decide when to switch back | No |
| Investigator | Picks the commit that caused the errors from a list | Yes |
| Fixer | Writes a fix and a test | Yes |
| Reviewer | Second opinion. The tests are the real judge | Yes |
| REST API | Lists incidents and agent steps, takes approvals, controls deploys | No |
| SQLite | Stores deployments, incidents and every agent step | No |
| GitHub Actions | Tests every change, tests the fixes, deploys | No |

The watcher, rules, agents and API are all inside the one `rollback` service.

## Deploying a version

1. A merge to `main` that changes `shop/` makes Actions test it, build a shop image named after
   its commit, and start the deploy script on the server.
2. The script asks Rollback for permission and is told which slot is idle.
3. The new version starts in the idle slot. If its health check fails, the deploy stops and
   visitors never see it.
4. The script tells Rollback it is ready. Rollback switches the proxy and records the time.
5. The version becomes "last good" if it gets through its watch period without a rollback. That
   period ends 10 minutes after 20 visits have worked, so a version nobody has used is never
   called good.

Rollback refuses a deploy in three cases:

- **An incident is open.** The bad code is still on `main`, so a deploy would bring it back.
- **That version is already live.** A second copy would overwrite the version we would roll
  back to.
- **The live version is still in its watch period.** The idle slot holds the version we
  would roll back to, so it must not be overwritten yet.

## What happens in an incident

1. The watcher sees many server errors from the live version, or its health check keeps
   failing. A shop that has died writes no logs, so both are needed.
2. If that version is in its watch period, Rollback switches the proxy to the last good
   version. Otherwise it does not switch, because a deploy is not the likely cause.
   Either way it opens an incident.
3. The Investigator gets the main error and the commits between the two versions, and picks
   one in a fixed answer format.
4. The Fixer writes a fix and a test. Rollback puts them in a draft pull request.
5. Actions runs the new test on the old code, where it must fail, and all tests on the fixed
   code, where they must pass.
6. The Reviewer accepts the fix or sends it back. A failed test or a rejection uses up one of
   the two attempts.
7. The owner approves through the API. Rollback merges the pull request and closes the
   incident, and the normal deploy releases the fix.

An incident goes to the owner, with no more agent work, when:

- there was no rollback, or no last good version to return to
- the last good version fails too. Rollback never switches back and forth
- both fix attempts failed, or the LLM call limit was reached
- the LLM or GitHub is not available
- the owner rejected the fix

The owner then fixes it by hand and closes the incident through the API, which allows deploys
again.

## Safety limits

- **LLM calls:** at most 6 per incident: 1 Investigator, 2 Fixer, 2 Reviewer, and 1 spare for
  a badly formatted reply. Plain code counts them.
- **What agents see:** agents have no tools. Plain code gives them text, only from `shop/`.
  They never see `bugs/`. Commit messages must not give away a planted bug either.
- **What agents change:** plain code refuses a fix that touches anything outside `shop/app/`,
  apart from one new test file. The Fixer can't change existing tests.
- **AI-written code:** before approval it runs only in GitHub Actions, in a job with no
  secrets. It never runs on the server.
- **Access:** there are two secret keys, both kept on the server. The deploy script uses one that
  can only deploy. The owner uses the other for approving, rejecting and closing. GitHub Actions
  has neither: AWS lets it run one command, "deploy this commit". Only the shop is public.
- **Docker:** Rollback has no access to it. It can only change where the proxy sends visitors.

## What we chose, and why

| Choice | Picked | Not picked |
|---|---|---|
| Going back to the old version | Switch traffic between two running shops (blue-green). Nearly instant, no Docker access | A helper service that restarts containers: one more service, and downtime. The Docker socket: gives Rollback control of the whole server |
| Telling the proxy which shop is live | A small file that the proxy reads on every visit, so nothing restarts | Changing the proxy's settings while it runs: it reloads, and drops visitors who arrive at that moment |
| Testing AI-written fixes | GitHub Actions. Separate from the server and its secrets | A temporary container on the server: faster, but needs Docker access and runs AI code beside the live shop |
| Database | SQLite. One service writes to it, so one file is enough | Postgres: one more container, and nothing this app needs |

## Shop log format

One JSON object per line: `time`, `level`, `version`, `message`, `method`, `path`,
`status`, `ms`, and `error` (the traceback) when a request crashed.

## Known limits

- If the whole server goes down, Rollback goes down with it. A real company would run it on
  a separate server.
- If only Rollback goes down, the shop keeps running, but there are no deploys or automatic
  rollbacks. When it restarts, it reads its state from SQLite.
- Only server errors and failed health checks are seen. A wrong price in a normal reply is
  missed, so every planted bug must cause errors.
- Errors only appear when the shop has visitors, so demos and measurements need a small
  script that sends requests.
- It can only go back one version.
- If the file that says which shop is live is lost, visitors get an error until Rollback writes it
  again, within a few seconds.

## Decided later, in each step's spec

- Step 5: the model for the Fixer and Reviewer (the owner chooses). The Investigator uses Grok 4.3
  on Amazon Bedrock
- Step 5: how the agents share work inside the service

Not planned: a dashboard, alert messages, or support for other apps.
