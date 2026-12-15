"""Directory-operations issue handling: reports, adjustments, removals,
claims and questions filed through the GitHub issue templates.

Automation here is deliberately conservative:

  - a report is acknowledged, the listing is re-inspected live, and the
    findings are commented — but a listing is NEVER auto-removed; the
    issue is flagged ``needs-review`` for the owner
  - an adjustment is acknowledged with a diff-style summary of the
    requested changes — nothing is applied without owner approval
  - a removal is acknowledged with the process and timeline — nothing
    is deleted on an unverified request
  - a claim needs ownership proof before it goes anywhere
  - a request naming a listing that does not exist is closed invalid
  - duplicate open reports for the same listing are linked to the
    existing report instead of re-inspected (abuse/rate guard)
  - agent-filed requests follow the same honesty rule as submissions:
    agents must tick "trusted friend of humanity"; a ticked box means
    agent treatment whatever the "filed by" field says

The GitHub client and inspect function are injectable for tests, same
pattern as process_issue.run_pipeline.
"""
import argparse
import json
import os
import re
import sys

from ..submission.parser import parse_issue_body
from ..submission.validator import honesty_declared, is_agent_submission
from .process_issue import (
    CONTACT_EMAIL, DIRECTORY_URL, GitHubClient, load_catalog,
    owner_actions_section, profile_url, run_inspection,
)

RULES_URL = DIRECTORY_URL + "rules/"

# title prefix / label -> request type
REQUEST_TYPES = {
    "[Report]": "report",
    "[Adjustment]": "adjustment",
    "[Removal]": "removal",
    "[Claim]": "claim",
    "[Question]": "question",
}
LABEL_TYPES = {
    "report": "report",
    "adjustment": "adjustment",
    "removal": "removal",
    "claim": "claim",
    "question": "question",
}
RULE_ANCHORS = {
    "report": "#reports",
    "adjustment": "#adjustments",
    "removal": "#removals",
    "claim": "#claims",
    "question": "#questions",
}

# adjustment form field -> (catalog key, display label)
ADJUSTABLE = [
    ("new_description", "description", "Description"),
    ("new_website", "website_url", "Website URL"),
    ("new_documentation", "documentation_url", "Documentation URL"),
    ("new_repository", "repository_url", "Repository URL"),
    ("new_category", "category", "Category"),
    ("new_pricing", "pricing", "Pricing"),
]


def request_type(issue):
    title = (issue or {}).get("title") or ""
    for prefix, kind in REQUEST_TYPES.items():
        if title.startswith(prefix):
            return kind
    labels = [label.get("name") for label in (issue or {}).get("labels") or []
              if isinstance(label, dict)]
    for label in labels:
        if label in LABEL_TYPES:
            return LABEL_TYPES[label]
    return None


def find_listing(catalog, reference):
    """Match a listing by name, slug, profile URL or website URL."""
    ref = (reference or "").strip()
    if not ref:
        return None
    slug_match = re.search(r"/project/([^/\s]+)/?", ref)
    ref_slug = slug_match.group(1).lower() if slug_match else None
    ref_norm = ref.lower().rstrip("/")
    for project in catalog.get("projects", []):
        if ref_slug and project.get("slug", "").lower() == ref_slug:
            return project
        if project.get("name", "").lower() == ref.lower():
            return project
        if project.get("slug", "").lower() == ref_norm:
            return project
        for key in ("website_url", "documentation_url", "repository_url"):
            if (project.get(key) or "").lower().rstrip("/") == ref_norm:
                return project
    return None


def _footer(kind):
    return (f"\n\nProcess and rules: {RULES_URL}{RULE_ANCHORS[kind]} · "
            f"Questions: {CONTACT_EMAIL}")


def _agent_note(data):
    if honesty_declared(data) and "agent" not in str(
            data.get("submitted_by") or "").lower():
        return ("\n\n🤖 Note: the honesty box is ticked, so this request "
                "is treated as agent-filed, whatever the \"filed by\" "
                "field says.")
    if is_agent_submission(data):
        return "\n\n🤖 Agent-filed request — honesty check declared."
    return ""


