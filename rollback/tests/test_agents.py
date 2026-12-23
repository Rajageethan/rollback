"""The Investigator, with fake replies from GitHub and Claude. No test calls the real ones."""

import json
import threading
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx2
import pytest
from fastapi.testclient import TestClient

from rollback import agents, db, github, llm
from rollback.config import settings
from rollback.main import app
from rollback.watcher import Watcher

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FakeGitHub:
    """Commits between v1 and v2. Each one is {file name: code change}."""

    def __init__(self):
        self.commits = {
            "aaa": {"shop/app/main.py": "+harmless"},
            "bbb": {"shop/app/main.py": "+price = item['cost']"},
        }
        self.merges = set()
        self.total = None
        self.replies = []  # sent first, before the normal ones
        self.paths = []

    def __call__(self, request):
        path = request.url.path.removeprefix("/repos/me/shop/")
        self.paths.append(path)
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return httpx2.Response(reply)
        if path == "compare/v1...v2":
            found = [
                {"sha": sha, "parents": [{}, {}] if sha in self.merges else [{}]}
                for sha in self.commits
            ]
            total = self.total or len(found)
            return httpx2.Response(200, json={"total_commits": total, "commits": found})
        if path == "commits":
            assert request.url.params["sha"] == "v2"
            assert request.url.params["path"] == "shop"
            in_shop = [
                {"sha": sha}
                for sha, files in self.commits.items()
                if any(name.startswith("shop/") for name in files)
            ]
            return httpx2.Response(200, json=[{"sha": "older-than-v1"}, *in_shop])
        sha = path.removeprefix("commits/")
        files = [
            {"filename": name, "status": "modified", "patch": patch}
            for name, patch in self.commits[sha].items()
        ]
        reply = {"commit": {"message": f"Message of {sha}"}, "files": files}
        return httpx2.Response(200, json=reply)


class FakeClaude:
    """Gives the prepared replies in order, and remembers what it was sent."""

    def __init__(self):
        self.replies = [answer("bbb")]
        self.sent = []
        self.during_call = lambda: None

    def __call__(self, request):
        assert str(request.url) == "https://bedrock.test/anthropic/v1/messages"
        self.sent.append(json.loads(request.content))
        self.during_call()
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def text(self):
        return self.sent[-1]["messages"][0]["content"]


def answer(commit, reason="It reads a field that does not exist.", **changes):
    return claude_says(json.dumps({"commit": commit, "reason": reason}), **changes)


def claude_says(text, stop_reason="end_turn"):
    reply = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "test-model",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "x"},
            {"type": "text", "text": text},
        ],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 900, "output_tokens": 70},
    }
    return httpx2.Response(200, json=reply)


def claude_error(status):
    error = {"type": "error", "error": {"type": "api_error", "message": "no"}}
    return httpx2.Response(status, json=error)


@pytest.fixture
def fake_github(monkeypatch):
    fake = FakeGitHub()
    client = httpx2.Client(base_url="https://github.test", transport=httpx2.MockTransport(fake))
    monkeypatch.setattr(github, "client", client)
    return fake


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    client = httpx2.Client(transport=httpx2.MockTransport(fake))
    real = llm.anthropic.Anthropic
    monkeypatch.setattr(llm.anthropic, "Anthropic", partial(real, http_client=client))
    return fake


@pytest.fixture
def incident(shops, fake_github, claude, monkeypatch):
    """v2 failed and visitors are back on v1."""
    monkeypatch.setattr(settings, "llm_model", "test-model")
    monkeypatch.setattr(settings, "llm_base_url", "https://bedrock.test/anthropic")
    monkeypatch.setattr(settings, "llm_api_key", "test")
    monkeypatch.setattr(settings, "github_repo", "me/shop")
    old = db.start_deployment("v1")
    db.go_live(old["id"], NOW)
    db.mark_good(old["id"])
    new = db.start_deployment("v2")
    db.go_live(new["id"], NOW)
    db.open_incident(new, "5 of 5 failed", "KeyError: 'cost'", NOW, NOW, roll_back_to=old)
    return db.get_open_incident()


