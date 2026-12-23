# 4: GitHub Actions deploys to one AWS server

**Status:** approved on 23 December 2026. Built and tested on the PC, not yet on AWS

## Goal

Merging a shop change to `main` puts it live on a public AWS server, with no manual steps. If it
fails there, Rollback moves visitors back and names the commit, as it already does on the PC.

`docs/architecture.md` has the full design. This spec covers how the code gets to the server.

## Decisions for the owner

Approving this spec accepts the recommended answers.

| Question | Recommended | Other option |
|---|---|---|
| Which server? | **`t3.micro` in Mumbai**: 1 GB of memory, allowed on the Free plan. The containers use about 160 MB | `t3.small`: 2 GB, for about $8 more a month |
| How is it created? | **One CloudFormation file**, uploaded in the AWS console. AWS builds everything in it, and deleting it removes everything | Clicking through the console: nothing to read or repeat later. Terraform: one more tool to install and learn |
| How does GitHub reach the server? | **A temporary AWS sign-in that can run one command: deploy this commit.** No password is stored, and no admin port is open | SSH: a permanent key in GitHub, and a login port open to the internet |
| What starts a deploy? | **A merge to `main` that changes `shop/`** | Every merge: a docs change would use up the slot that holds the last good version |
| How does Rollback sign in to Bedrock? | **A new Bedrock API key that lasts 90 days**, saved only on the server. No new code | The server's own AWS role: nothing to renew, and what AWS recommends for production. But it needs another package, and the shop containers could use that role too |

## Cost

AWS's list prices for Mumbai, for a server that is always on:

| Item | Per month |
|---|---|
| Server, `t3.micro` | $8.18 |
| Public address | $3.65 |
| Disk, 10 GB | $0.91 |
| **Total** | **about $13** |

- The $100 credit would last about 7 months. The Free plan itself ends 6 months after sign-up.
- Stopping the server when it isn't needed leaves only the disk, under $1 a month.
- GitHub Actions and the image storage are free for a public repo.
- Calls to Grok are extra, at about $0.004 per incident.

## Behaviour

**A normal deploy**

1. A merge to `main` changes something in `shop/`. Actions runs all the tests.
2. Actions builds the shop image, names it after the commit, and stores it in GitHub's image
   storage.
3. Actions signs in to AWS for a few minutes and asks the server to deploy that commit.
4. A script on the server does the rest:
   1. Download the image.
   2. Ask Rollback for a slot.
   3. Start the new version in that slot.
   4. Tell Rollback it is ready. Rollback checks it and switches visitors.
5. Actions shows the script's output, and is green only if the new version went live.

The owner can also start a deploy by hand in Actions. The first one works this way, and until then
the shop's address shows an error.

**When something fails**

In every row, visitors stay on the version they already had.

| Problem | Result |
|---|---|
| A test fails | No image is built and nothing is deployed |
| The image can't be downloaded | Stops before asking for a slot |
| An incident is open, or the live version is still being watched | Actions fails and shows Rollback's reason. The owner runs it again later |
| The same version is already live | Actions fails. A second copy would overwrite the last good version |
| The new version isn't healthy after 60 seconds | Actions fails. The next deploy reuses the slot |
| Two merges close together | The deploys run one at a time |
| An old deploy is run again after `shop/` has changed | Refused, because it would put old code live |
| The server is off | Actions fails |

If the version goes live and *then* fails, that is a rollback, not a failed deploy. Actions stays
green, and the incident has the details.

**When the server restarts**, all containers start by themselves with the versions they had.
Rollback reads its state from SQLite and points the proxy at the right shop.

**Updating Rollback, the proxy or the deploy script** is done by hand on the server, with a few
commands in the README. Rollback is what makes deploys safe, so it should not replace itself.
Nothing watches the shop for the few seconds that takes.

## Who can reach what

| Part | Reachable from |
|---|---|
| The shop, port 80 | Everyone |
| Rollback's API, port 8001 | The server itself only |
| The proxy's controls and the two shop ports | Other containers only, as now |
| A terminal on the server | The owner, in the AWS console (Session Manager) |

