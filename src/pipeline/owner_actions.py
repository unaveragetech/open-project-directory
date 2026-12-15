"""Owner "close as" controls for manual-review and operations issues.

GitHub has no custom issue buttons, so the controls are:

  - comment commands from the repo owner / a member / a collaborator:
    ``/approve`` (close as acceptable / actioned), ``/reject [reason]``,
    ``/rerun`` (submissions: re-inspect and re-score), ``/close [reason]``
  - sidebar labels: adding ``approve`` or ``reject`` does the same as
    the matching command (the trigger label is removed after acting)

Security: only author_association OWNER / MEMBER / COLLABORATOR (comment
commands) or a user with write/admin repo permission (label triggers —
GitHub only lets those users label anyway, verified via the API) may
trigger an action. Anyone else's command gets one polite refusal
comment per issue per user and changes nothing. The bot's own comments
never trigger.

Catalog changes (approve a submission, remove/adjust/claim a listing)
are written to data/projects.json here; the workflow then commits,
builds and deploys, and runs the ``finalize`` phase, which posts the
outcome comment and closes the issue — the same two-phase pattern as
the submission pipeline, so a profile link is never posted before it
is live. Actions with no catalog change comment and close immediately.

Idempotency: approving an already-listed submission comments "already
published" and closes without a duplicate catalog entry; commands on
closed issues are refused politely; double-approve cannot duplicate
(dedupe by slug/website in add_project_to_catalog).
"""
import argparse
import datetime
import json
import os
import re
import sys

from ..submission.normalizer import find_duplicate
from ..submission.parser import parse_categories, parse_issue_body
from ..submission.validator import validate_submission
from .ops_issue import ADJUSTABLE, find_listing, request_type
from .process_issue import (
    CONTACT_EMAIL, DIRECTORY_URL, GitHubClient, _is_submission_issue,
    _issue_labels, _write_outcome, add_project_to_catalog,
    build_published_comment, load_catalog, parse_and_normalize,
    profile_url, run_inspection, run_pipeline, submission_to_project,
)

RULES_URL = DIRECTORY_URL + "rules/"
PRIVILEGED = {"OWNER", "MEMBER", "COLLABORATOR"}
TRIGGER_LABELS = {"approve": "approve", "reject": "reject"}
COMMAND_RE = re.compile(
    r"^/(approve|reject|rerun|close)\b[ \t]*(.*)$", re.MULTILINE)
SCORE_RE = re.compile(r"scored \*\*(\d+(?:\.\d+)?)/100\*\*")
KNOWN_PRICING = ("free", "freemium", "paid", "open-source-free")


def parse_command(body):
    """(command, argument) from a comment body, or (None, '')."""
    match = COMMAND_RE.search(body or "")
    if not match:
        return None, ""
    return match.group(1), match.group(2).strip()


def ensure_trigger_labels(client):
    """Create the approve/reject 'button' labels if they don't exist."""
    if not hasattr(client, "create_label"):
        return
    for name, color, description in (
            ("approve", "0e8a16",
             "Owner action: close as acceptable / actioned"),
            ("reject", "b60205",
             "Owner action: close as rejected / declined")):
        try:
            client.create_label(name, color, description)
        except Exception:  # noqa: BLE001 - label setup must not block
            pass


def _is_bot(user):
    user = user or {}
    return (user.get("type") == "Bot"
            or (user.get("login") or "").endswith("[bot]"))


def _refuse(client, issue_number, login, command):
    """One polite refusal per issue per user; no state change."""
    marker = f"<!-- owner-action-refusal:{login} -->"
    if hasattr(client, "list_comments"):
        try:
            for comment in client.list_comments(issue_number) or []:
                if marker in (comment.get("body") or ""):
                    return {"outcome": "refused_repeat",
                            "issue_number": issue_number}
        except Exception:  # noqa: BLE001 - still refuse, just comment
            pass
    client.comment_issue(issue_number, (
        f"Thanks @{login} — `/{command}` is an owner action, so only "
        "the repo owner / collaborators can use it, and nothing has "
        "changed. If you have evidence or a correction, add it in a "
        f"comment and the owner will see it. Rules: "
        f"{RULES_URL}#manual-review\n\n{marker}"))
    return {"outcome": "refused", "issue_number": issue_number}