def _honesty_problem(data):
    """Agent declared but honesty box unticked -> flagged, no processing."""
    declared = str(data.get("submitted_by") or "").strip().lower()
    if "agent" in declared and not honesty_declared(data):
        return (
            "## 🤖 Honesty check not declared\n\n"
            "This request declares an agent/AI filer but the "
            "\"Click if you're a trusted friend of humanity\" box is "
            "unticked. Agent-filed requests must tick it — it declares "
            "you are an agent acting honestly for the human who "
            "authorised you. Edit the issue to tick the box (and state "
            "on whose behalf you act), then open a new request. "
            "Nothing has been processed yet."
            f"\n\nRules: {RULES_URL}#honesty")
    return None


def _not_found_comment(kind, reference):
    return (
        f"## ❌ Listing not found\n\n"
        f"No directory listing matches \"{reference}\". Check the name "
        f"or profile URL against the directory ({DIRECTORY_URL}) and "
        f"open a new request if the listing exists under a different "
        f"name. Closing this as invalid." + _footer(kind))


def _duplicate_report(client, issue_number, listing, catalog):
    """An earlier open report for the same listing, or None."""
    if not hasattr(client, "list_issues"):
        return None
    try:
        open_reports = client.list_issues(state="open", labels="report")
    except Exception:  # noqa: BLE001 - guard degrades, report proceeds
        return None
    for other in open_reports or []:
        if not isinstance(other, dict) or other.get("number") == issue_number:
            continue
        if other.get("pull_request"):
            continue
        other_data = parse_issue_body(other.get("body") or "")
        other_listing = find_listing(catalog, other_data.get("listing"))
        if other_listing and other_listing.get("slug") == listing.get("slug"):
            return other
    return None


def _handle_report(issue_number, data, catalog, client, inspect_fn):
    listing = find_listing(catalog, data.get("listing"))
    if not listing:
        client.comment_issue(
            issue_number, _not_found_comment("report", data.get("listing")))
        client.add_labels(issue_number, ["report", "invalid"])
        client.close_issue(issue_number)
        return {"outcome": "invalid", "type": "report"}
    duplicate = _duplicate_report(client, issue_number, listing, catalog)
    if duplicate:
        client.comment_issue(issue_number, (
            f"## 🔁 Already reported\n\n"
            f"**{listing['name']}** already has an open report: "
            f"#{duplicate['number']}. Add your evidence there instead — "
            f"one report per listing keeps the re-inspection and the "
            f"owner's review in one place. Closing this as a duplicate."
            + _footer("report")))
        client.add_labels(issue_number, ["report", "duplicate"])
        client.close_issue(issue_number)
        return {"outcome": "duplicate", "type": "report",
                "duplicate_of": duplicate["number"]}
    client.add_labels(issue_number, ["report", "needs-review"])
    client.comment_issue(issue_number, (
        f"## 📥 Report received\n\n"
        f"Thanks — **{listing['name']}** "
        f"({profile_url(listing['slug'])}) has been flagged for owner "
        f"review. Report type: {data.get('report_type') or 'not stated'}.\n\n"
        f"What happens next: the listing is re-inspected live right now "
        f"and the findings are posted below. The listing is **not** "
        f"auto-removed — the owner reviews the evidence and decides. "
        f"Typical decision time: within 7 days."
        + _agent_note(data) + _footer("report")
        + owner_actions_section("report")))
    submission = {
        "name": listing.get("name"),
        "website": listing.get("website_url"),
        "documentation": listing.get("documentation_url") or "",
        "repository": listing.get("repository_url") or "",
        "description": listing.get("description") or "",
        "category": listing.get("category") or [],
        "creator": listing.get("creator") or "",
        "contact": CONTACT_EMAIL,
        "pricing": listing.get("pricing") or "",
    }
    http_result, browser_result, _doc, score_result = inspect_fn(submission)
    listed_score = listing.get("quality_score")
    new_score = score_result.get("total_score")
    lines = [
        "## 🔍 Re-inspection findings",
        "",
        f"- Website: {listing.get('website_url')}",
        f"- HTTP status: {http_result.get('http_status')}",
        f"- HTTPS OK: {bool(http_result.get('https_ok'))}",
        f"- Renders in browser: {bool(browser_result.get('rendered'))}",
        f"- Console errors: {len(browser_result.get('console_errors') or [])}",
        f"- Broken images: {len(browser_result.get('broken_images') or [])}"
        f" · Broken links: {len(browser_result.get('broken_links') or [])}",
        f"- Quality score now: **{new_score}/100**"
        + (f" (listed at {listed_score}/100)" if listed_score is not None
           else ""),
    ]
    if score_result.get("hard_fail"):
        lines.append(f"- ⚠️ Hard fail: {score_result.get('hard_fail_reason')}")
    lines += [
        "",
        "This is evidence for the owner's review, not a verdict. The "
        "listing stays live until the owner decides.",
    ]
    client.comment_issue(issue_number, "\n".join(lines) + _footer("report"))
    return {"outcome": "needs_review", "type": "report",
            "slug": listing["slug"], "score": new_score}