- **GitHub's sign-in** works only for the `main` branch of this repo. It can run the deploy command
  on this one server, with a full commit ID as the only input. It can't open a terminal or run
  anything else.
- **Secrets** are only in `.env` on the server. The two Rollback keys are generated there when it
  is created, and the owner adds the Bedrock key.
- **The containers can't use the server's AWS role.**
- **Actions logs are public**, so the script never prints a key.

The owner reads and closes incidents from that terminal for now. Step 5 decides how approving a
fix should work.

## Files that change

- **New:** `infra/server.yml` (the CloudFormation file), `infra/first_start.sh` (sets up a new
  server), `.github/workflows/deploy.yml`, and `scripts/deploy.py` (the script on the server, using
  only Python's standard library) with its tests
- **`docker-compose.yml`:** containers restart by themselves, port 8001 is open only to the
  machine itself, and the shop's image name and public port become settings. The defaults
  stay as they are now, so nothing changes on the PC
- **`.github/workflows/ci.yml`:** can also be started by the deploy workflow, so there is one list
  of tests
- **`scripts/traffic.py`:** takes an optional address, to send traffic to the server
- **`.env.example`** and **docs**

The code in `shop/` does not change, and there are no new packages. `rollback/` got two fixes after
the owner's test on the PC: it refuses a version that is already live, and the watch time starts
only after 20 visits have worked.

**Changes to the approved design**

- The deploy script on the server talks to Rollback, not Actions. So Rollback's API stays private,
  and the deploy key never leaves the server.
- Only merges that change `shop/` are deployed.

## Not included

- HTTPS and a domain name. The shop has no logins or real data. A domain costs money
- Approving fixes and opening pull requests (step 5)
- Backups of the SQLite file
- Alerts, or a second server

## What the owner must do

I can write and test the files first. After that, these need the owner:

1. Approve the cost above.
2. Create the server: upload `infra/server.yml` in the AWS console, and confirm that it may create
   permissions.
3. Copy two values it shows into the GitHub repo's settings.
4. Make the shop image public on GitHub after the first build. It starts private.
5. Create the 90-day Bedrock key and put it in `.env` on the server. Never paste it into the chat.
6. Approve the pushes to `main`, including one that is broken on purpose.

The README will have exact steps for each.

## How we know it works

**Before any AWS cost**

- `deploy.py` has automatic tests with a fake Rollback and fake Docker: a normal deploy, and each
  failure in the table that the script handles
- The real script runs against the real containers on the PC
- The CloudFormation file passes AWS's checker, `cfn-lint`
- All existing tests still pass

**On the real server**

1. Merge a harmless shop change while traffic runs. It goes live, and no request fails.
2. Merge a change that passes the tests but crashes under traffic, such as a stock count that runs
   out. Visitors go back to the old version, and the incident names the commit.
3. Merge again straight after a deploy. Actions fails and says the version is still being watched.
4. Stop and start the server. The same version is live, and the old incident is still there.
5. From the internet, port 80 answers, and ports 22, 8000, 8001 and 2019 don't.
6. Using GitHub's sign-in, try to run a different command. AWS refuses it.
7. Write down the memory in use, and check that the server's clock doesn't jump as it does on the
   PC. Step 6 depends on correct times.

## Known limits

- **Not tried on this account yet.** AWS's published rules for the Free plan allow every service
  used here, but Bedrock showed that an account can have extra limits.
- When the Free plan ends or the credit runs out, the account must be upgraded to a paid plan to
  keep the server.
- The server's address changes each time it is stopped and started. Deploys still work, because
  they use the server's ID.
- Changing the CloudFormation file later could replace the server, and its database with it. AWS
  shows this in a preview, so check that first.
- After the server restarts, visitors can reach the idle shop for about 3 seconds, until Rollback
  has started and points the proxy at the right one.
- The Bedrock key must be renewed after 90 days. When it expires, rollbacks still work, but
  incidents don't name a commit.
- If the server is down, the shop and Rollback are both down.