def _save_catalog(data_path, catalog):
    with open(data_path, "w", encoding="utf-8") as fh:
        json.dump(catalog, fh, indent=2)
        fh.write("\n")


def _finish(client, issue_number, comment, add=(), remove=(),
            catalog_changed=False, slug=None, name=None, score=None):
    """Apply labels; close now, or defer comment+close to finalize.

    With a catalog change the workflow must commit/build/deploy first,
    so the outcome comment and close happen in finalize_owner_action.
    """
    if add:
        client.add_labels(issue_number, list(add))
    for label in remove:
        client.remove_label(issue_number, label)
    outcome = {"outcome": "catalog_changed" if catalog_changed else "done",
               "issue_number": issue_number,
               "catalog_changed": bool(catalog_changed),
               "slug": slug, "name": name, "score": score,
               "final_comment": comment}
    if not catalog_changed:
        client.comment_issue(issue_number, comment)
        client.close_issue(issue_number)
    return outcome


def _score_from_comments(client, issue_number):
    """Latest inspection score already posted on the issue, or None."""
    if not hasattr(client, "list_comments"):
        return None
    try:
        comments = client.list_comments(issue_number) or []
    except Exception:  # noqa: BLE001
        return None
    score = None
    for comment in comments:
        for match in SCORE_RE.finditer(comment.get("body") or ""):
            score = float(match.group(1))
    return score


# ---------------------------------------------------------------------------
# Submissions
# ---------------------------------------------------------------------------

def _approve_submission(issue, data_path, client, inspect_fn, today):
    number = issue["number"]
    submission = parse_and_normalize(issue.get("body") or "")
    valid, errors = validate_submission(submission)
    if not valid:
        client.comment_issue(number, (
            "## ⚠️ Cannot approve yet\n\n"
            "This submission does not pass validation, so it was not "
            "added to the directory:\n\n"
            + "\n".join(f"- {err}" for err in errors)
            + "\n\nFix the submission (edit the issue), then "
            "`/rerun` or `/approve` again."))
        return {"outcome": "invalid", "issue_number": number,
                "errors": errors}
    catalog = load_catalog(data_path)
    duplicate = find_duplicate(submission, catalog.get("projects", []))
    if duplicate:
        return _finish(
            client, number,
            "## ℹ️ Already published\n\n"
            f"**{duplicate.get('name', submission['name'])}** is "
            f"already in the directory ({profile_url(duplicate['slug'])}), "
            "so no duplicate entry was added. Closing as acceptable.",
            add=["published"], remove=["needs-review", "queued"],
            slug=duplicate.get("slug"), name=duplicate.get("name"))
    score = _score_from_comments(client, number)
    https_verified = submission["website"].lower().startswith("https://")
    if score is None:
        _http, _browser, _doc, score_result = inspect_fn(submission)
        score = score_result["score"]
        https_verified = bool((_http or {}).get("https_ok"))
    score_result = {"score": score, "decision": "manual_review"}
    project, _ = submission_to_project(
        submission, score_result, today=today,
        https_verified=https_verified)
    added, existing = add_project_to_catalog(data_path, project)
    if not added:  # raced; already listed
        return _finish(
            client, number,
            "## ℹ️ Already published\n\n"
            f"**{existing.get('name', project['name'])}** is already "
            f"in the directory ({profile_url(existing['slug'])}), so "
            "no duplicate entry was added. Closing as acceptable.",
            add=["published"], remove=["needs-review", "queued"],
            slug=existing.get("slug"), name=existing.get("name"))
    comment = build_published_comment(project, score_result).replace(
        "## 🎉 Published!",
        "## ✅ Closed as acceptable — published!\n\n"
        "The owner approved this submission from manual review.", 1)
    return _finish(
        client, number, comment,
        add=["passed", "published"], remove=["needs-review", "queued"],
        catalog_changed=True, slug=project["slug"], name=project["name"],
        score=score)


def _reject_submission(issue, client, reason):
    number = issue["number"]
    return _finish(
        client, number,
        "## ❌ Closed as rejected\n\n"
        "The owner reviewed this submission and declined it"
        + (f": {reason}" if reason else ".")
        + "\n\nIt has not been added to the directory. Fix the issue "
        "and submit a new one if the project changes — a new "
        "submission goes through the same inspection and scoring. "
        f"Rules: {RULES_URL} · Questions: {CONTACT_EMAIL}",
        add=["failed"], remove=["needs-review", "queued", "inspecting"])


