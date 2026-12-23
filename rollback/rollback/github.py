"""Reads commits from GitHub. The agents only ever get changes made inside shop/."""

import httpx2

from rollback.config import settings

client = httpx2.Client(base_url="https://api.github.com", timeout=10)


class GitHubError(Exception):
    pass


def _get(path: str, /, **params) -> dict | list:
    for _ in range(2):
        try:
            response = client.get(f"/repos/{settings.github_repo}/{path}", params=params)
        except httpx2.TransportError as error:
            problem = f"GitHub did not answer: {error!r}"
            continue
        if response.is_success:
            return response.json()
        problem = f"GitHub answered {response.status_code} for {path}"
        if response.status_code < 500:
            break  # asking again won't help
    raise GitHubError(problem)


def shop_commits(old: str, new: str) -> list[str]:
    """IDs of the commits after `old`, up to `new`, that changed shop/. Oldest first."""
    between = _get(f"compare/{old}...{new}")
    if between["total_commits"] > len(between["commits"]):
        raise GitHubError(f"There are too many commits between {old} and {new}")
    changed_shop = {c["sha"] for c in _get("commits", sha=new, path="shop", per_page=100)}
    return [
        commit["sha"]
        for commit in between["commits"]
        # A merge commit has two parents, and repeats changes from other commits.
        if commit["sha"] in changed_shop and len(commit["parents"]) == 1
    ]


def describe_commit(sha: str) -> str:
    """The commit's message and its code changes, leaving out files outside shop/."""
    commit = _get(f"commits/{sha}")
    changes = [
        f"{file['status']} {file['filename']}\n{file.get('patch', '(changes not shown)')}"
        for file in commit["files"]
        if file["filename"].startswith("shop/")
    ]
    return "\n\n".join([commit["commit"]["message"], *changes])
