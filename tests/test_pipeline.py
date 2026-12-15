"""Tests for the end-to-end submission pipeline (src/pipeline)."""
import json
import os
import shutil

import pytest
import yaml

from src.inspection.scoring import score_inspection
from src.pipeline.process_issue import (
    OUTCOME_MAP,
    build_acceptance_comment,
    build_corrections,
    build_denied_comment,
    build_duplicate_comment,
    build_inspection_comment,
    build_invalid_comment,
    build_published_comment,
    finalize_published,
    profile_url,
    run_pipeline,
    submission_to_project,
)

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")


class FakeClient:
    """Stand-in for GitHubClient: records comments/labels/close calls."""

    def __init__(self, labels=None, state="open",
                 title="[Submission] Widget Forge"):
        self.labels = list(labels if labels is not None else ["submitted"])
        self.state = state
        self.title = title
        self.comments = []
        self.closed = False

    def get_issue(self, number):
        return {"number": number, "state": self.state, "title": self.title,
                "labels": [{"name": label} for label in self.labels]}

    def comment_issue(self, number, body):
        self.comments.append(body)
        return {}

    def add_labels(self, number, labels):
        for label in labels:
            if label not in self.labels:
                self.labels.append(label)
        return {}

    def remove_label(self, number, label):
        self.labels = [item for item in self.labels if item != label]
        return {}

    def close_issue(self, number):
        self.state = "closed"
        self.closed = True
        return {}


BODY = """### Project name
Widget Forge

### Website URL
https://widgetforge.dev

### Description
Builds and ships small developer widgets from the browser.

### Category
AI, Developer Tools

### Documentation URL
https://docs.widgetforge.dev

### Repository URL
https://github.com/widgetforge/widget-forge

### Creator
Jesse

### Submitted by
Human

### Pricing
free
"""

TOKENBROKER_BODY = """### Project name
TokenBroker

### Website URL
https://tokenbroker.org

### Description
Prepaid OpenAI-compatible AI API gateway.

### Category
AI, Developer Tools

### Documentation URL
https://tokenbroker.org/docs

### Creator
Jesse

### Submitted by
Human

### Pricing
freemium
"""


def _http_ok():
    return {"http_status": 200, "dns_ok": True, "https_ok": True,
            "final_url": "https://widgetforge.dev", "tls_version": "TLSv1.3",
            "security_headers": {
                "content-security-policy": "default-src 'self'",
                "strict-transport-security": "max-age=31536000",
                "x-content-type-options": "nosniff",
                "x-frame-options": "DENY",
                "referrer-policy": "no-referrer"},
            "missing_security_headers": [], "robots_txt": True,
            "sitemap": True, "errors": []}


def _browser_ok():
    return {"rendered": True, "empty_page": False, "placeholder": False,
            "title": "Example", "console_errors": [], "broken_images": [],
            "broken_links": [], "mobile_ok": True, "body_words": 1200,
            "errors": []}


def _docs_ok():
    return {"documentation": {"word_count": 500,
                              "source_url": "https://docs.widgetforge.dev"},
            "errors": []}


def _fake_inspect(decision_target="perfect"):
    """Return an inspect_fn producing a chosen decision band."""

    def inspect(submission):
        if decision_target == "perfect":
            http, browser, docs = _http_ok(), _browser_ok(), _docs_ok()
        elif decision_target == "manual_review":
            # Docs missing + console error -> 80.75, manual review.
            http, browser, docs = _http_ok(), _browser_ok(), \
                {"documentation": None, "errors": []}
            browser = dict(browser, console_errors=["boom"])
        elif decision_target == "corrections":
            # Site renders but is a placeholder page, no docs -> 63.75,
            # request corrections.
            http, browser, docs = _http_ok(), \
                {"rendered": True, "empty_page": False, "placeholder": True,
                 "title": "Coming soon", "console_errors": [],
                 "broken_images": [], "broken_links": [],
                 "mobile_ok": True, "body_words": 30, "errors": []}, \
                {"documentation": None, "errors": []}
        elif decision_target == "bad":
            http = {"http_status": None, "dns_ok": False, "https_ok": False,
                    "final_url": None, "missing_security_headers": [],
                    "errors": ["DNS failed"]}
            browser = {"rendered": False, "empty_page": True,
                       "placeholder": False, "title": None,
                       "console_errors": [], "broken_images": [],
                       "broken_links": [], "mobile_ok": False, "errors": []}
            docs = {"documentation": None, "errors": []}
        elif decision_target == "hard_fail":
            http, browser, docs = _http_ok(), _browser_ok(), _docs_ok()
            submission = dict(submission,
                              hard_fail_flags=["malware_detected"])
        else:  # pragma: no cover
            raise ValueError(decision_target)
        score = score_inspection(http, browser, docs, submission)
        return http, browser, docs, score

    return inspect