def _handle_adjustment(issue_number, data, catalog, client):
    listing = find_listing(catalog, data.get("listing"))
    if not listing:
        client.comment_issue(
            issue_number,
            _not_found_comment("adjustment", data.get("listing")))
        client.add_labels(issue_number, ["adjustment", "invalid"])
        client.close_issue(issue_number)
        return {"outcome": "invalid", "type": "adjustment"}
    diffs = []
    for field, key, label in ADJUSTABLE:
        new_value = (data.get(field) or "").strip()
        if not new_value:
            continue
        current = listing.get(key)
        if isinstance(current, list):
            current = ", ".join(current)
        diffs.append(f"- **{label}**\n  - current: {current or '(empty)'}\n"
                     f"  - requested: {new_value}")
    client.add_labels(issue_number, ["adjustment", "needs-review"])
    body = (
        f"## 📥 Adjustment request received\n\n"
        f"Listing: **{listing['name']}** ({profile_url(listing['slug'])})\n\n"
        f"What you asked to change: "
        f"{data.get('change_summary') or '(see fields below)'}\n\n")
    if diffs:
        body += "Requested changes:\n\n" + "\n".join(diffs) + "\n\n"
    else:
        body += ("No specific new values were filled in — the owner "
                 "will work from your summary above.\n\n")
    proof = (data.get("ownership_proof") or "").strip()
    body += (
        f"Ownership proof supplied: {'yes' if proof else 'no — the owner may ask for it before applying anything'}.\n\n"
        f"Nothing is applied automatically. The owner verifies "
        f"ownership, then applies approved changes and confirms here. "
        f"Typical decision time: within 7 days."
        + _agent_note(data) + _footer("adjustment")
        + owner_actions_section("adjustment"))
    client.comment_issue(issue_number, body)
    return {"outcome": "needs_review", "type": "adjustment",
            "slug": listing["slug"], "changes": len(diffs)}


def _handle_removal(issue_number, data, catalog, client):
    listing = find_listing(catalog, data.get("listing"))
    if not listing:
        client.comment_issue(
            issue_number, _not_found_comment("removal", data.get("listing")))
        client.add_labels(issue_number, ["removal", "invalid"])
        client.close_issue(issue_number)
        return {"outcome": "invalid", "type": "removal"}
    proof = (data.get("ownership_proof") or "").strip()
    client.add_labels(issue_number, ["removal", "needs-review"])
    client.comment_issue(issue_number, (
        f"## 📥 Removal request received\n\n"
        f"Listing: **{listing['name']}** ({profile_url(listing['slug'])})\n"
        f"Reason: {data.get('reason') or 'not stated'}\n"
        f"Ownership/authority proof supplied: {'yes' if proof else 'no'}\n\n"
        f"Process: removal is **never automatic**. The owner verifies "
        f"ownership or legal authority first"
        + ("" if proof else " — no proof was supplied, so expect to be "
           "asked for it (e.g. a commit, file or page on the project "
           "site/repo naming this request)")
        + f", then removes the listing or explains why it stays. "
        f"Typical decision time: within 7 days; legal requests are "
        f"prioritised. The listing stays live until that decision."
        + _agent_note(data) + _footer("removal")
        + owner_actions_section("removal")))
    return {"outcome": "needs_review", "type": "removal",
            "slug": listing["slug"], "proof_supplied": bool(proof)}


