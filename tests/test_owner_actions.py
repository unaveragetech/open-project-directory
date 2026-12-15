"""Owner 'close as' controls: comment commands + approve/reject labels
for manual-review submissions and operations issues."""
import json
import os

import yaml

from src.pipeline.owner_actions import (
    finalize_owner_action, handle_event, parse_command,
)
from src.pipeline.process_issue import build_manual_review_comment

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")

CATALOG = {"projects": [{
    "name": "Widget Forge", "slug": "widget-forge",
    "website_url": "https://widgetforge.dev",
    "documentation_url": "https://docs.widget.example.dev",
    "repository_url": "https://github.com/example/widget-forge",
    "description": "Forges widgets for everyone, every day.",
    "category": ["Utilities"], "pricing": "free", "creator": "Jesse",
    "quality_score": 91, "tags": ["utilities"],
}]}

SUBMISSION_BODY = """### Project name

Gadget Lab

### Website URL

https://gadgetlab.dev

### Description

A browser lab for prototyping small gadgets with live previews.

### Category

Developer Tools

### Documentation URL

https://docs.gadgetlab.dev

### Repository URL

https://github.com/gadgetlab/gadget-lab

### Creator

Jesse

### Submitted by

Human

### Pricing

free
"""


class FakeClient:
    def __init__(self, title="[Submission] Gadget Lab",
                 labels=("submitted", "needs-review"), body=SUBMISSION_BODY,
                 comments=None, permission="admin", state="open"):
        self.title, self.body, self.state = title, body, state
        self.labels = list(labels)
        self.existing_comments = comments or []
        self.permission = permission
        self.comments = []
        self.closed = False
        self.created_labels = []

    def get_issue(self, number):
        return {"number": number, "state": self.state, "title": self.title,
                "body": self.body,
                "labels": [{"name": label} for label in self.labels]}

    def list_comments(self, number):
        return [{"body": body} for body in self.existing_comments]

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

    def create_label(self, name, color="0e8a16", description=""):
        self.created_labels.append(name)
        return {}

    def get_collaborator_permission(self, login):
        return self.permission


def _data_path(tmp_path, catalog=None):
    path = tmp_path / "projects.json"
    path.write_text(json.dumps(catalog or CATALOG), encoding="utf-8")
    return str(path)


def _catalog(path):
    return json.loads(open(path, encoding="utf-8").read())["projects"]


def _comment_event(body, association="OWNER", login="owner",
                   user_type="User", issue=None):
    return {"action": "created",
            "issue": issue or {"number": 56, "state": "open",
                               "title": "[Submission] Gadget Lab",
                               "body": SUBMISSION_BODY,
                               "labels": [{"name": "submitted"},
                                          {"name": "needs-review"}]},
            "comment": {"body": body, "author_association": association,
                        "user": {"login": login, "type": user_type}}}


def _ops_issue(kind, body):
    return {"number": 60, "state": "open", "title": f"[{kind}] Widget Forge",
            "body": body, "labels": [{"name": kind.lower()},
                                     {"name": "needs-review"}]}


def _fake_inspect(score=90.0, decision="auto_approve"):
    def inspect(submission):
        return ({"http_status": 200, "https_ok": True, "dns_ok": True},
                {"rendered": True, "console_errors": [],
                 "broken_images": [], "broken_links": []},
                {}, {"score": score, "decision": decision,
                     "components": {}, "hard_fails": [],
                     "caps_applied": []})
    return inspect


def test_parse_command():
    assert parse_command("/approve") == ("approve", "")
    assert parse_command("looks good\n/reject too thin") == (
        "reject", "too thin")
    assert parse_command("please /approve this") == (None, "")
    assert parse_command("hello") == (None, "")