def investigate():
    """Do what the agent loop does, and return the incident afterwards."""
    agents.investigate(db.get_open_incident())
    return db.get_incident(1)


def test_names_the_commit_and_saves_the_step(incident, claude):
    result = investigate()
    assert result["cause_commit"] == "bbb"
    assert result["status"] == "needs_owner"
    assert result["reason"] == "5 of 5 failed"
    assert result["llm_calls"] == 1

    [step] = db.list_steps(1)
    assert step["agent"] == "investigator"
    assert step["input"] == claude.text
    assert json.loads(step["output"])["reason"] == "It reads a field that does not exist."
    assert (step["tokens_in"], step["tokens_out"], step["error"]) == (900, 70, None)


def test_claude_gets_the_error_and_every_commit(incident, claude):
    investigate()
    for expected in ("KeyError: 'cost'", "Message of aaa", "+harmless", "+price = item['cost']"):
        assert expected in claude.text
    schema = claude.sent[0]["output_config"]["format"]["schema"]
    assert schema["properties"]["commit"]["enum"] == ["aaa", "bbb", "none"]
    assert claude.sent[0]["max_tokens"] == 8000


def test_only_shop_changes_are_sent(incident, fake_github, claude):
    fake_github.commits["bbb"] |= {"bugs/01.md": "THE ANSWER", "docs/x.md": "NOTES"}
    fake_github.commits["ccc"] = {"bugs/02.md": "ANOTHER ANSWER"}
    fake_github.commits["ddd"] = {"shop/app/main.py": "+MERGED TWICE"}
    fake_github.merges.add("ddd")
    investigate()
    assert "+price = item['cost']" in claude.text
    for hidden in ("ANSWER", "NOTES", "bugs/", "docs/", "ccc", "MERGED TWICE", "older-than-v1"):
        assert hidden not in claude.text


def test_long_text_is_cut(incident, fake_github, claude):
    fake_github.commits["aaa"] = {"shop/app/main.py": "x" * 5000 + "END OF CHANGE"}
    with db.connect() as conn:
        conn.execute("UPDATE incidents SET error = ?", ["START " + "y" * 5000 + " KeyError"])
    investigate()
    assert "END OF CHANGE" not in claude.text
    assert "more characters]" in claude.text
    assert "START" not in claude.text
    assert "y KeyError" in claude.text


@pytest.mark.parametrize("reply", [claude_says("not json"), answer("zzz"), answer("bb")])
def test_bad_answer_uses_the_spare_call(incident, claude, reply):
    claude.replies = [reply, answer("bbb")]
    result = investigate()
    assert result["cause_commit"] == "bbb"
    assert result["llm_calls"] == 2
    first, second = db.list_steps(1)
    assert "Bad answer" in first["error"]
    assert first["tokens_out"] == 70
    assert second["error"] is None


def test_two_bad_answers_go_to_the_owner(incident, claude):
    claude.replies = [claude_says('{"commit": "bb', stop_reason="max_tokens"), answer("zzz")]
    result = investigate()
    assert result["status"] == "needs_owner"
    assert result["cause_commit"] is None
    assert "limit of 2 LLM calls" in result["reason"]
    assert "max_tokens" in db.list_steps(1)[0]["error"]
    assert len(claude.sent) == 2


@pytest.mark.parametrize(
    ("reply", "note"),
    [
        (claude_error(529), "The LLM call failed"),
        (claude_error(500), "The LLM call failed"),
        (claude_error(401), "The LLM call failed"),
        (httpx2.ReadTimeout("slow"), "The LLM call failed"),
        (httpx2.ConnectError("down"), "The LLM call failed"),
        (claude_says("", stop_reason="refusal"), "refused"),
        (answer("none", "The shop's disk is full."), "The shop's disk is full."),
    ],
)
def test_one_call_then_the_owner(incident, claude, reply, note):
    """One request each also proves that the package's own retries are off."""
    claude.replies = [reply]
    result = investigate()
    assert result["status"] == "needs_owner"
    assert result["cause_commit"] is None
    assert note in result["reason"]
    assert result["reason"].startswith("5 of 5 failed. ")
    assert len(claude.sent) == result["llm_calls"] == len(db.list_steps(1)) == 1