def _rerun_submission(issue, data_path, client, inspect_fn, today):
    number = issue["number"]
    client.comment_issue(number, (
        "## 🔁 Re-inspection requested\n\n"
        "The owner asked for a fresh inspection and score on the "
        "current submission. Results below."))
    client.remove_label(number, "needs-review")
    result = run_pipeline(number, issue.get("body") or "", data_path,
                          client, inspect_fn=inspect_fn, today=today,
                          announce=False)
    if result.get("outcome") == "publish":
        # Catalog already updated by the pipeline; workflow commits,
        # deploys, then finalize posts the live link and closes.
        result["catalog_changed"] = True
        result["final_comment"] = None  # finalize builds it
    return result


# ---------------------------------------------------------------------------
# Operations issues
# ---------------------------------------------------------------------------

def _approve_ops(issue, kind, argument, data_path, client, today):
    number = issue["number"]
    data = parse_issue_body(issue.get("body") or "")
    catalog = load_catalog(data_path)
    listing = find_listing(catalog, data.get("listing"))
    if kind == "question":
        return _finish(client, number,
                       "## ✅ Closed as actioned\n\n"
                       "The owner has picked this up. Thanks for "
                       "writing in.",
                       remove=["needs-review"])
    if not listing:
        return _finish(
            client, number,
            "## ℹ️ Listing not found\n\n"
            f"No directory listing matches \"{data.get('listing')}\", "
            "so there is nothing to change. Closing — reopen or file "
            "a new request if the listing exists under another name.",
            remove=["needs-review"])
    slug, name = listing["slug"], listing["name"]
    projects = catalog.get("projects", [])

    if kind == "removal" or (kind == "report"
                             and argument.lower().startswith("remove")):
        catalog["projects"] = [p for p in projects
                               if p.get("slug") != slug]
        _save_catalog(data_path, catalog)
        what = ("Removal approved" if kind == "removal"
                else "Report actioned — listing removed")
        return _finish(
            client, number,
            f"## ✅ Closed as actioned — listing removed\n\n"
            f"{what}: **{name}** has been removed from the directory "
            f"and its profile page ({profile_url(slug)}) will stop "
            "resolving once the site rebuilds.",
            remove=["needs-review"], catalog_changed=True,
            slug=slug, name=name)

    if kind == "report":
        return _finish(
            client, number,
            "## ✅ Closed as actioned\n\n"
            f"The owner reviewed the report on **{name}** "
            f"({profile_url(slug)}) and marked it actioned. The "
            "listing stays live. (To remove a listing from a report, "
            "the owner can comment `/approve remove`.)",
            remove=["needs-review"], slug=slug, name=name)

    if kind == "claim":
        applied, skipped = [], []
        contact = (data.get("contact") or "").strip()
        behalf = (data.get("agent_on_behalf_of") or "").strip()
        handle_match = re.search(r"@([A-Za-z0-9][A-Za-z0-9-]*)", contact)
        new_creator = behalf or (handle_match.group(1)
                                 if handle_match else "")
        if new_creator and new_creator != listing.get("creator"):
            listing["creator"] = new_creator
            applied.append(f"creator → {new_creator}")
        if handle_match:
            listing["submitted_by_handle"] = handle_match.group(1)
            applied.append(f"contact handle → @{handle_match.group(1)}")
        if "@" in contact and not handle_match:
            # An email is never stored/published: this repo is public.
            skipped.append("contact email (not published — the repo "
                           "is public; use a GitHub handle to show a "
                           "contact on the listing)")
        if not applied:
            skipped.append("creator/contact (nothing parseable in the "
                           "claim — edit the catalog manually if a "
                           "specific name should show)")
        listing["last_verified"] = today
        _save_catalog(data_path, catalog)
        lines = [f"## ✅ Closed as actioned — claim approved", "",
                 f"**{name}** ({profile_url(slug)}) is now claimed."]
        if applied:
            lines += ["", "Applied:"] + [f"- {item}" for item in applied]
        if skipped:
            lines += ["", "Needs a manual edit:"] + \
                     [f"- {item}" for item in skipped]
        return _finish(client, number, "\n".join(lines),
                       remove=["needs-review"], catalog_changed=True,
                       slug=slug, name=name)

    if kind == "adjustment":
        applied, skipped = [], []
        for field, key, label in ADJUSTABLE:
            new_value = (data.get(field) or "").strip()
            if not new_value:
                continue
            if key == "category":
                categories = parse_categories(new_value)
                if categories:
                    listing["category"] = categories
                    applied.append(f"{label} → {', '.join(categories)}")
                else:
                    skipped.append(f"{label}: could not parse "
                                   f"\"{new_value}\"")
            elif key == "pricing":
                pricing = new_value.lower()
                if pricing in KNOWN_PRICING:
                    listing["pricing"] = pricing
                    applied.append(f"{label} → {pricing}")
                else:
                    skipped.append(f"{label}: unknown value "
                                   f"\"{new_value}\" (expected one of "
                                   f"{', '.join(KNOWN_PRICING)})")
            elif key.endswith("_url"):
                if re.match(r"https://\S+$", new_value):
                    listing[key] = new_value.rstrip("/")
                    applied.append(f"{label} → {new_value}")
                else:
                    skipped.append(f"{label}: not an https URL "
                                   f"(\"{new_value}\")")
            else:  # description
                if len(new_value) >= 40:
                    listing[key] = new_value
                    applied.append(f"{label} updated")
                else:
                    skipped.append(f"{label}: under 40 characters, "
                                   "too thin to publish")
        if applied:
            listing["last_verified"] = today
            _save_catalog(data_path, catalog)
        lines = ["## ✅ Closed as actioned — adjustment approved", "",
                 f"Listing: **{name}** ({profile_url(slug)})"]
        if applied:
            lines += ["", "Applied:"] + [f"- {item}" for item in applied]
        if skipped:
            lines += ["", "Needs a manual edit:"] + \
                     [f"- {item}" for item in skipped]
        if not applied and not skipped:
            lines += ["", "No specific new values were in the request, "
                      "so nothing was changed automatically — the "
                      "owner has the summary on this issue."]
        return _finish(client, number, "\n".join(lines),
                       remove=["needs-review"],
                       catalog_changed=bool(applied),
                       slug=slug, name=name)

    return {"outcome": "unsupported", "issue_number": number}