def test_owner_approve_submission_publishes_and_closes(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient(comments=[
        "**Gadget Lab** scored **83.20/100** — manual review."])
    result = handle_event(_comment_event("/approve"), path, client,
                          inspect_fn=_fake_inspect())
    assert result["catalog_changed"] is True
    assert result["slug"] == "gadget-lab"
    projects = _catalog(path)
    assert [p["slug"] for p in projects] == ["widget-forge", "gadget-lab"]
    assert projects[1]["quality_score"] == 83  # score from the issue
    assert "published" in client.labels
    assert "needs-review" not in client.labels
    assert not client.closed  # closes in finalize, after deploy
    outcome = tmp_path / "outcome.json"
    outcome.write_text(json.dumps(result), encoding="utf-8")
    finalize_owner_action(56, str(outcome), client)
    assert client.closed
    assert any("Closed as acceptable" in c and "83.20/100" in c
               and "/project/gadget-lab/" in c for c in client.comments)


def test_non_owner_approve_refused_no_publish(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient()
    event = _comment_event("/approve", association="NONE", login="rando")
    result = handle_event(event, path, client,
                          inspect_fn=_fake_inspect())
    assert result["outcome"] == "refused"
    assert [p["slug"] for p in _catalog(path)] == ["widget-forge"]
    assert not client.closed
    assert "published" not in client.labels
    assert any("owner action" in c for c in client.comments)
    # Second attempt by the same user: no repeat refusal spam.
    client.existing_comments = list(client.comments)
    client.comments = []
    again = handle_event(event, path, client, inspect_fn=_fake_inspect())
    assert again["outcome"] == "refused_repeat"
    assert client.comments == []


def test_reject_with_reason(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient()
    result = handle_event(_comment_event("/reject too thin to list"),
                          path, client)
    assert result["catalog_changed"] is False
    assert client.closed
    assert "failed" in client.labels
    assert "needs-review" not in client.labels
    assert any("Closed as rejected" in c and "too thin to list" in c
               for c in client.comments)
    assert [p["slug"] for p in _catalog(path)] == ["widget-forge"]


def test_rerun_rescores_and_publishes(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient()
    result = handle_event(_comment_event("/rerun"), path, client,
                          inspect_fn=_fake_inspect(91.0))
    assert result["outcome"] == "publish"
    assert result["catalog_changed"] is True
    assert "gadget-lab" in [p["slug"] for p in _catalog(path)]
    assert any("Re-inspection requested" in c for c in client.comments)
    assert any("Inspection results" in c for c in client.comments)
    outcome = tmp_path / "outcome.json"
    outcome.write_text(json.dumps(result), encoding="utf-8")
    finalize_owner_action(56, str(outcome), client)
    assert client.closed and "published" in client.labels


def test_label_approve_triggers_and_resets(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient(labels=["submitted", "needs-review", "approve"],
                        comments=["scored **80.00/100**"])
    event = {"action": "labeled",
             "issue": {"number": 56, "state": "open",
                       "title": "[Submission] Gadget Lab",
                       "body": SUBMISSION_BODY,
                       "labels": [{"name": "submitted"},
                                  {"name": "needs-review"},
                                  {"name": "approve"}]},
             "label": {"name": "approve"},
             "sender": {"login": "owner", "type": "User"}}
    result = handle_event(event, path, client, inspect_fn=_fake_inspect())
    assert result["catalog_changed"] is True
    assert "approve" not in client.labels  # trigger label removed
    assert "gadget-lab" in [p["slug"] for p in _catalog(path)]
    assert set(client.created_labels) == {"approve", "reject"}


def test_label_by_non_collaborator_refused(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient(labels=["submitted", "needs-review", "approve"],
                        permission="read")
    event = {"action": "labeled",
             "issue": {"number": 56, "state": "open",
                       "title": "[Submission] Gadget Lab",
                       "body": SUBMISSION_BODY, "labels": []},
             "label": {"name": "approve"},
             "sender": {"login": "rando", "type": "User"}}
    result = handle_event(event, path, client, inspect_fn=_fake_inspect())
    assert result["outcome"] == "refused"
    assert "approve" not in client.labels
    assert [p["slug"] for p in _catalog(path)] == ["widget-forge"]


def test_removal_approve_deletes_listing(tmp_path):
    path = _data_path(tmp_path)
    body = ("### Listing name or profile URL\n\nWidget Forge\n\n"
            "### Reason\n\nOwner request\n")
    client = FakeClient(title="[Removal] Widget Forge",
                        labels=["removal", "needs-review"], body=body)
    event = _comment_event("/approve", issue=_ops_issue("Removal", body))
    result = handle_event(event, path, client)
    assert result["catalog_changed"] is True
    assert _catalog(path) == []
    outcome = tmp_path / "outcome.json"
    outcome.write_text(json.dumps(result), encoding="utf-8")
    finalize_owner_action(60, str(outcome), client)
    assert client.closed
    assert any("listing removed" in c for c in client.comments)


def test_adjustment_approve_applies_parseable_fields(tmp_path):
    path = _data_path(tmp_path)
    body = ("### Listing name or profile URL\n\nWidget Forge\n\n"
            "### New description (optional)\n\n"
            "Forges better widgets, faster, right in your browser.\n\n"
            "### New pricing (optional)\n\nfreemium\n\n"
            "### New website URL (optional)\n\nnot-a-url\n")
    client = FakeClient(title="[Adjustment] Widget Forge",
                        labels=["adjustment", "needs-review"], body=body)
    event = _comment_event("/approve",
                           issue=_ops_issue("Adjustment", body))
    result = handle_event(event, path, client)
    assert result["catalog_changed"] is True
    listing = _catalog(path)[0]
    assert listing["description"].startswith("Forges better widgets")
    assert listing["pricing"] == "freemium"
    assert listing["website_url"] == "https://widgetforge.dev"
    assert "not an https URL" in result["final_comment"]
    assert "Needs a manual edit" in result["final_comment"]


def test_claim_approve_updates_creator_and_handle(tmp_path):
    path = _data_path(tmp_path)
    body = ("### Listing name or profile URL\n\nWidget Forge\n\n"
            "### Proof of ownership\n\nhttps://widget.example.dev/x\n\n"
            "### Your contact (optional)\n\n@widgetdev\n")
    client = FakeClient(title="[Claim] Widget Forge",
                        labels=["claim", "needs-review"], body=body)
    event = _comment_event("/approve", issue=_ops_issue("Claim", body))
    result = handle_event(event, path, client)
    assert result["catalog_changed"] is True
    listing = _catalog(path)[0]
    assert listing["creator"] == "widgetdev"
    assert listing["submitted_by_handle"] == "widgetdev"


def test_report_approve_actioned_and_remove_variant(tmp_path):
    body = ("### Listing name or profile URL\n\nWidget Forge\n\n"
            "### Report type\n\nSpam\n")
    path = _data_path(tmp_path)
    client = FakeClient(title="[Report] Widget Forge",
                        labels=["report", "needs-review"], body=body)
    result = handle_event(
        _comment_event("/approve", issue=_ops_issue("Report", body)),
        path, client)
    assert result["catalog_changed"] is False
    assert client.closed
    assert len(_catalog(path)) == 1  # stays live

    client = FakeClient(title="[Report] Widget Forge",
                        labels=["report", "needs-review"], body=body)
    result = handle_event(
        _comment_event("/approve remove",
                       issue=_ops_issue("Report", body)),
        path, client)
    assert result["catalog_changed"] is True
    assert _catalog(path) == []


def test_already_published_approve_idempotent(tmp_path):
    path = _data_path(tmp_path)
    body = SUBMISSION_BODY.replace("Gadget Lab", "Widget Forge").replace(
        "https://gadgetlab.dev", "https://widgetforge.dev")
    client = FakeClient(title="[Submission] Widget Forge",
                        labels=["submitted", "needs-review"], body=body)
    event = _comment_event("/approve", issue={
        "number": 56, "state": "open", "title": "[Submission] Widget Forge",
        "body": body, "labels": [{"name": "submitted"},
                                 {"name": "needs-review"}]})
    result = handle_event(event, path, client, inspect_fn=_fake_inspect())
    assert result["catalog_changed"] is False
    assert client.closed
    assert "published" in client.labels
    assert len(_catalog(path)) == 1  # no duplicate
    assert any("Already published" in c for c in client.comments)


def test_bot_comment_ignored(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient()
    event = _comment_event("/approve", association="NONE",
                           login="github-actions[bot]", user_type="Bot")
    result = handle_event(event, path, client, inspect_fn=_fake_inspect())
    assert result["outcome"] == "ignored_bot"
    assert client.comments == [] and not client.closed
    assert [p["slug"] for p in _catalog(path)] == ["widget-forge"]


def test_close_command_and_closed_issue_refusal(tmp_path):
    path = _data_path(tmp_path)
    client = FakeClient()
    result = handle_event(_comment_event("/close duplicate of #12"),
                          path, client)
    assert client.closed
    assert any("duplicate of #12" in c for c in client.comments)

    client = FakeClient(state="closed")
    result = handle_event(_comment_event("/approve"), path, client,
                          inspect_fn=_fake_inspect())
    assert result["outcome"] == "already_closed"
    assert [p["slug"] for p in _catalog(path)] == ["widget-forge"]


def test_manual_review_comment_lists_owner_actions():
    comment = build_manual_review_comment(
        {"name": "Gadget Lab"}, {"score": 83.2})
    assert "Owner actions" in comment
    for command in ("/approve", "/reject", "/rerun", "/close"):
        assert command in comment
    assert "#manual-review" in comment


def test_workflow_and_rules_page(tmp_path):
    workflow = yaml.safe_load(open(os.path.join(
        REPO_ROOT, ".github", "workflows", "owner-actions.yml"),
        encoding="utf-8"))
    triggers = workflow[True]  # YAML parses bare `on:` as True
    assert triggers["issue_comment"]["types"] == ["created"]
    assert triggers["issues"]["types"] == ["labeled"]
    assert workflow["permissions"]["contents"] == "write"
    assert workflow["permissions"]["issues"] == "write"
    assert workflow["concurrency"]["cancel-in-progress"] is False

    from src.publishing.generator import generate_site
    generate_site(os.path.join(REPO_ROOT, "data", "projects.json"),
                  str(tmp_path / "site"))
    rules = (tmp_path / "site" / "rules" / "index.html").read_text(
        encoding="utf-8")
    assert 'id="manual-review"' in rules
    assert "/approve" in rules and "/rerun" in rules
