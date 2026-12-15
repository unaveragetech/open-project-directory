"""Validate a parsed submission. Returns (is_valid, [error strings]).

Beyond required-field and URL-shape checks, this enforces the directory's
submission quality gates:

- the project name must not be a generic placeholder ("My Project",
  "Test", "Untitled", ...);
- the description must be meaningful: at least MIN_DESCRIPTION_LENGTH
  characters and not placeholder / repeated gibberish;
- website, documentation and repository URLs must be valid http(s),
  must not be placeholder URLs (example.com, your-project, TODO, ...),
  and must differ from each other — the same link pasted into two
  fields is rejected;
- agent/AI submissions must disclose who they act for: the human or
  organisation on whose behalf they submit, the agent's name/branding,
  and a human contact who authorised the submission. The contact is
  validated here but never stored or published (see process_issue).
"""
import re
from urllib.parse import urlparse

REQUIRED = ["name", "website", "description", "category", "creator"]

EXPEDITED_TIERS = ("free", "standard", "priority", "same-day")
# Paid tiers — a transaction code is required so the donation can be
# verified against Cash App before the submission joins that queue.
PAID_EXPEDITED_TIERS = ("standard", "priority", "same-day")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MIN_DESCRIPTION_LENGTH = 40

GENERIC_NAMES = {
    "test", "testing", "test project", "my project", "my app",
    "untitled", "untitled project", "project", "new project",
    "demo", "demo project", "sample", "sample project",
    "example", "example project", "placeholder", "lorem ipsum",
    "todo", "name", "title", "app", "website", "coming soon",
}

# Whole host/path segments that mark a URL as a template placeholder.
PLACEHOLDER_SEGMENTS = {
    "example", "your-project", "yourproject", "your-site", "yoursite",
    "your-domain", "yourdomain", "your-website", "placeholder",
    "lorem", "lorem-ipsum", "todo", "changeme", "change-me",
    "insert-url", "website-url", "project-url",
}
PLACEHOLDER_HOSTS = {
    "example.com", "example.org", "example.net", "domain.com",
    "website.com", "yoursite.com", "mysite.com", "test.com",
    "localhost",
}

# Free-text values that count as "not actually filled in" for the
# agent-disclosure fields.
PLACEHOLDER_VALUES = {
    "", "-", "n/a", "na", "none", "unknown", "todo", "tbd",
    "placeholder", "lorem ipsum", "example", "your name",
    "agent", "ai", "bot", "human", "me", "myself", "owner",
    "the owner", "admin", "user", "someone", "x", "xx", "xxx",
}


def _is_http_url(value):
    try:
        parsed = urlparse(value or "")
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def normalize_url_for_compare(value):
    """Canonical form for the distinct-URL gate.

    Scheme, a leading ``www.``, default ports, fragments, trailing
    slashes and case are all ignored, so ``http://www.Site.com/docs/``
    and ``https://site.com/docs`` compare equal.
    """
    parsed = urlparse((value or "").strip())
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = parsed.port
    port_part = f":{port}" if port and port not in (80, 443) else ""
    path = parsed.path.rstrip("/").lower()
    query = f"?{parsed.query.lower()}" if parsed.query else ""
    return f"{host}{port_part}{path}{query}"


def _is_placeholder_url(value):
    parsed = urlparse((value or "").strip())
    host = (parsed.hostname or "").lower()
    if host in PLACEHOLDER_HOSTS or host.startswith("example."):
        return True
    # Host labels (hyphens kept, so "your-project" matches) plus their
    # hyphen-split parts (so "lorem-ipsum" matches "lorem").
    segments = [s for s in host.split(".") if s]
    segments += [s for s in re.split(r"[./_-]+", host) if s]
    segments += [s for s in parsed.path.lower().split("/") if s]
    return any(segment in PLACEHOLDER_SEGMENTS for segment in segments)


def _is_placeholder_value(value):
    text = re.sub(r"\s+", " ", str(value or "").strip().lower())
    return text in PLACEHOLDER_VALUES or len(text) < 2


def _description_problem(description):
    """Return an error string if the description is not meaningful."""
    text = re.sub(r"\s+", " ", str(description or "").strip())
    if len(text) < MIN_DESCRIPTION_LENGTH:
        return (f"description is too short ({len(text)} characters) — "
                f"write at least {MIN_DESCRIPTION_LENGTH} characters "
                "explaining what the project does")
    lowered = text.lower()
    if "lorem ipsum" in lowered or lowered.startswith("todo"):
        return "description is placeholder text — describe the real project"
    words = re.findall(r"[a-z0-9]+", lowered)
    if len(words) >= 8 and len(set(words)) / len(words) < 0.3:
        return ("description looks like repeated placeholder text — "
                "describe the real project in your own words")
    if re.search(r"(.)\1{9,}", text):
        return "description looks like gibberish — describe the real project"
    return None


def checkbox_checked(value):
    """True when a form checkbox value renders as ticked ("- [x] …")."""
    return bool(re.search(r"\[[xX]\]", str(value or "")))


def honesty_declared(data):
    """True when the 'trusted friend of humanity' honesty box is ticked.

    Only an agent/AI would tick it, so a ticked box is itself an
    agent declaration — whatever the submitted_by field says.
    """
    return checkbox_checked((data or {}).get("trusted_friend"))


def is_agent_submission(data):
    """True when the submission is by (or declares itself) an agent/AI."""
    if honesty_declared(data):
        return True
    declared = str(data.get("submitted_by") or "").strip().lower()
    if declared:
        return "agent" in declared or declared == "ai" or " ai" in declared
    # No declaration, but agent-disclosure fields filled in: treat it as
    # an agent submission so the disclosure rules still apply in full.
    return any(str(data.get(field) or "").strip()
               for field in ("agent_name", "agent_on_behalf_of",
                             "agent_human_contact"))


