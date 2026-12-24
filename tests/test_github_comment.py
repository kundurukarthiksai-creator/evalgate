import io
import json
import urllib.error

import pytest

from evalgate.github_comment import (
    MARKER,
    CommentError,
    api_request,
    find_marked_comment,
    post_comment,
    pr_context_from_env,
    upsert_comment,
    with_marker,
)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeOpener:
    """Records requests and answers from a scripted handler."""

    def __init__(self, handler):
        self.handler = handler
        self.requests = []  # (method, url, payload dict | None)

    def open(self, request, timeout=None):
        payload = None
        if request.data is not None:
            payload = json.loads(request.data.decode("utf-8"))
        self.requests.append((request.get_method(), request.full_url, payload))
        result = self.handler(request.get_method(), request.full_url, payload)
        if isinstance(result, Exception):
            raise result
        return FakeResponse(json.dumps(result).encode("utf-8"))


def test_with_marker_adds_once_and_is_idempotent():
    body = "## EvalGate report\n"
    marked = with_marker(body)
    assert marked.startswith(MARKER)
    assert with_marker(marked) == marked


def test_find_marked_comment_picks_the_marked_one():
    comments = [
        {"id": 1, "body": "a human comment"},
        {"id": 2, "body": f"{MARKER}\nold report"},
        {"id": 3, "body": "another comment"},
    ]
    assert find_marked_comment(comments)["id"] == 2
    assert find_marked_comment([{"id": 9, "body": "no marker"}]) is None
    assert find_marked_comment([]) is None


def test_upsert_creates_when_no_marked_comment_exists():
    def handler(method, url, payload):
        if method == "GET":
            return [{"id": 1, "body": "unrelated"}]
        if method == "POST":
            return {"id": 42}
        raise AssertionError(method)

    opener = FakeOpener(handler)
    action, comment_id = upsert_comment("o/r", 7, "report body", "tok", opener=opener)
    assert (action, comment_id) == ("created", 42)
    methods = [m for m, _, _ in opener.requests]
    assert methods == ["GET", "POST"]
    post_payload = opener.requests[1][2]
    assert MARKER in post_payload["body"]
    assert "report body" in post_payload["body"]


def test_upsert_updates_the_existing_marked_comment():
    def handler(method, url, payload):
        if method == "GET":
            return [
                {"id": 5, "body": "someone else's comment"},
                {"id": 9, "body": f"{MARKER}\nold report"},
            ]
        if method == "PATCH":
            return {"id": 9}
        raise AssertionError(f"unexpected {method}")

    opener = FakeOpener(handler)
    action, comment_id = upsert_comment("o/r", 7, "new report", "tok", opener=opener)
    assert (action, comment_id) == ("updated", 9)
    methods = [m for m, _, _ in opener.requests]
    assert methods == ["GET", "PATCH"]  # updated in place, never a second comment
    patch_url = opener.requests[1][1]
    assert patch_url.endswith("/issues/comments/9")
    assert "new report" in opener.requests[1][2]["body"]


def test_api_request_raises_comment_error_on_http_failure():
    def handler(method, url, payload):
        return urllib.error.HTTPError(url, 403, "Forbidden", None, None)

    opener = FakeOpener(handler)
    with pytest.raises(CommentError):
        api_request("GET", "https://api.github.com/x", "tok", opener=opener)


def test_pr_context_from_env_parses_pull_ref():
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_REF": "refs/pull/123/merge",
    }
    assert pr_context_from_env(env) == ("o/r", 123)


def test_pr_context_from_env_reads_event_payload(tmp_path):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 55}}), encoding="utf-8")
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_REF": "refs/heads/feature",
        "GITHUB_EVENT_PATH": str(event),
    }
    assert pr_context_from_env(env) == ("o/r", 55)


def test_pr_context_from_env_none_outside_pr():
    assert pr_context_from_env({"GITHUB_EVENT_NAME": "push"}) is None
    assert pr_context_from_env({}) is None
    assert pr_context_from_env(
        {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/1/merge"}
    ) is None  # no repository


def test_post_comment_skips_gracefully_outside_pr_context(tmp_path):
    report = tmp_path / "report.md"
    report.write_text("## EvalGate report\n", encoding="utf-8")
    action, detail = post_comment(report, env={})
    assert action == "skipped"
    assert "pull request" in detail


def test_post_comment_without_token_in_pr_context_is_an_error(tmp_path):
    report = tmp_path / "report.md"
    report.write_text("body", encoding="utf-8")
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_REF": "refs/pull/3/merge",
    }
    with pytest.raises(CommentError):
        post_comment(report, env=env)


def test_post_comment_end_to_end_with_explicit_target(tmp_path):
    report = tmp_path / "report.md"
    report.write_text("## EvalGate report\n", encoding="utf-8")

    def handler(method, url, payload):
        if method == "GET":
            return []
        return {"id": 100}

    opener = FakeOpener(handler)
    action, detail = post_comment(
        report, token="tok", repo="o/r", number=8, env={}, opener=opener
    )
    assert action == "created"
    assert "o/r#8" in detail