def _reject_ops(issue, kind, client, reason):
    number = issue["number"]
    return _finish(
        client, number,
        "## ❌ Closed as declined\n\n"
        f"The owner reviewed this {kind} request and declined it"
        + (f": {reason}" if reason else ".")
        + f"\n\nNothing was changed. Rules: {RULES_URL} · "
        f"Questions: {CONTACT_EMAIL}",
        add=["declined"], remove=["needs-review"])


# ---------------------------------------------------------------------------
# Event handling
# ---------------------------------------------------------------------------

def _authorized_comment(comment):
    return (comment.get("author_association") or "") in PRIVILEGED


def _authorized_labeler(client, login):
    if not login or not hasattr(client, "get_collaborator_permission"):
        return False
    try:
        return client.get_collaborator_permission(login) in (
            "admin", "write")
    except Exception:  # noqa: BLE001 - unverifiable means no action
        return False


def handle_event(event, data_path, client, inspect_fn=None, today=None):
    """Handle one issue_comment / issues-labeled webhook payload."""
    inspect_fn = inspect_fn or run_inspection
    today = today or datetime.date.today().isoformat()
    event = event or {}
    issue = event.get("issue") or {}
    number = issue.get("number")
    if not number:
        return {"outcome": "no_issue"}
    ensure_trigger_labels(client)

    command, argument, login, authorized = None, "", None, False
    if event.get("comment") is not None:
        comment = event["comment"]
        if _is_bot(comment.get("user")):
            return {"outcome": "ignored_bot", "issue_number": number}
        command, argument = parse_command(comment.get("body"))
        if not command:
            return {"outcome": "no_command", "issue_number": number}
        login = (comment.get("user") or {}).get("login")
        authorized = _authorized_comment(comment)
    elif event.get("label") is not None:
        label = (event["label"] or {}).get("name") or ""
        if label not in TRIGGER_LABELS:
            return {"outcome": "ignored_label", "issue_number": number}
        command = TRIGGER_LABELS[label]
        sender = event.get("sender") or {}
        if _is_bot(sender):
            client.remove_label(number, label)
            return {"outcome": "ignored_bot", "issue_number": number}
        login = sender.get("login")
        authorized = _authorized_labeler(client, login)
        # The 'button' resets itself whatever happens next.
        client.remove_label(number, label)
    else:
        return {"outcome": "unsupported_event", "issue_number": number}

    if not authorized:
        return _refuse(client, number, login or "there", command)

    # Fresh issue state (labels/body may have moved since the event).
    if hasattr(client, "get_issue"):
        try:
            fresh = client.get_issue(number)
            if fresh:
                issue = {**issue, **fresh}
        except Exception:  # noqa: BLE001 - fall back to event payload
            pass
    if issue.get("state") == "closed":
        client.comment_issue(number, (
            f"`/{command}` noted, but this issue is already closed, "
            "so nothing was changed. Reopen it first if it still "
            "needs an owner decision."))
        return {"outcome": "already_closed", "issue_number": number}

    kind = request_type(issue)
    is_submission = kind is None and _is_submission_issue(issue)
    if command == "close":
        return _finish(
            client, number,
            "## 🔒 Closed by owner\n\n"
            + (argument or "Closed without action."),
            remove=["needs-review", "queued"])
    if command == "rerun":
        if not is_submission:
            client.comment_issue(number, (
                "`/rerun` only applies to submissions — this is a "
                f"{kind or 'non-submission'} issue, so nothing was "
                "changed."))
            return {"outcome": "unsupported", "issue_number": number}
        return _rerun_submission(issue, data_path, client, inspect_fn,
                                 today)
    if command == "approve":
        if is_submission:
            return _approve_submission(issue, data_path, client,
                                       inspect_fn, today)
        if kind:
            return _approve_ops(issue, kind, argument, data_path,
                                client, today)
    if command == "reject":
        if is_submission:
            return _reject_submission(issue, client, argument)
        if kind:
            return _reject_ops(issue, kind, client, argument)
    client.comment_issue(number, (
        f"`/{command}` does not apply to this issue type, so nothing "
        "was changed."))
    return {"outcome": "unsupported", "issue_number": number}