def _catalog(tmp_path, projects):
    path = tmp_path / "projects.json"
    path.write_text(json.dumps({"projects": projects}), encoding="utf-8")
    return str(path)


def _tokenbroker_entry():
    return {"name": "TokenBroker", "slug": "tokenbroker",
            "website_url": "https://tokenbroker.org",
            "creator": "Jesse", "category": ["AI"],
            "description": "Prepaid API gateway.", "pricing": "freemium",
            "tags": ["ai"]}


# --- comment builders -------------------------------------------------------

def test_acceptance_comment_lists_fields_and_next_steps():
    from src.pipeline.process_issue import parse_and_normalize
    submission = parse_and_normalize(BODY)
    comment = build_acceptance_comment(submission)
    assert "Widget Forge" in comment
    assert "https://widgetforge.dev" in comment
    assert "queued" in comment.lower()
    assert "Inspection" in comment and "Publish or deny" in comment


def test_invalid_comment_names_each_missing_field():
    comment = build_invalid_comment(
        ["missing required field: creator", "website must be a valid http(s) URL"])
    assert "missing required field: creator" in comment
    assert "website must be a valid http(s) URL" in comment
    assert "`failed`" in comment


def test_inspection_comment_has_score_table_band_and_findings():
    submission = {"name": "Widget Forge", "website": "https://widgetforge.dev"}
    score = score_inspection(_http_ok(), _browser_ok(), _docs_ok(),
                             {"name": "x", "website": "https://widgetforge.dev",
                              "description": "d", "category": ["AI"],
                              "creator": "c",
                              "documentation": "https://docs.widgetforge.dev",
                              "repository": "https://github.com/e/p",
                              "pricing": "free",
                              "contact": "team@widgetforge.dev"})
    comment = build_inspection_comment(submission, _http_ok(), _browser_ok(),
                                       _docs_ok(), score)
    assert "100" in comment
    assert "85–100" in comment
    assert "Website Accessibility" in comment
    assert "TLSv1.3" in comment
    assert "robots.txt" in comment


def test_denied_comment_has_reasons_and_corrections():
    comment = build_denied_comment(
        {"name": "Bad Project"},
        {"score": 30.0, "decision": "reject", "hard_fails": []},
        ["Quality score 30.00/100 is too low."],
        ["Serve the site over valid HTTPS."])
    assert "Bad Project" in comment
    assert "30.00/100" in comment
    assert "Serve the site over valid HTTPS." in comment
    assert "`failed`" in comment


def test_corrections_name_actual_shortfalls_not_generic_ones():
    # The #51 shape: valid HTTPS, all security headers missing, a real
    # rendered page with thin text, no docs/repo/contact. The fix list
    # must not tell it to serve HTTPS or replace a placeholder page.
    submission = {"name": "Thin Site", "website": "https://thin.example.dev",
                  "description": "d", "category": ["Education"],
                  "creator": "c"}
    http = dict(_http_ok(), security_headers={},
                missing_security_headers=[
                    "content-security-policy", "strict-transport-security",
                    "x-content-type-options", "x-frame-options",
                    "referrer-policy"])
    browser = dict(_browser_ok(), body_words=120)
    docs = {"documentation": None, "errors": []}
    score = score_inspection(http, browser, docs, submission)
    corrections = build_corrections(submission, http, browser, docs, score)
    joined = "\n".join(corrections)
    assert "HTTPS is valid; add the missing security policies" in joined
    assert "content-security-policy" in joined
    assert "Serve the site over valid HTTPS" not in joined
    assert "about 120 visible words" in joined
    assert "placeholder" not in joined
    assert "inspection found none" in joined
    assert "documentation URL, repository URL, pricing, contact" in joined


