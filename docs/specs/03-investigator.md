# 3: Investigator agent

**Status:** approved by the owner and built, 23 December 2026. The checks with real calls are not
done yet

## Goal

After a rollback, the incident names the commit that most likely caused it, and why. The owner
can read exactly what the agent was sent and what it answered.

`docs/rollback-design.md` has the full design. This spec covers the part built now.

## Decisions for the owner

Approving this spec accepts the recommended answers.

| Question | Recommended | Other option |
|---|---|---|
| Plain functions or LangGraph? | **Plain functions.** The agent is one LLM call, and its progress is already saved in SQLite | LangGraph: well known, but it would keep a second record of progress beside SQLite |
| How does Rollback sign in to Bedrock? | **A Bedrock API key in `.env`**, with an expiry date. It uses the three `LLM_*` settings we have | An AWS role: no key to leak, but it needs AWS's own package, and the server it suits doesn't exist until step 4. Decide again then |
| Is the GitHub repo public or private? | **Public.** It is a portfolio project, and reading commits then needs no token | Private: needs a read-only GitHub token in `.env` now |

A public repo also makes `bugs/` public in step 6. The agents still can't read it, because they
have no tools and get text only from `shop/`.

## Behaviour

**When it runs**

A new thread looks every 2 seconds for an open incident with the status `investigating`.

- An incident **with a rollback** now starts as `investigating`.
- An incident **without a rollback** still starts as `needs_owner`. A deploy is not the likely
  cause, so there is no commit to look for.

**What it does**

1. Ask GitHub for the commits after the last good version, up to the failing version, and for
   the commits that changed `shop/`. Keep the ones on both lists, without merge commits, because
   those repeat other commits. Then get the code changes of each, keeping only files in `shop/`.
2. Send Claude the error and those commits: ID, message and code changes.
3. Claude returns a `commit` and a `reason`, in a fixed format. It can answer `none` if none
   of them explains the error.
4. Plain code checks that the commit is on the list.
5. Save the commit in the incident and set it to `needs_owner`. The Fixer takes over from here
   in step 5.

Visitors were already moved to the old version before any of this starts.

**Limits**

| Limit | Value | Why |
|---|---|---|
| LLM calls | 2 per incident | One, plus one spare for a badly formatted answer. Step 5 raises this to the design's 6 |
| Commits | 20 | With more, we stop and ask the owner. Leaving some out could hide the real cause |
| Text per commit | 3,000 characters | The rest is cut, and the text says so |
| Error text | The last 3,000 characters | A traceback ends with the actual error |
| Answer length | 8,000 tokens | Includes the model's thinking, which we also pay for |
| Waiting for an answer | 2 minutes | |
| Thinking effort | Medium | Picking from a short list is a small job, and thinking costs money |

The call is counted and saved **before** it is sent, so a crash or restart can't get around the
limit. The Anthropic package normally retries failed calls by itself. We turn that off, because
those retries would not be counted.

**Cost, estimated from Anthropic's list price**

About $0.05 for a normal incident. The most the limits allow is about $0.25.

**What the owner sees**

`GET /incidents/{id}` also returns `cause_commit`, `llm_calls` and `steps`. Each step has the
agent, start time, full input, full output, tokens in, tokens out and any error. The agent's
reason is in the output. The list of all incidents stays short, without steps.

**When something fails**

Every row ends as `needs_owner`, with the cause added to the incident's `reason`. The shop is
not affected.

| Problem | Result |
|---|---|
| `LLM_*` or `GITHUB_REPO` settings are empty | No call is made |
| GitHub doesn't answer | One retry, then the owner |
| A version isn't a commit GitHub knows, such as `dev` | No call is made |
| No commit changed `shop/`, or more than 20 did | No call is made |
| Bedrock is down, too slow, or rejects the key | The owner, with no retry |
| Claude refuses to answer | The owner, with no retry |
| Bad format, a cut-off answer, or a commit not on the list | The spare call, then the owner |
| Claude says no commit explains it | The owner, with its reason saved |
| Any unexpected crash in the agent | Logged, then the owner |

Two cases need care:

- **Something else changes the incident during the call.** The owner may close it, or the old
  version may fail too, which now sets `needs_owner`. The agent's step is still saved, but it
  doesn't change the incident.
- **Rollback restarts during a call.** The status is still `investigating`, so it tries again,
  using the spare call.

**Untrusted text**

Tracebacks, commit messages and code could contain text that tries to instruct the model. It has
no tools and its answer must be on our list, so the worst result is a wrong commit.

## Files that change

- **New in `rollback/rollback/`:** `llm.py`, `github.py` and `agents.py`, with tests
- **Changed:** `db.py` (a `steps` table and new incident columns), `watcher.py`, `api.py`,
  `main.py` (starts the thread) and `config.py`
- **`.env.example`:** the Bedrock address (region `us-east-1`) and model ID filled in, and
  a new `GITHUB_REPO` setting
- **Docs:** `README.md`, `CLAUDE.md`, `context.md` and `rollback-design.md`

One new package: `anthropic`. The shop's code does not change.

The local database must be recreated, because SQLite can't change the list of allowed statuses.
It is empty today, so nothing is lost. All of the design's statuses are added now, so step 5
doesn't need this again.

Some step 2 tests expect `needs_owner` straight after a rollback. They change to
`investigating`, because this spec changes that behaviour.

**Small changes to the approved design**

- `commit` can be `none`. Without that, the model would have to blame a commit even when none fits.
- `steps` has tokens in and tokens out, not one `tokens` number, because their prices differ.

## Not included

- The Fixer, the Reviewer, pull requests, approve and reject (step 5)
- Running the Investigator again on the same incident
- Measuring how often it is right (step 6). One good answer here proves only that it works

## What the owner must do

The code and its tests need none of this. The real check does.

1. Create the GitHub repo and approve pushing to it.
2. Have an AWS account with a payment method, and set a budget alert.
3. Create a Bedrock API key and put it in `.env`. Never paste it into the chat.
4. Approve the real calls below.

## How we know it works

**Automatic tests**, with fake replies from Claude and GitHub:

- A good answer saves the commit, the step, the tokens and the call count
- Every row of the failure table, checking both the result and the number of calls made
- The limits: exactly 20 commits and 21, long code changes, and a long traceback
- Only `shop/` changes are sent. A commit that also changes `bugs/` or `docs/` shows only its
  `shop/` part
- The call is already counted when it is sent, and one call sends exactly one request
- The incident is closed, or the old version fails, during a call
- A restart during a call uses the spare, and a second restart goes to the owner
- An incident without a rollback never calls Claude
- The watcher still rolls back while the agent is stuck waiting

**In Docker, with real calls**, about $0.05 each:

1. Push a throwaway branch with one commit that breaks orders and two harmless ones. Deploy the
   last good commit, then the broken one. The shop rolls back, and the incident names the commit
   that broke it.
2. Use a wrong Bedrock key. The shop still rolls back, and the incident goes to the owner.
3. Compare the saved token counts with the cost estimate above, and correct it.

## Known limits

- The model ID, address and key have not been tried with a real call yet.
- It only looks at commits. A cause outside the code, such as a changed setting, ends as "no
  commit explains it" at best.
- Without a token, GitHub allows 60 requests an hour. One incident uses about 22 at
  most, plus retries.
- Tracebacks and code are sent to Amazon Bedrock. The demo shop holds no real customer data.
