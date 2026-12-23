# 1: Two shops, one proxy

**Status:** approved by the owner and built, 23 December 2026

## Goal

Run two versions of the shop at the same time, and choose which one visitors reach with a
single command. Step 2 will use the same code to roll back automatically.

## Behaviour

```
visitors -> proxy :8000 -> shop-a (v1)
                       \-> shop-b (v2)
                 ^
rollback :8001 --+  switches over the private Docker network
```

**Containers**

| Container | Image | Open to visitors? |
|---|---|---|
| `proxy` | Caddy | Port 8000 |
| `shop-a` | `rollback-shop:<SHOP_A_VERSION>` | No |
| `shop-b` | `rollback-shop:<SHOP_B_VERSION>` | No |
| `rollback` | `rollback-service:dev` | Port 8001 |

- Both versions default to `dev`, so `docker compose up --build` still works with no setup.
- The proxy starts with visitors on `shop-a`. Its settings are in `proxy/caddy.json`.
- The shops write to `/logs/a.log` and `/logs/b.log`. `SHOP_LOG_FILE` becomes `SHOP_LOG_DIR`.

**Switching by hand**

```powershell
docker compose exec rollback python -m rollback.proxy
```

prints the live slot, `a` or `b`.

```powershell
docker compose exec rollback python -m rollback.proxy b
```

switches visitors to `shop-b` and prints the new live slot.

**The code**, in `rollback/rollback/proxy.py`:

- `live_slot()` asks the proxy which slot is live.
- `switch_to(slot)` tells the proxy to use that slot.
- The command checks the target shop's `/health` first.

**When something fails**, the command prints a clear message, exits with an error, and leaves
visitors where they were:

- the slot is not `a` or `b`
- the target shop is not healthy
- the proxy does not answer within 5 seconds

One exception, found while testing: a frozen proxy can still make the switch after it wakes up,
when the command has already given up. The message says to check which shop is live.

## Which proxy

| Option | How it switches | Verdict |
|---|---|---|
| **Caddy** | One web request to its private admin port | Picked. No Docker access, no shared files |
| Traefik | Watches a settings file for changes | Works, but the two containers must share a file, and we can't easily tell when the change took effect |
| nginx | Edit its settings file, then send it a reload signal | Sending the signal needs Docker access or an extra script |

## Files that change

- **New:** `proxy/caddy.json`, `rollback/rollback/proxy.py`, `rollback/tests/test_proxy.py`
- **Changed:** `docker-compose.yml`, `.env.example`, and `config.py` with its test, for the
  renamed setting and a new `PROXY_ADMIN_URL`
- **Package:** `httpx2` moves from a test package to a normal one
- **Docs:** `README.md`, `CLAUDE.md` and `context.md`, for the new ports and commands

The shop's own code does not change.

## Not included

- Automatic rollback, the database, the watcher and the deploy endpoints (step 2)
- Naming versions after commits, which starts with real deploys (step 4). Here they are `v1`
  and `v2`
- Remembering the switch. Until step 2, restarting the proxy sends visitors back to `shop-a`
- HTTPS

## How we know it works

**Automatic tests**, with a fake proxy:

- `live_slot()` reads both slots correctly
- `switch_to()` sends the right request
- each failure listed above gives an error and sends no switch request

**By hand, in Docker:**

1. Build `v1`. Rename a product, build `v2`, then undo the rename.
2. Start both. `http://localhost:8000/products` shows the `v1` name.
3. Switch to `b`. The same address shows the `v2` name. Switch back, and `v1` returns.
4. Switch while a script sends steady requests. No request fails.
5. Stop `shop-b` and try to switch to it. The command refuses, and visitors stay on `shop-a`.
6. The shops and the proxy's admin port can't be reached from outside Docker.
7. Each shop writes only to its own log file.
8. Write down how much memory the four containers use, to choose the EC2 size in step 4.

## Things to check first

- Caddy's guide says a list of targets can be replaced with one request, but only promises no
  downtime for a full settings reload. Check 4 tests this. If requests fail, send the full
  settings instead.
- Caddy's admin port only listens inside its own container by default. We have to open it to
  the private network, and confirm Caddy accepts requests from `rollback` there. The shops
  share that network, so they could reach it too. That is acceptable while they run only
  code the owner approved.
- `docker compose up --build` rebuilds `shop-a` from the current code, which would overwrite
  `v1`. With two real versions, use `docker compose up -d --no-build`.