def test_corrections_still_call_out_real_https_and_placeholder():
    submission = {"name": "Bad Site", "website": "http://bad.example.dev",
                  "description": "d", "category": ["Education"],
                  "creator": "c", "documentation": "https://docs.example.dev",
                  "repository": "https://github.com/e/p", "pricing": "free",
                  "contact": "team@example.dev"}
    http = {"http_status": 200, "dns_ok": True, "https_ok": False,
            "missing_security_headers": [], "errors": []}
    browser = dict(_browser_ok(), placeholder=True, body_words=30,
                   console_errors=["boom"], broken_links=["/gone"])
    docs = {"documentation": {"word_count": 176,
                              "source_url": "https://docs.example.dev"},
            "errors": []}
    score = score_inspection(http, browser, docs, submission)
    joined = "\n".join(
        build_corrections(submission, http, browser, docs, score))
    assert "Serve the site over valid HTTPS" in joined
    assert "empty/placeholder page" in joined
    assert "176 words" in joined
    assert "1 console error(s)" in joined
    assert "1 broken link(s)" in joined


def test_duplicate_comment_has_live_url():
    comment = build_duplicate_comment(_tokenbroker_entry())
    assert profile_url("tokenbroker") in comment
    assert "Already listed" in comment
    assert "`published`" in comment


def test_published_comment_has_profile_url():
    comment = build_published_comment(
        {"name": "Widget Forge", "slug": "widget-forge"},
        {"score": 92.0, "decision": "auto_approve"})
    assert profile_url("widget-forge") in comment
    assert "92.00/100" in comment


def test_outcome_map_covers_all_decisions():
    assert OUTCOME_MAP["publish"] == ("published", True, True)
    assert OUTCOME_MAP["manual_review"] == ("needs-review", False, False)
    assert OUTCOME_MAP["denied"] == ("failed", True, False)
    assert OUTCOME_MAP["invalid"] == ("failed", True, False)
    assert OUTCOME_MAP["duplicate"] == ("published", True, False)


def test_submission_to_project_invents_no_features():
    from src.pipeline.process_issue import parse_and_normalize
    submission = parse_and_normalize(BODY)
    project, _ = submission_to_project(
        submission, {"score": 95.0}, today="2026-11-25", https_verified=True)
    assert project["slug"] == "widget-forge"
    assert project["features"] == []
    assert project["tags"] == ["ai", "developer-tools"]
    assert project["quality_score"] == 95
    assert project["last_verified"] == "2026-11-25"
    assert project["https_verified"] is True


# --- full pipeline runs with a fake client ----------------------------------

def test_invalid_submission_closes_with_failed_label(tmp_path):
    client = FakeClient()
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(1, "### Project name\nNope\n", data_path, client)
    assert outcome["outcome"] == "invalid"
    assert "missing required field" in " ".join(outcome["errors"])
    assert client.closed
    assert "failed" in client.labels
    assert any("needs fixes" in c for c in client.comments)
    assert json.loads(open(data_path).read())["projects"] == []


def test_publish_path_adds_project_and_waits_for_finalize(tmp_path):
    client = FakeClient()
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(2, BODY, data_path, client,
                           inspect_fn=_fake_inspect("perfect"),
                           today="2026-11-25")
    assert outcome["outcome"] == "publish"
    assert outcome["slug"] == "widget-forge"
    assert outcome["profile_url"] == profile_url("widget-forge")
    projects = json.loads(open(data_path).read())["projects"]
    assert len(projects) == 1
    assert projects[0]["name"] == "Widget Forge"
    assert projects[0]["features"] == []  # nothing invented
    # Not closed yet: the workflow deploys first, finalize closes it.
    assert not client.closed
    assert "passed" in client.labels
    assert "queued" not in client.labels
    assert any("Submission accepted" in c for c in client.comments)
    assert any("Inspection running" in c for c in client.comments)
    assert any("Inspection results" in c for c in client.comments)


def test_finalize_posts_live_url_labels_published_and_closes(tmp_path):
    client = FakeClient(labels=["submitted", "passed"])
    outcome_path = tmp_path / "pipeline_outcome.json"
    outcome_path.write_text(json.dumps({
        "outcome": "publish", "issue_number": 2, "slug": "widget-forge",
        "name": "Widget Forge", "profile_url": profile_url("widget-forge"),
        "score": 100.0, "decision": "auto_approve"}), encoding="utf-8")
    result = finalize_published(2, str(outcome_path), client)
    assert result["outcome"] == "published"
    assert result["profile_url"] == profile_url("widget-forge")
    assert client.closed
    assert "published" in client.labels
    assert any("Published!" in c and profile_url("widget-forge") in c
               for c in client.comments)