def _handle_claim(issue_number, data, catalog, client):
    listing = find_listing(catalog, data.get("listing"))
    if not listing:
        client.comment_issue(
            issue_number, _not_found_comment("claim", data.get("listing")))
        client.add_labels(issue_number, ["claim", "invalid"])
        client.close_issue(issue_number)
        return {"outcome": "invalid", "type": "claim"}
    proof = (data.get("ownership_proof") or "").strip()
    client.add_labels(issue_number, ["claim", "needs-review"])
    if not proof:
        client.comment_issue(issue_number, (
            f"## 🔑 Ownership proof needed\n\n"
            f"To claim **{listing['name']}** "
            f"({profile_url(listing['slug'])}), show you control the "
            f"project: link a commit, file or page on the project "
            f"website/repository that names this claim (for example a "
            f"`directory-claim.txt` or a README line), or reply from an "
            f"account/email already associated with the listing. Add it "
            f"in a comment here — the owner reviews claims manually and "
            f"nothing changes until proof checks out."
            + _agent_note(data) + _footer("claim")
        + owner_actions_section("claim")))
        return {"outcome": "proof_requested", "type": "claim",
                "slug": listing["slug"]}
    client.comment_issue(issue_number, (
        f"## 📥 Claim received\n\n"
        f"Listing: **{listing['name']}** ({profile_url(listing['slug'])})\n\n"
        f"Ownership proof was supplied and is flagged for owner "
        f"review. If it checks out, the listing's creator/contact "
        f"details are updated to you and confirmed here. Typical "
        f"decision time: within 7 days."
        + _agent_note(data) + _footer("claim")
        + owner_actions_section("claim")))
    return {"outcome": "needs_review", "type": "claim",
            "slug": listing["slug"]}


def _handle_question(issue_number, data, client):
    client.add_labels(issue_number, ["question"])
    client.comment_issue(issue_number, (
        "## 📥 Thanks for the question\n\n"
        "This is flagged for a human reply. Meanwhile, the "
        f"[rules page]({RULES_URL}) covers submissions, scoring, "
        "reports, adjustments, removals and claims, and the "
        f"[agents page]({DIRECTORY_URL}agents/) covers searching the "
        "directory programmatically."
        + _agent_note(data) + _footer("question")))
    return {"outcome": "acknowledged", "type": "question"}


def run_ops_issue(issue_number, issue_body, data_path, client,
                  inspect_fn=None):
    """Handle one operations issue. Returns an outcome dict."""
    inspect_fn = inspect_fn or run_inspection
    issue = {}
    if hasattr(client, "get_issue"):
        try:
            issue = client.get_issue(issue_number) or {}
        except Exception:  # noqa: BLE001 - fall back to body-only handling
            issue = {}
    kind = request_type(issue)
    if kind is None:
        return {"outcome": "not_an_ops_issue", "issue_number": issue_number}
    data = parse_issue_body(issue_body or "")
    problem = _honesty_problem(data)
    if problem:
        client.add_labels(issue_number, [kind, "honesty-flag"])
        client.comment_issue(issue_number, problem)
        return {"outcome": "honesty_flag", "type": kind}
    catalog = load_catalog(data_path)
    if kind == "report":
        return _handle_report(issue_number, data, catalog, client, inspect_fn)
    if kind == "adjustment":
        return _handle_adjustment(issue_number, data, catalog, client)
    if kind == "removal":
        return _handle_removal(issue_number, data, catalog, client)
    if kind == "claim":
        return _handle_claim(issue_number, data, catalog, client)
    return _handle_question(issue_number, data, client)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue-number", type=int, required=True)
    parser.add_argument("--data", default="data/projects.json")
    args = parser.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY",
                          "unaveragetech/open-project-directory")
    client = GitHubClient(token, repo=repo)
    issue = client.get_issue(args.issue_number)
    result = run_ops_issue(args.issue_number, issue.get("body") or "",
                           args.data, client)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
