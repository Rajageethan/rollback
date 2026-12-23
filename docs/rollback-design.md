# Rollback service: low-level design

**Status:** approved by the owner, 23 December 2026

How the code in `rollback/` is organised and how it behaves. `architecture.md` explains the
whole system.

## Shape

One Python process with three jobs running side by side:

```mermaid
flowchart LR
  subgraph P[rollback service: one process]
    API[API] --> DB[(SQLite)]
    W[Watcher thread] --> DB
    G[Agent thread] --> DB
  end
  Logs[Shop logs and health] --> W
  API --> Proxy
  W --> Proxy
  G --> LLM
  G --> GitHub
  API --> GitHub
```

The threads never call each other. They share state only through SQLite. A slow or broken LLM
can hold up the agent thread, but not the watcher.

## Files

| File | Job | Built in step |
|---|---|---|
| `proxy.py` | Ask which slot is live, and switch slots | 1 |
| `db.py` | Create the tables, read and write them. Plain `sqlite3` | 2 |
| `watcher.py` | Read new log lines, check health, count errors, run the loop | 2 |
| `rules.py` | Decide what to do. One function that only looks at the values it is given | 2 |
| `api.py` | The endpoints and key checks | 2, 5 |
| `llm.py` | Call the LLM, count calls, save each step | 3 |
| `agents.py` | Investigator, then Fixer and Reviewer, and the agent loop | 3, 5 |
| `github.py` | Read commits, open and merge pull requests, read test results | 3, 5 |
| `config.py`, `main.py` | Exist already. `main.py` will also start the two threads | |

## Database

**deployments**: one row each time a version is put in a slot.

| Column | Meaning |
|---|---|
| `id`, `version`, `slot` | `version` is the commit. `slot` is `a` or `b` |
| `status` | See below |
| `is_live` | At most one row is live. None is before the first deploy |
| `live_at` | When visitors were last switched to it |

```
starting --> watching --> good --> replaced
    |            |
    v            v
  failed     rolled_back
```

- `replaced`: a newer version now uses its slot, so we can't go back to it.
- **Last good version**: the row in the other slot with status `good`.

**incidents**: one row per incident, and only one can be open at a time.

| Column | Meaning |
|---|---|
| `id`, `deployment_id`, `status` | The failing deployment, and where the incident is now |
| `reason` | Why it opened, or why it needs the owner |
| `error` | The most common traceback, or "health check failed" |
| `first_error_at`, `opened_at`, `rolled_back_at`, `closed_at` | Used to measure recovery time |
| `cause_commit` | The Investigator's answer. Empty if it found none |
| `pr_number`, `pr_commit` | The pull request and the exact commit that was tested |
| `attempts`, `llm_calls` | Compared with the limits of 2 and 6 |

**steps**: one row per agent call: `incident_id`, `agent`, `started_at`, `input`, `output`,
`tokens_in`, `tokens_out`, `error`. This is what lets the owner see what the agents did.

## Watcher

Every 2 seconds:

1. Make sure the proxy points at the slot that SQLite says is live.
2. Read new lines from the live slot's log. Leave a half-written last line for the next pass,
   and skip lines that are not valid JSON.
3. Keep requests from the last 60 seconds that belong to the live version and came after
   `live_at`. Ignore `/health`, which would hide a high error rate.
4. Call the live shop's `/health`. A shop that has died writes no logs, so counting errors
   alone would miss it.
5. Ask the rules what to do, then do it.
6. If the watch period has passed with no incident, mark the version `good`.

If a pass crashes, the error is logged and the next pass still runs.

Each slot writes its own log file. `SHOP_LOG_FILE` becomes `SHOP_LOG_DIR`, holding `a.log`
and `b.log`. When the service restarts, it reads the files from the start and step 3 drops the
old lines.

## Rules

`decide()` takes plain values and returns one of three answers, so every case is easy to test.

A version is **failing** when either is true:

- at least 5 requests failed in the last 60 seconds, and they are at least 20% of requests
- 3 health checks in a row failed

| Failing? | Incident open? | In watch period? | Last good version? | Answer |
|---|---|---|---|---|
| No | any | any | any | Do nothing |
| Yes | No | Yes | Yes | **Roll back** |
| Yes | No | Yes | No | Call the owner |
| Yes | No | No | any | Call the owner |
| Yes | Yes | any | any | Call the owner. Never switch again |

