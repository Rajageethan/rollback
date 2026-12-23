# 2: Watcher and automatic rollback

**Status:** approved by the owner and built, 23 December 2026

## Goal

When a newly deployed shop version starts failing, visitors are moved back to the last good
version with no human and no LLM. The failure is saved as an incident the owner can read.

`docs/rollback-design.md` has the full design. This spec covers the part built now and settles
the numbers.

## Behaviour

**Deploying, by hand until step 4**

1. `POST /deployments` with a version. The reply says which slot to use, for example `b`.
2. Start that version in that slot with Docker Compose.
3. `POST /deployments/{id}/ready`. Rollback checks that the shop is healthy and is running the
   version we named, then switches visitors to it and starts watching.

The very first deployment uses slot `a`. Until then the watcher does nothing, because it has no
version to watch.

**Watching, every 2 seconds**

- Point the proxy at the slot SQLite says is live. This also fixes a restarted proxy, or one
  that switched late.
- Count the live version's requests and errors, and check its health.
- Ask `decide()` what to do, using the table in the design.

**Numbers**, each one a setting so a demo can use shorter times:

| Setting | Value | Why |
|---|---|---|
| `WATCH_SECONDS` | 600 | Most bad deploys show up quickly. Deploys are blocked meanwhile, so not longer |
| `MIN_VISITS` | 20 | Added in step 4. The watch time starts after this many visits have worked, so an unused version is never called good |
| `WINDOW_SECONDS` | 60 | Old errors stop counting after a minute |
| `MIN_ERRORS` | 5 | One or two odd errors should not cause a rollback |
| `MIN_ERROR_RATE` | 0.2 | A busy shop can have 5 errors and still be mostly fine |
| `MAX_HEALTH_FAILURES` | 3 | One missed check can be a hiccup |

An error is a reply with status 500 or above. A 404 or 422 is the visitor's mistake.

**After a rollback**

- The incident stores the most common traceback, the reason, and the times of the first error
  and of the rollback.
- Its status is `needs_owner`, because there are no agents yet. Step 3 changes this to
  `investigating`.
- New deploys are refused until the owner closes the incident.
- If the old version fails too, Rollback records that and does not switch again.

**Endpoints built now**

| Endpoint | Key |
|---|---|
| `POST /deployments` | deploy |
| `POST /deployments/{id}/ready` | deploy |
| `GET /incidents` and `GET /incidents/{id}` | owner |
| `POST /incidents/{id}/close` | owner |

The keys are the `DEPLOY_KEY` and `OWNER_KEY` settings, sent as `Authorization: Bearer <key>`.
A missing or wrong key gets 401. If a key is not set, its endpoints refuse everyone.

**When something fails**

| Problem | Result |
|---|---|
| Proxy doesn't answer during a deploy | 502, nothing saved |
| Proxy doesn't answer during a rollback | Rollback is saved, and the switch is retried every pass |
| Rollback service restarts | Carries on from SQLite and the log files |
| New shop is unhealthy or is the wrong version | 502, visitors stay where they are |
| Incident open, or live version still being watched | 409 with the reason |
| Bad line in a log | Skipped |
| One watcher pass crashes | Logged, and the next pass still runs |

## Files that change

- **New in `rollback/rollback/`:** `db.py`, `rules.py`, `watcher.py`, `api.py`, with tests
- **New:** `scripts/traffic.py`, which sends the shop a mix of product and order requests. It
  uses only Python's standard library
- **Changed:** `main.py` starts the watcher thread, `config.py` gets the settings above, and
  `.env.example` gets the two keys, left empty
- **Docker:** a new volume keeps the SQLite file when the container is replaced
- **Docs:** `README.md`, `CLAUDE.md` and `context.md`

No new packages. The shop's code does not change.

## Not included

- Agents, LLM calls, and the `steps` table (step 3)
- Approve and reject (step 5)
- Deploys from GitHub Actions (step 4)
- Alerts. The owner sees incidents by asking the API
- Planted bugs (step 6). Testing uses a throwaway broken version, never saved in the project

## How we know it works

**Automatic tests**

- `decide()`: every row of the design's table, and both sides of every number above
- Log reading: half-written lines, bad JSON, other versions, `/health` lines, and lines from
  before the version went live
- Deploys: the first one, a normal one, each 409 case, and one that was abandoned halfway
- Switching: the proxy fails at each point, and visitors end up on the old version
- Keys: missing, wrong, not set, and the deploy key used on an owner endpoint
- Restart: a new watcher on the same SQLite file and logs reaches the same decision

**In Docker, with steady traffic**

1. Deploy a good `v1`, let its watch period pass, then deploy a `v2` whose orders crash.
   Visitors return to `v1` with no human action, and the incident has the right traceback.
2. Write down the time from first error to rollback. This is one test run, not a project result.
3. Repeat with a `v2` that stops completely. Health checks catch it, though its log is silent.
4. A deploy during the incident is refused. After the owner closes it, a deploy works.
5. Restart the Rollback container during a watch period. It still rolls back.
6. Restart the proxy while `shop-b` is live. Visitors return to `shop-b` within a few seconds.

## Known limits

- With little traffic, 5 errors take longer to appear, so rollback is slower.
- A stopped shop takes longer to notice than a crashing one: 27 seconds in our test. Docker
  takes 8 seconds to say a stopped container can't be found, and we wait for 3 failures.
- Visitors do see errors before the rollback. The aim is to keep that time short.