def github_is_down(fake):
    fake.replies = [httpx2.ConnectError("down")] * 2


def unknown_version(fake):
    fake.replies = [404]


def nothing_changed_shop(fake):
    fake.commits = {"aaa": {"docs/x.md": "+text"}}


def too_many_for_one_reply(fake):
    fake.total = 300


def twenty_one_commits(fake):
    fake.commits = {f"c{n}": {"shop/app/main.py": "+x"} for n in range(21)}


@pytest.mark.parametrize(
    ("problem", "note", "github_calls"),
    [
        (github_is_down, "GitHub did not answer", 2),
        (unknown_version, "GitHub answered 404", 1),
        (nothing_changed_shop, "no commit between the two versions", 2),
        (too_many_for_one_reply, "too many commits", 1),
        (twenty_one_commits, "21 commits changed the shop", 2),
    ],
)
def test_no_call_without_a_usable_list(incident, fake_github, claude, problem, note, github_calls):
    problem(fake_github)
    result = investigate()
    assert result["status"] == "needs_owner"
    assert note in result["reason"]
    assert result["llm_calls"] == len(claude.sent) == 0
    assert len(fake_github.paths) == github_calls


def test_twenty_commits_are_allowed(incident, fake_github, claude):
    fake_github.commits = {f"c{n}": {"shop/app/main.py": "+x"} for n in range(20)}
    claude.replies = [answer("c19")]
    assert investigate()["cause_commit"] == "c19"


@pytest.mark.parametrize("first_reply", [502, httpx2.ReadTimeout("slow")])
def test_github_gets_one_retry(incident, fake_github, first_reply):
    fake_github.replies = [first_reply]
    assert investigate()["cause_commit"] == "bbb"


@pytest.mark.parametrize("name", ["llm_model", "llm_base_url", "llm_api_key", "github_repo"])
def test_empty_settings_make_no_call(incident, fake_github, claude, monkeypatch, name):
    monkeypatch.setattr(settings, name, "")
    result = investigate()
    assert result["status"] == "needs_owner"
    assert name.upper() in result["reason"]
    assert claude.sent == fake_github.paths == []


def test_unexpected_crash_goes_to_the_owner(incident, monkeypatch):
    monkeypatch.setattr(github, "shop_commits", lambda *args: 1 / 0)
    result = investigate()
    assert result["status"] == "needs_owner"
    assert "The Investigator crashed" in result["reason"]


def test_call_is_saved_before_it_is_sent(incident, claude):
    seen = []
    claude.during_call = lambda: seen.append((db.get_incident(1)["llm_calls"], db.list_steps(1)))
    investigate()
    [(calls, [step])] = seen
    assert calls == 1
    assert step["input"] == claude.text
    assert step["output"] is None


def test_incident_closed_during_a_call_stays_closed(incident, claude):
    claude.during_call = lambda: db.close_incident(1, NOW)
    result = investigate()
    assert result["status"] == "closed"
    assert result["cause_commit"] is None
    assert result["reason"] == "5 of 5 failed"
    assert "bbb" in db.list_steps(1)[0]["output"]


def test_no_spare_call_after_the_incident_is_closed(incident, claude):
    claude.replies = [claude_says("not json"), answer("bbb")]
    claude.during_call = lambda: db.close_incident(1, NOW)
    investigate()
    assert len(claude.sent) == 1


def test_old_version_failing_during_a_call_wins(incident, claude):
    claude.during_call = lambda: db.call_owner(1, "The last good version then failed too")
    result = investigate()
    assert result["cause_commit"] is None
    assert result["reason"] == "5 of 5 failed. The last good version then failed too"