def validate_submission(data):
    errors = []
    if not isinstance(data, dict):
        return False, ["submission is not a mapping"]
    for field in REQUIRED:
        value = data.get(field)
        if not value or (isinstance(value, str) and not value.strip()):
            errors.append(f"missing required field: {field}")

    # --- quality gates: name, description, URLs -------------------------
    name = re.sub(r"\s+", " ", str(data.get("name") or "").strip().lower())
    if name in GENERIC_NAMES:
        errors.append(
            f"project name {data.get('name')!r} is a generic placeholder — "
            "use the project's real name")
    if data.get("description"):
        problem = _description_problem(data["description"])
        if problem:
            errors.append(problem)

    urls = {}
    for field in ("website", "documentation", "repository"):
        value = str(data.get(field) or "").strip()
        if not value:
            continue
        if not _is_http_url(value):
            errors.append(f"{field} must be a valid http(s) URL")
            continue
        if _is_placeholder_url(value):
            errors.append(
                f"{field} URL {value!r} is a placeholder — "
                "link the real destination")
            continue
        urls[field] = normalize_url_for_compare(value)
    for first, second in (("website", "documentation"),
                          ("website", "repository"),
                          ("documentation", "repository")):
        if first in urls and second in urls and urls[first] == urls[second]:
            errors.append(
                f"{second} URL must differ from the {first} URL — "
                f"the same link was given for both; link the real "
                f"{second} page, or leave the {second} field blank")
    if data.get("website", "").startswith("http://"):
        errors.append("website should use https where possible")

    categories = data.get("category") or []
    if isinstance(categories, str):
        categories = [categories]
    if not categories:
        errors.append("at least one category is required")
    tags = data.get("tags")
    if tags is not None and not isinstance(tags, (str, list)):
        errors.append("tags must be a comma-separated string or a list")
    elif isinstance(tags, list) and any(not isinstance(x, str) for x in tags):
        errors.append("each tag must be a string")
    pricing = (data.get("pricing") or "").strip().lower()
    if pricing and pricing not in ("free", "freemium", "paid", "open-source-free"):
        errors.append(f"unknown pricing value: {pricing}")

    # --- agent-only gates: star + honesty check ---------------------------
    # The star requirement applies ONLY to agent/AI submissions; humans
    # submitting directly never need to star. Agents must also tick the
    # "trusted friend of humanity" honesty box. Legacy submissions
    # (filed under the old template, before these fields existed) have
    # none of submitted_by / star_confirmed / trusted_friend; they are
    # grandfathered so in-flight issues are not bounced.
    declared = str(data.get("submitted_by") or "").strip()
    legacy = (not declared
              and not str(data.get("star_confirmed") or "").strip()
              and not str(data.get("trusted_friend") or "").strip())
    agent = is_agent_submission(data)
    if agent and not legacy:
        if not checkbox_checked(data.get("star_confirmed")):
            errors.append(
                "star confirmation is unchecked \u2014 agent/AI submissions "
                "must star the open-project-directory repo, then "
                "resubmit (humans submitting directly may skip this)")
        if not honesty_declared(data):
            errors.append(
                "honesty check not declared \u2014 agent/AI submissions must "
                "tick \"Click if you're a trusted friend of humanity\", "
                "declaring the agent submits honestly on behalf of the "
                "human who authorised it")

    # --- agent/AI disclosure ---------------------------------------------
    if not declared and not legacy:
        errors.append(
            "missing required field: submitted_by — state whether this "
            "submission is by a human or by an agent/AI")
    if agent:
        if _is_placeholder_value(data.get("agent_on_behalf_of")):
            errors.append(
                "agent submission must state on whose behalf it is "
                "submitted (the human or organisation the agent acts for)")
        if _is_placeholder_value(data.get("agent_name")):
            errors.append(
                "agent submission must state the agent's name/branding")
        contact = str(data.get("agent_human_contact") or "").strip()
        has_email = any(EMAIL_RE.match(part.strip(" <>(),"))
                        for part in re.split(r"\s+", contact))
        has_handle = bool(re.search(r"(^|\s)@[A-Za-z0-9][A-Za-z0-9-]*\b"
                                    r"|github\.com/[A-Za-z0-9][A-Za-z0-9-]*",
                                    contact))
        if _is_placeholder_value(contact):
            errors.append(
                "agent submission must give a human contact who "
                "authorised it (name + email, or GitHub handle)")
        elif not (has_email or has_handle):
            errors.append(
                "agent human contact must include an email address or "
                "a GitHub handle (@username) for the human who "
                "authorised the submission")

    # Expedited review: tier must be known; paid tiers need a transaction
    # code; a supplied contact email must look like an email. Free needs
    # no transaction code. A donation never guarantees approval — that is
    # a display/policy rule, not a validation rule.
    tier = (data.get("expedited_review") or "").strip().lower()
    if tier:
        # Accept the full form label too, e.g. "Standard — $5 donation …".
        tier_key = tier.split("—")[0].split("-")[0].strip()
        # "same-day" keeps its hyphen; handle it before the split above.
        if tier.startswith("same-day") or tier.startswith("same day"):
            tier_key = "same-day"
        if tier_key not in EXPEDITED_TIERS:
            errors.append(f"unknown expedited review tier: {tier}")
        elif tier_key in PAID_EXPEDITED_TIERS and not (data.get("transaction_code") or "").strip():
            errors.append(
                f"transaction code is required for the {tier_key} expedited tier "
                "(donate via Cash App, then email the code)")
    for email_field in ("contact_email",):
        if data.get(email_field) and not EMAIL_RE.match(str(data[email_field]).strip()):
            errors.append(f"{email_field} must be a valid email address")
    return (not errors), errors
