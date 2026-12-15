"""Submission Rules & Quality Criteria page (/rules/) + comment wiring.

The rules page is the public rulebook; issue comments deep-link to its
anchors, so the anchor ids are a stable contract.
"""
import os
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

RULES_URL = "https://unaveragetech.github.io/open-project-directory/rules/"
ANCHORS = ("star", "honesty", "agent-disclosure", "links",
           "description",
           "scoring", "caps", "hard-fails", "checklist", "rejected")


def _build(tmp):
    from src.publishing.generator import generate_site
    out = os.path.join(tmp, "site")
    counts = generate_site(os.path.join(ROOT, "data", "projects.json"),
                           out, base_path="/open-project-directory")
    return out, counts


def test_rules_page_generated_with_anchors_and_criteria():
    with tempfile.TemporaryDirectory() as tmp:
        out, counts = _build(tmp)
        assert counts["rules_pages"] == 1
        rules = open(os.path.join(out, "rules", "index.html"),
                     encoding="utf-8").read()
        assert "Submission Rules" in rules
        for anchor in ANCHORS:
            assert f'id="{anchor}"' in rules, anchor
        # The actual enforced rules are stated.
        assert "stargazers" in rules
        assert "only to agent" in rules
        assert "trusted friend of humanity" in rules.lower()
        assert "whose behalf" in rules.lower()
        assert "never stored" in rules and "never published" in rules
        assert "differ" in rules and "placeholder" in rules.lower()
        assert "40 characters" in rules
        assert "capped at" in rules and "69" in rules and "59" in rules
        assert "85" in rules and "70" in rules and "60" in rules
        assert "primecomputerpieces@gmail.com" in rules
        assert "llew" not in rules.lower()
        # Directory index links to the rules page (nav/footer).
        index = open(os.path.join(out, "index.html"),
                     encoding="utf-8").read()
        assert "/rules/" in index


def test_rule_anchor_mapping():
    from src.pipeline.process_issue import rule_anchor_for
    assert rule_anchor_for(
        "⭐ star required: the account that opened this issue has not "
        "starred the repository") == "#star"
    assert rule_anchor_for(
        "star confirmation is unchecked — star the repo") == "#star"
    assert rule_anchor_for(
        "honesty check not declared — agent/AI submissions must tick "
        "\"Click if you're a trusted friend of humanity\""
    ) == "#honesty"
    assert rule_anchor_for(
        "agent submission must state on whose behalf it is submitted"
    ) == "#agent-disclosure"
    assert rule_anchor_for(
        "missing required field: submitted_by") == "#agent-disclosure"
    assert rule_anchor_for(
        "documentation URL must differ from the website URL") == "#links"
    assert rule_anchor_for(
        "repository URL 'https://example.com/your-project' is a "
        "placeholder — link the real destination") == "#links"
    assert rule_anchor_for(
        "description is too short (9 characters)") == "#description"
    assert rule_anchor_for(
        "project name 'My Project' is a generic placeholder"
    ) == "#description"
    assert rule_anchor_for(
        "Score capped at 59: no documentation URL, no repository URL "
        "and no contact.") == "#caps"
    assert rule_anchor_for(
        "Quality score 59.00/100 is in the below 60 band") == "#scoring"
    assert rule_anchor_for("Hard fail: `phishing_detected`") == "#hard-fails"
    assert rule_anchor_for("missing required field: creator") is None


def test_invalid_comment_links_rules_and_specific_anchors():
    from src.pipeline.process_issue import build_invalid_comment
    comment = build_invalid_comment([
        "star confirmation is unchecked — star the "
        "open-project-directory repo, then resubmit",
        "agent submission must state the agent's name/branding",
        "documentation URL must differ from the website URL — the same "
        "link was given for both",
        "description looks like repeated placeholder text — describe "
        "the real project in your own words",
    ])
    assert RULES_URL in comment
    assert RULES_URL + "#star" in comment
    assert RULES_URL + "#agent-disclosure" in comment
    assert RULES_URL + "#links" in comment
    assert RULES_URL + "#description" in comment
    # Original error text is kept intact.
    assert "star confirmation is unchecked" in comment


def test_denied_comment_links_scoring_and_caps_anchors():
    from src.pipeline.process_issue import build_denied_comment
    comment = build_denied_comment(
        {"name": "Thin Demo"},
        {"score": 59.0, "decision": "reject", "hard_fails": []},
        ["Quality score 59.00/100 is in the below 60 · reject / "
         "quarantine band, below the 85-point bar for automatic approval.",
         "Score capped at 59: no documentation URL, no repository URL "
         "and no contact."],
        ["Add or expand public documentation (README / docs page) — "
         "at least 200 words of real docs.",
         "Fill in the optional submission fields (documentation, "
         "repository, pricing, contact)."])
    assert RULES_URL in comment
    assert RULES_URL + "#scoring" in comment
    assert RULES_URL + "#caps" in comment


def test_manual_review_and_acceptance_comments_link_rules():
    from src.pipeline.process_issue import (
        build_acceptance_comment, build_manual_review_comment)
    manual = build_manual_review_comment(
        {"name": "Widget Forge"}, {"score": 75.0})
    assert RULES_URL + "#scoring" in manual
    acceptance = build_acceptance_comment({"name": "Widget Forge"})
    assert RULES_URL in acceptance
