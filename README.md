# Rollback

AI agents that handle bad deployments: spot the failure, roll back, find the cause, and
propose a fix for a human to approve.

**Status:** early. The demo shop works, and two versions can run side by side with a
command to switch between them. A version that starts failing after a deploy is rolled back
automatically, and the Investigator agent names the commit that caused it. The agent has only
been tested with fake LLM replies so far. The Fixer and Reviewer are not built yet.

See [docs/architecture.md](docs/architecture.md) for the design.

## Run it

You need [uv](https://docs.astral.sh/uv/). Start the shop:

```
cd shop
uv run uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000/docs

Or run everything with Docker, from the root folder:

```
docker compose up --build
```

This starts two copies of the shop behind a proxy. Visitors use http://localhost:8000 and
reach one of them. To see which one is live, then switch to the other:

```
docker compose exec rollback python -m rollback.proxy
docker compose exec rollback python -m rollback.proxy b
```

To run two different versions, build each one from its own code:

```
docker build -t rollback-shop:v1 ./shop
```

Change the code, build again as `rollback-shop:v2`, then set `SHOP_A_VERSION=v1` and
`SHOP_B_VERSION=v2` in `.env` and start with:

```
docker compose up -d --no-build
```

## See an automatic rollback

Put two long random values in `.env` as `DEPLOY_KEY` and `OWNER_KEY`, and start `v1` and `v2`
as above. For a quick demo, also set `WATCH_SECONDS=60`. Then, in PowerShell:

```powershell
$deploy = @{ Authorization = "Bearer <your DEPLOY_KEY>" }
$owner = @{ Authorization = "Bearer <your OWNER_KEY>" }
$api = "http://localhost:8001"
```

Tell Rollback about `v1`, which uses slot `a`:

```powershell
Invoke-RestMethod "$api/deployments" -Method Post -Headers $deploy -ContentType application/json -Body '{"version":"v1"}'
Invoke-RestMethod "$api/deployments/1/ready" -Method Post -Headers $deploy
```

Wait for the watch period to pass, then do the same for `v2` with the `id` you get back. Send
traffic with `python scripts/traffic.py 60`. If `v2` crashes, visitors go back to `v1`.

Read the incident, then close it to allow deploys again:

```powershell
Invoke-RestMethod "$api/incidents/1" -Headers $owner
Invoke-RestMethod "$api/incidents/1/close" -Method Post -Headers $owner
```

## Find the commit that caused it

The Investigator needs the `LLM_*` and `GITHUB_REPO` settings in `.env`. Each call to Claude on
Amazon Bedrock costs money. Both versions must be named after commits in that GitHub repo, not
`v1` and `v2`. The incident then shows `cause_commit`, and `steps` holds what the agent was sent
and what it answered. Without these settings the rollback still works, and the incident says
what is missing.

## Test it

```
cd shop
uv run pytest
```

Do the same in `rollback/`.
