"""Post or update the EvalGate report as a pull request comment.

One comment per pull request: the report body carries a hidden HTML marker,
and posting searches the PR's comments for that marker first. When a marked
comment exists it is edited in place; otherwise a new one is created. Re-runs
of the action therefore update a single comment instead of stacking a new
one on every push.

Outside a pull request context (a push build, a local run, a workflow with
no PR) posting is a graceful no-op: it reports "skipped" and succeeds,
because there is simply nowhere for a PR comment to go.

Only the standard library is used (urllib against the GitHub REST API), in
keeping with the package's zero-runtime-dependency rule. The HTTP opener is
injectable so tests can mock the API without any network access.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

MARKER = "<!-- evalgate:report -->"
API_BASE = "https://api.github.com"


class CommentError(RuntimeError):
    """The GitHub API could not complete a comment operation."""


def with_marker(body: str) -> str:
    """Return the report body with the hidden marker, adding it if absent."""
    if MARKER in body:
        return body
    return f"{MARKER}\n{body}"


def find_marked_comment(comments: list[dict], marker: str = MARKER) -> dict | None:
    """Return the first comment whose body carries the EvalGate marker."""
    for comment in comments:
        if marker in (comment.get("body") or ""):
            return comment
    return None


def api_request(
    method: str,
    url: str,
    token: str,
    payload: dict | None = None,
    opener=None,
):
    """One GitHub API request; returns the decoded JSON body.

    Raises CommentError on any HTTP or transport failure so callers never
    mistake a failed post for a successful one.
    """
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("X-GitHub-Api-Version", "2022-11-28")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    opener = opener if opener is not None else urllib.request.build_opener()
    try:
        with opener.open(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise CommentError(f"GitHub API {method} {url} failed: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise CommentError(f"GitHub API {method} {url} failed: {exc.reason}") from exc
    return json.loads(raw) if raw else {}


def list_comments(
    repo: str,
    number: int,
    token: str,
    api_base: str = API_BASE,
    opener=None,
) -> list[dict]:
    """All comments on an issue or PR, following pagination."""
    comments: list[dict] = []
    page = 1
    while True:
        url = (
            f"{api_base}/repos/{repo}/issues/{number}/comments"
            f"?per_page=100&page={page}"
        )
        batch = api_request("GET", url, token, opener=opener)
        if not isinstance(batch, list):
            raise CommentError(f"GitHub API returned a non-list comment page: {batch!r}")
        comments.extend(batch)
        if len(batch) < 100:
            return comments
        page += 1


def upsert_comment(
    repo: str,
    number: int,
    body: str,
    token: str,
    api_base: str = API_BASE,
    opener=None,
) -> tuple[str, int]:
    """Create the EvalGate comment, or update it if one already exists.

    Returns ("created" | "updated", comment_id).
    """
    body = with_marker(body)
    existing = find_marked_comment(
        list_comments(repo, number, token, api_base=api_base, opener=opener)
    )
    if existing is not None:
        comment_id = int(existing["id"])
        url = f"{api_base}/repos/{repo}/issues/comments/{comment_id}"
        api_request("PATCH", url, token, {"body": body}, opener=opener)
        return "updated", comment_id
    url = f"{api_base}/repos/{repo}/issues/{number}/comments"
    created = api_request("POST", url, token, {"body": body}, opener=opener)
    return "created", int(created["id"])


def pr_context_from_env(env) -> tuple[str, int] | None:
    """Resolve (repo, PR number) from a GitHub Actions environment.

    Returns None when the environment is not a pull request context, which
    is the signal to skip posting rather than fail.
    """
    if env.get("GITHUB_EVENT_NAME") not in ("pull_request", "pull_request_target"):
        return None
    repo = env.get("GITHUB_REPOSITORY") or ""
    number: int | None = None
    # GITHUB_REF looks like "refs/pull/123/merge" on PR builds.
    parts = (env.get("GITHUB_REF") or "").split("/")
    if len(parts) >= 3 and parts[0] == "refs" and parts[1] == "pull":
        try:
            number = int(parts[2])
        except ValueError:
            number = None
    if number is None and env.get("GITHUB_EVENT_PATH"):
        try:
            event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
            number = int(event["pull_request"]["number"])
        except (OSError, ValueError, KeyError, TypeError):
            number = None
    if not repo or number is None:
        return None
    return repo, number


def post_comment(
    report_path: str | Path,
    token: str | None = None,
    repo: str | None = None,
    number: int | None = None,
    env=None,
    opener=None,
) -> tuple[str, str]:
    """Post the report file as the PR's EvalGate comment.

    Returns (action, detail) where action is "created", "updated" or
    "skipped". Skipping happens only outside a pull request context; a real
    API or token problem raises CommentError instead of pretending success.
    """
    env = os.environ if env is None else env
    if repo is None or number is None:
        context = pr_context_from_env(env)
        if context is None:
            return "skipped", "not a pull request context; nothing to post"
        repo, number = context
    token = token or env.get("GITHUB_TOKEN") or env.get("GH_TOKEN")
    if not token:
        raise CommentError(
            "no GitHub token available; pass --token or set GITHUB_TOKEN"
        )
    body = Path(report_path).read_text(encoding="utf-8")
    action, comment_id = upsert_comment(repo, number, body, token, opener=opener)
    return action, f"comment {comment_id} on {repo}#{number}"