def test_duplicate_runs_inspection_then_closes_as_published(tmp_path):
    client = FakeClient(title="[Submission] TokenBroker")
    data_path = _catalog(tmp_path, [_tokenbroker_entry()])
    outcome = run_pipeline(3, TOKENBROKER_BODY, data_path, client,
                           inspect_fn=_fake_inspect("perfect"),
                           today="2026-11-25")
    assert outcome["outcome"] == "duplicate"
    assert outcome["slug"] == "tokenbroker"
    projects = json.loads(open(data_path).read())["projects"]
    assert len(projects) == 1  # no duplicate added
    assert client.closed
    assert "published" in client.labels
    joined = "\n".join(client.comments)
    assert "Submission accepted" in joined
    assert "Inspection running" in joined
    assert "Inspection results" in joined
    assert "Already listed" in joined
    assert profile_url("tokenbroker") in joined


def test_manual_review_leaves_issue_open_with_needs_review(tmp_path):
    client = FakeClient()
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(4, BODY, data_path, client,
                           inspect_fn=_fake_inspect("manual_review"),
                           today="2026-11-25")
    assert outcome["outcome"] == "manual_review"
    assert not client.closed
    assert "needs-review" in client.labels
    assert any("Manual review needed" in c for c in client.comments)
    assert json.loads(open(data_path).read())["projects"] == []


def test_denied_low_score_closes_with_failed_and_reasons(tmp_path):
    client = FakeClient()
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(5, BODY, data_path, client,
                           inspect_fn=_fake_inspect("bad"),
                           today="2026-11-25")
    assert outcome["outcome"] == "denied"
    assert client.closed
    assert "failed" in client.labels
    joined = "\n".join(client.comments)
    assert "Submission denied" in joined
    assert "Why it failed" in joined
    assert json.loads(open(data_path).read())["projects"] == []


def test_request_corrections_band_is_denied_for_now(tmp_path):
    client = FakeClient()
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(6, BODY, data_path, client,
                           inspect_fn=_fake_inspect("corrections"),
                           today="2026-11-25")
    assert outcome["outcome"] == "denied"
    assert outcome["decision"] == "request_corrections"
    assert client.closed
    assert "failed" in client.labels


def test_hard_fail_denied_even_with_high_score(tmp_path):
    client = FakeClient()
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(7, BODY, data_path, client,
                           inspect_fn=_fake_inspect("hard_fail"),
                           today="2026-11-25")
    assert outcome["outcome"] == "denied"
    assert outcome["decision"] == "reject"
    assert any("malware_detected" in c for c in client.comments)
    assert client.closed


def test_already_resolved_issue_is_skipped(tmp_path):
    client = FakeClient(labels=["submitted", "published"], state="closed")
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(8, BODY, data_path, client,
                           inspect_fn=_fake_inspect("perfect"))
    assert outcome["outcome"] == "already_resolved"
    assert client.comments == []


def test_non_submission_issue_is_skipped(tmp_path):
    client = FakeClient(labels=["bug"], title="Something is broken")
    data_path = _catalog(tmp_path, [])
    outcome = run_pipeline(9, BODY, data_path, client,
                           inspect_fn=_fake_inspect("perfect"))
    assert outcome["outcome"] == "not_a_submission"
    assert client.comments == []


# --- workflow wiring ---------------------------------------------------------

def test_submission_workflow_has_write_permissions_and_deploy():
    path = os.path.join(REPO_ROOT, ".github", "workflows", "submission.yml")
    with open(path, encoding="utf-8") as fh:
        workflow = yaml.safe_load(fh)
    permissions = workflow["permissions"]
    assert permissions["contents"] == "write"
    assert permissions["issues"] == "write"
    assert permissions["pages"] == "write"
    assert permissions["id-token"] == "write"
    text = open(path, encoding="utf-8").read()
    assert "process_issue" in text
    assert "--phase finalize" in text
    assert "deploy-pages" in text
    assert "published" in text


def test_unchecked_submission_flags_are_not_published():
    submission = {
        "name": "Widget Forge",
        "slug": "widget-forge",
        "website": "https://widgetforge.dev",
        "creator": "Tester",
        "description": "An educational utility.",
        "category": ["Education"],
        "flags": "- [ ] Open source\n- [x] Has a public API",
    }
    project, defaulted = submission_to_project(submission, None)
    assert project["open_source"] is False
    assert project["tags"] == ["education", "api"]
    assert project["pricing"] == "freemium"
    assert defaulted is True
