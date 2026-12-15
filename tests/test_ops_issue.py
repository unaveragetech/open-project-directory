"""Directory-operations flows: report / adjustment / removal / claim /
question templates and their automated handling."""
import json
import os

import yaml

from src.pipeline.ops_issue import find_listing, run_ops_issue

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")

CATALOG = {"projects": [{
    "name": "Widget Forge", "slug": "widget-forge",
    "website_url": "https://widget.example.dev/",
    "documentation_url": "https://docs.widget.example.dev/",
    "repository_url": "https://github.com/example/widget-forge",
    "description": "Forges widgets.", "category": ["Utilities"],
    "pricing": "free", "creator": "Jesse", "quality_score": 91,
}]}


class FakeClient:
    def __init__(self, title, labels, open_reports=None):
        self.title = title
        self.labels = list(labels)
        self.open_reports = open_reports or []
        self.comments = []
        self.added_labels = []
        self.closed = False

    def get_issue(self, number):
        return {"number": number, "state": "open", "title": self.title,
                "labels": [{"name": label} for label in self.labels]}

    def list_issues(self, state="open", labels="report"):
        return self.open_reports

    def comment_issue(self, number, body):
        self.comments.append(body)
        return {}

    def add_labels(self, number, labels):
        self.added_labels.extend(labels)
        return {}

    def close_issue(self, number):
        self.closed = True
        return {}


def _data_path(tmp_path):
    path = tmp_path / "projects.json"
    path.write_text(json.dumps(CATALOG), encoding="utf-8")
    return str(path)


def _body(listing="Widget Forge", filed_by="Human", extra=""):
    return (f"### Listing name or profile URL\n\n{listing}\n\n{extra}"
            f"### Filed by\n\n{filed_by}\n")


def _fake_inspect(submission):
    return ({"http_status": 200, "https_ok": True},
            {"rendered": True, "console_errors": [],
             "broken_images": [], "broken_links": []},
            {}, {"total_score": 88.0, "hard_fail": False})


def test_find_listing_by_name_slug_and_url():
    assert find_listing(CATALOG, "widget forge")["slug"] == "widget-forge"
    assert find_listing(CATALOG, "widget-forge")["slug"] == "widget-forge"
    assert find_listing(
        CATALOG,
        "https://unaveragetech.github.io/open-project-directory"
        "/project/widget-forge/")["slug"] == "widget-forge"
    assert find_listing(CATALOG, "Nope") is None


def test_valid_report_acks_inspects_and_flags(tmp_path):
    client = FakeClient("[Report] Widget Forge", ["report"])
    body = _body(extra="### Report type\n\nBroken link / site down\n\n"
                       "### Evidence / details\n\nHomepage 404s.\n\n")
    result = run_ops_issue(1, body, _data_path(tmp_path), client,
                           inspect_fn=_fake_inspect)
    assert result["outcome"] == "needs_review"
    assert "report" in client.added_labels
    assert "needs-review" in client.added_labels
    assert not client.closed  # never auto-removed
    assert any("Report received" in c for c in client.comments)
    findings = [c for c in client.comments if "Re-inspection" in c]
    assert findings and "88.0/100" in findings[0]
    assert "listed at 91/100" in findings[0]


def test_duplicate_report_linked_not_reinspected(tmp_path):
    earlier = {"number": 7, "body": _body()}
    client = FakeClient("[Report] Widget Forge again", ["report"],
                        open_reports=[earlier])
    inspected = []
    result = run_ops_issue(
        8, _body(), _data_path(tmp_path), client,
        inspect_fn=lambda s: inspected.append(s) or _fake_inspect(s))
    assert result == {"outcome": "duplicate", "type": "report",
                      "duplicate_of": 7}
    assert inspected == []
    assert client.closed
    assert any("#7" in c for c in client.comments)


def test_report_missing_listing_closed_invalid(tmp_path):
    client = FakeClient("[Report] Ghost", ["report"])
    result = run_ops_issue(2, _body(listing="Ghost"),
                           _data_path(tmp_path), client,
                           inspect_fn=_fake_inspect)
    assert result["outcome"] == "invalid"
    assert client.closed
    assert any("not found" in c for c in client.comments)


def test_adjustment_diff_summary_owner_approval(tmp_path):
    client = FakeClient("[Adjustment] Widget Forge", ["adjustment"])
    body = _body(extra="### What should change\n\nNew description.\n\n"
                       "### New description (optional)\n\nForges better "
                       "widgets, faster.\n\n"
                       "### Proof of ownership\n\nRepo commit abc123.\n\n")
    result = run_ops_issue(3, body, _data_path(tmp_path), client)
    assert result["outcome"] == "needs_review" and result["changes"] == 1
    assert not client.closed
    comment = client.comments[0]
    assert "current: Forges widgets." in comment
    assert "requested: Forges better widgets, faster." in comment
    assert "Nothing is applied automatically" in comment


