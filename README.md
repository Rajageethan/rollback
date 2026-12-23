# Rollback

AI agents that handle bad deployments: spot the failure, roll back, find the cause, and
propose a fix for a human to approve.

**Status:** early. The demo shop works, and two versions can run side by side with a
command to switch between them. A version that starts failing after a deploy is rolled back
automatically, and the Investigator agent names the commit that caused it. The Fixer and
Reviewer are not built yet. The files to run it on AWS are ready, but not yet used on a real server.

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

The watch period starts once 20 visits have worked, so send some with `python scripts/traffic.py 5`.
Wait for it to pass, then do the same for `v2` with the `id` you get back. Send traffic with
`python scripts/traffic.py 60`. If `v2` crashes, visitors go back to `v1`.

Read the incident, then close it to allow deploys again:

```powershell
Invoke-RestMethod "$api/incidents/1" -Headers $owner
Invoke-RestMethod "$api/incidents/1/close" -Method Post -Headers $owner
```

## Find the commit that caused it

The Investigator needs the `LLM_*` and `GITHUB_REPO` settings in `.env`. Each call to
Grok 4.3 on Amazon Bedrock costs money. Both versions must be named after commits in that GitHub repo, not
`v1` and `v2`. The incident then shows `cause_commit`, and `steps` holds what the agent was sent
and what it answered. Without these settings the rollback still works, and the incident says
what is missing.

## Run it on AWS

GitHub Actions puts every shop change that is merged to `main` on one small server in Mumbai. It
costs about $13 a month while it is on. [The spec](docs/specs/04-deploy-to-aws.md) explains why it
works this way.

Set it up once:

1. In the AWS console, switch to the Mumbai region and open **CloudFormation > Create stack**.
   Upload `infra/server.yml`, name the stack `rollback`, change nothing else, and tick the box that
   lets it create IAM resources.
2. When it says `CREATE_COMPLETE`, open its **Outputs** tab. In the GitHub repo, open **Settings >
   Secrets and variables > Actions** and save the two values as the secrets `AWS_ROLE` and
   `SERVER_ID`.
3. In GitHub, open **Actions > Deploy shop > Run workflow**. This first run fails at the last step,
   because the image it stores is private. On your GitHub profile, open **Packages >
   rollback-shop > Package settings** and make it public. Then run the workflow again.
4. For the Investigator, create a 90-day Bedrock API key. On the server, put it in
   `/opt/rollback/.env` as `LLM_API_KEY`, then load it:

   ```
   sudo nano /opt/rollback/.env
   cd /opt/rollback && sudo docker compose up -d --no-build --no-deps rollback
   ```

The next deploy is allowed 10 minutes after the live version has had 20 visits that worked. If the
shop is quiet, send some: `python scripts/traffic.py 5 http://<server address>`.

To get a terminal on the server, open **EC2 > Instances** in the AWS console, select `rollback`,
then **Connect > Session Manager**. The shop's address is there too, as "Public IPv4 address". Use
`http://`, not `https://`.

Read the incidents on the server, and close one:

```
key=$(sudo grep ^OWNER_KEY= /opt/rollback/.env | cut -d= -f2)
curl -s -H "Authorization: Bearer $key" localhost:8001/incidents
curl -s -X POST -H "Authorization: Bearer $key" localhost:8001/incidents/1/close
```

Update Rollback, the proxy or the deploy script:

```
cd /opt/rollback && sudo git pull
sudo docker compose up -d --build --no-deps proxy rollback
```

To pause the costs, stop the server in the EC2 console; its address changes when you start it
again. To remove everything, delete the `rollback` stack in CloudFormation. That deletes the
incidents too.

## Test it

```
cd shop
uv run pytest
```

Do the same in `rollback/`. For the deploy script, run `uvx pytest scripts` from the root.