def test_restarts_during_calls_do_not_reset_the_limit(incident, claude):
    """A restart looks like this: the call was counted, but nothing was saved after it."""
    db.start_step(1, "investigator", "text", llm.MAX_CALLS, NOW)
    assert investigate()["cause_commit"] == "bbb"
    assert len(claude.sent) == 1


def test_second_restart_goes_to_the_owner(incident, claude):
    for _ in range(2):
        db.start_step(1, "investigator", "text", llm.MAX_CALLS, NOW)
    result = investigate()
    assert result["status"] == "needs_owner"
    assert "limit of 2 LLM calls" in result["reason"]
    assert claude.sent == []


def run_loop_until(condition, monkeypatch):
    """Run the real agent loop in a thread, until the condition is true."""
    monkeypatch.setattr(agents, "SECONDS_BETWEEN_CHECKS", 0.01)
    stop = threading.Event()
    thread = threading.Thread(target=agents.run, args=[stop], daemon=True)
    thread.start()
    try:
        for _ in range(500):
            if condition():
                return
            threading.Event().wait(0.01)
        pytest.fail("The agent loop did not get there in 5 seconds")
    finally:
        stop.set()
        thread.join(5)


def test_loop_picks_up_the_incident_once(incident, claude, monkeypatch):
    run_loop_until(lambda: db.get_incident(1)["status"] == "needs_owner", monkeypatch)
    assert db.get_incident(1)["cause_commit"] == "bbb"
    assert len(claude.sent) == 1


def test_loop_leaves_an_incident_without_a_rollback_alone(
    incident, claude, fake_github, monkeypatch
):
    db.close_incident(1, NOW)
    db.open_incident(db.live_deployment(), "late failure", "error", NOW, NOW)
    passes = []
    real = db.get_open_incident
    monkeypatch.setattr(db, "get_open_incident", lambda: passes.append(1) or real())
    run_loop_until(lambda: len(passes) >= 3, monkeypatch)
    assert claude.sent == fake_github.paths == []
    assert db.get_incident(2)["reason"] == "late failure"


def test_loop_survives_a_crash(incident, monkeypatch):
    real = db.get_open_incident
    crashes = [1]
    monkeypatch.setattr(
        db, "get_open_incident", lambda: 1 / 0 if crashes and crashes.pop() else real()
    )
    run_loop_until(lambda: db.get_incident(1)["cause_commit"] == "bbb", monkeypatch)


def test_stuck_call_does_not_stop_the_next_rollback(incident, shops, claude, monkeypatch, tmp_path):
    """The owner closes the incident while Claude is silent, and the next release fails too."""
    in_call, release = threading.Event(), threading.Event()

    def get_stuck():
        in_call.set()
        release.wait(5)

    claude.during_call = get_stuck

    def next_release_is_rolled_back():
        assert in_call.wait(5)
        db.close_incident(1, NOW)
        new = db.start_deployment("v3")
        db.go_live(new["id"], NOW)
        shops.live = new["slot"]
        later = NOW + timedelta(seconds=5)
        line = {"time": later.isoformat(), "version": "v3", "path": "/orders", "status": 500}
        log = tmp_path / f"{new['slot']}.log"
        log.write_text((json.dumps(line) + "\n") * 5, encoding="utf-8")
        Watcher().check(later)
        assert not release.is_set()
        assert db.live_deployment()["version"] == "v1"
        assert shops.live == "a"
        release.set()
        return True

    run_loop_until(next_release_is_rolled_back, monkeypatch)
    assert db.get_incident(1)["cause_commit"] is None


def test_owner_sees_the_steps_of_one_incident(incident, monkeypatch):
    investigate()
    monkeypatch.setattr(settings, "owner_key", "owner-test")
    client = TestClient(app, headers={"Authorization": "Bearer owner-test"})
    found = client.get("/incidents/1").json()
    assert found["cause_commit"] == "bbb"
    assert found["llm_calls"] == 1
    assert found["steps"][0]["tokens_in"] == 900
    assert "steps" not in client.get("/incidents").json()[0]