The watch period ends 10 minutes after 20 visits have worked (status below 400, not counting
`/health`). Until then a version is unproven, however long it has been live. The count comes from
the log, so it survives a restart. For failed health checks, what counts is when they started
failing, because three slow checks can outlast the watch period.

"Call the owner" sets the incident to `needs_owner`.

## Switching safely

One lock covers every deploy and rollback, so they can't happen at the same moment.

If something breaks halfway, visitors should end up on the **old** version:

- **Deploy:** switch the proxy first, then save. If we crash between, SQLite still says the old
  version is live, and the watcher switches back to it.
- **Rollback:** save first, then switch the proxy. If the switch fails, the watcher tries again
  on every pass.

## API

| Endpoint | Key | What it does |
|---|---|---|
| `GET /health` | none | Exists already |
| `POST /deployments` | deploy | Takes `version`. Returns the deployment `id` and the idle `slot` |
| `POST /deployments/{id}/ready` | deploy | Checks the shop's health and version, then switches visitors |
| `GET /incidents` | owner | List incidents |
| `GET /incidents/{id}` | owner | One incident with every agent step |
| `POST /incidents/{id}/approve` | owner | Merges the pull request and closes the incident |
| `POST /incidents/{id}/reject` | owner | Sets it to `needs_owner` |
| `POST /incidents/{id}/close` | owner | Closes it after a manual fix |

- **Two keys:** the deploy script uses only the deploy key, so a deploy can never approve a fix.
  If a key is not set, its endpoints refuse every request.
- **409** means not allowed right now: an incident is open, the live version is still being
  watched, that version is already live, or the incident is in the wrong status.
- **502** means the proxy, shop or GitHub did not answer. Nothing was saved, so try again. If a
  slow proxy switches late, the watcher puts it back to what SQLite says.
- If a deploy stops halfway, the next `POST /deployments` marks it `failed` and reuses the slot.
- **Approve** merges only the exact commit that was tested. If the pull request has changed
  since, it is refused.

## Agents

The agent thread looks for an open incident and does the one job its status asks for. Because
the status is saved, a restart carries on from the same place.

```
investigating --> fixing --> testing --> reviewing --> awaiting_approval --> closed
                    ^           |            |
                    +-----------+------------+   test failed or fix rejected, once

any of these --> needs_owner --> closed
```

| Agent | Gets | Must return | Plain code checks |
|---|---|---|---|
| Investigator | The error, and the commits between the two versions that changed `shop/` | `commit` or `none`, and `reason` | The commit is on the list |
| Fixer | The error, the cause's diff, the files it changed, and any earlier feedback | New contents for files, one test, `explanation` | Only existing files in `shop/app/` are changed |
| Reviewer | The error, the fix, the test and the test results | `accept`, `feedback` | Correct format |

- Plain code names the test file `shop/tests/test_incident_<id>.py`. The Fixer can add this one
  test, but can't edit or delete the existing ones.
- The agent thread saves a new status only if the status is still the one it started from. An
  LLM call is slow, and the owner or watcher may have changed the incident meanwhile.
- `llm.py` adds 1 to `llm_calls` **before** each call, so a crash can't get around the limit.
- Any error from the LLM or GitHub, after one retry for GitHub, moves the incident to
  `needs_owner`.

## Tests

- **Rules:** one test per row of the table above.
- **Watcher:** real temporary log files, including half lines, bad JSON and old versions.
- **Database and API:** a temporary SQLite file and a fake proxy.
- **Switching:** make the proxy fail at each point, and check visitors end on the old version.
- **Agents:** saved LLM replies and a fake GitHub, including bad formats and the call limit.

## What we chose, and why

| Choice | Picked | Not picked |
|---|---|---|
| Background work | Two threads in one process | A job queue such as Celery: more containers for one incident at a time. One shared async loop: a blocking call could stall the watcher |
| Database access | Python's own `sqlite3` | SQLAlchemy: a large package for three small tables |
| Tracking agent progress | A status column in SQLite | Memory only: a restart would lose the incident |
| Agent code | Plain functions | LangGraph: it would keep a second record of progress beside SQLite |
| Bedrock sign-in | An API key in `.env` | An AWS role: no key to leak, but it needs AWS's own package. Decide again in step 4 |

New packages: none, except moving `httpx2` from a test package
to a normal one in step 2.

## Known limits

- It must run as a single process, because the lock and the threads live inside it.
- Log files grow forever, and a restart reads them in full. Fine for a demo.
- On a quiet shop, someone must send 20 visits before the next deploy is allowed.
- A bug that shows up only after the watch period calls the owner, with no rollback.