def finalize_owner_action(issue_number, outcome_path, client):
    """After commit/build/deploy: post the outcome comment and close."""
    with open(outcome_path, encoding="utf-8") as fh:
        outcome = json.load(fh)
    if not outcome.get("catalog_changed"):
        raise ValueError("finalize needs a catalog_changed outcome, "
                         f"got {outcome.get('outcome')!r}")
    comment = outcome.get("final_comment")
    if not comment:  # /rerun publish path
        project = {"name": outcome.get("name") or "Project",
                   "slug": outcome.get("slug") or ""}
        score_result = {"score": outcome.get("score") or 0,
                        "decision": outcome.get("decision")
                        or "auto_approve"}
        comment = build_published_comment(project, score_result)
        client.add_labels(issue_number, ["published"])
        client.remove_label(issue_number, "queued")
        client.remove_label(issue_number, "needs-review")
    client.comment_issue(issue_number, comment)
    client.close_issue(issue_number)
    return {"outcome": "finalized", "issue_number": issue_number,
            "slug": outcome.get("slug")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["process", "finalize"],
                        default="process")
    parser.add_argument("--event-path", default=os.environ.get(
        "GITHUB_EVENT_PATH", ""))
    parser.add_argument("--issue-number", type=int, default=None)
    parser.add_argument("--data-path", default="data/projects.json")
    parser.add_argument("--outcome-path",
                        default="owner_action_outcome.json")
    parser.add_argument("--repo", default=os.environ.get(
        "GITHUB_REPOSITORY", "unaveragetech/open-project-directory"))
    args = parser.parse_args(argv)
    client = GitHubClient(os.environ.get("GITHUB_TOKEN", ""),
                          repo=args.repo)
    if args.phase == "finalize":
        result = finalize_owner_action(args.issue_number,
                                       args.outcome_path, client)
        print(json.dumps(result, indent=2))
        return 0
    with open(args.event_path, encoding="utf-8") as fh:
        event = json.load(fh)
    result = handle_event(event, args.data_path, client)
    _write_outcome(result, args.outcome_path)
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as fh:
            fh.write("catalog_changed="
                     f"{str(bool(result.get('catalog_changed'))).lower()}\n")
            fh.write(f"issue_number={result.get('issue_number', '')}\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