def test_adjustment_missing_listing_closed_invalid(tmp_path):
    client = FakeClient("[Adjustment] Ghost", ["adjustment"])
    result = run_ops_issue(4, _body(listing="Ghost"),
                           _data_path(tmp_path), client)
    assert result["outcome"] == "invalid" and client.closed


def test_removal_unverified_no_deletion_owner_review(tmp_path):
    client = FakeClient("[Removal] Widget Forge", ["removal"])
    body = _body(extra="### Reason\n\nOwner request (it is my project)\n\n"
                       "### Evidence / details\n\nPlease remove.\n\n")
    result = run_ops_issue(5, body, _data_path(tmp_path), client)
    assert result["outcome"] == "needs_review"
    assert result["proof_supplied"] is False
    assert "removal" in client.added_labels
    assert "needs-review" in client.added_labels
    assert not client.closed
    assert "never automatic" in client.comments[0]


def test_claim_missing_proof_requests_proof(tmp_path):
    client = FakeClient("[Claim] Widget Forge", ["claim"])
    result = run_ops_issue(6, _body(), _data_path(tmp_path), client)
    assert result["outcome"] == "proof_requested"
    assert not client.closed
    assert any("Ownership proof needed" in c for c in client.comments)


def test_claim_with_proof_flagged_for_review(tmp_path):
    client = FakeClient("[Claim] Widget Forge", ["claim"])
    body = _body(extra="### Proof of ownership\n\n"
                       "https://widget.example.dev/claim.txt\n\n")
    result = run_ops_issue(6, body, _data_path(tmp_path), client)
    assert result["outcome"] == "needs_review"


def test_agent_without_honesty_tick_flagged(tmp_path):
    client = FakeClient("[Report] Widget Forge", ["report"])
    result = run_ops_issue(9, _body(filed_by="Agent / AI"),
                           _data_path(tmp_path), client,
                           inspect_fn=_fake_inspect)
    assert result["outcome"] == "honesty_flag"
    assert "honesty-flag" in client.added_labels
    assert any("Honesty check not declared" in c for c in client.comments)


def test_agent_with_honesty_tick_processed(tmp_path):
    client = FakeClient("[Question] How?", ["question"])
    body = ("### Question / feedback\n\nHow do scores work?\n\n"
            "### Filed by\n\nAgent / AI\n\n"
            "### Trusted friend of humanity (agent/AI honesty check)\n\n"
            "- [x] 🤖 Click if you're a trusted friend of humanity\n")
    result = run_ops_issue(10, body, _data_path(tmp_path), client)
    assert result["outcome"] == "acknowledged"
    assert any("Agent-filed" in c for c in client.comments)


def test_human_with_box_ticked_gets_agent_treatment(tmp_path):
    client = FakeClient("[Question] How?", ["question"])
    body = ("### Question / feedback\n\nHi.\n\n"
            "### Filed by\n\nHuman\n\n"
            "### Trusted friend of humanity (agent/AI honesty check)\n\n"
            "- [x] 🤖 Click if you're a trusted friend of humanity\n")
    run_ops_issue(11, body, _data_path(tmp_path), client)
    assert any("treated as agent-filed" in c for c in client.comments)


def test_templates_and_workflow_valid():
    templates = {
        "report-project.yml": ("[Report] ", "report"),
        "adjust-listing.yml": ("[Adjustment] ", "adjustment"),
        "remove-listing.yml": ("[Removal] ", "removal"),
        "claim-listing.yml": ("[Claim] ", "claim"),
        "question.yml": ("[Question] ", "question"),
    }
    for filename, (prefix, label) in templates.items():
        path = os.path.join(REPO_ROOT, ".github", "ISSUE_TEMPLATE", filename)
        form = yaml.safe_load(open(path, encoding="utf-8"))
        assert form["title"] == prefix
        assert form["labels"] == [label]
        ids = [field.get("id") for field in form["body"]]
        assert "filed_by" in ids and "trusted_friend" in ids
    config = yaml.safe_load(open(os.path.join(
        REPO_ROOT, ".github", "ISSUE_TEMPLATE", "config.yml"),
        encoding="utf-8"))
    assert config["blank_issues_enabled"] is False
    assert config["contact_links"]
    workflow = yaml.safe_load(open(os.path.join(
        REPO_ROOT, ".github", "workflows", "ops.yml"), encoding="utf-8"))
    assert workflow["permissions"] == {"contents": "read",
                                       "issues": "write"}
    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_rules_page_documents_ops_flows(tmp_path):
    from src.publishing.generator import generate_site
    generate_site(os.path.join(REPO_ROOT, "data", "projects.json"),
                  str(tmp_path / "site"))
    rules = (tmp_path / "site" / "rules" / "index.html").read_text(
        encoding="utf-8")
    for anchor in ("reports", "adjustments", "removals", "claims",
                   "questions"):
        assert f'id="{anchor}"' in rules
    assert "never auto-removed" in rules
    assert "primecomputerpieces@gmail.com" in rules
