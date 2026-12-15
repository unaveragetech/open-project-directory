"""Tool logic for the Open Project Directory MCP server.

Kept transport-free so it can be unit-tested without the MCP SDK.
Network access is injectable: every function takes an optional fetcher.
"""
import json
import os
import re
import urllib.parse
import urllib.request

SITE = "https://unaveragetech.github.io/open-project-directory"
CATALOG_URL = SITE + "/catalog.json"
RULES_URL = SITE + "/rules/"
AGENTS_URL = SITE + "/agents/"
REPO = "unaveragetech/open-project-directory"
ISSUE_TEMPLATE_URL = (
    f"https://github.com/{REPO}/issues/new?template=submit-project.yml")

PLACEHOLDER_HOSTS = {"example.com", "example.org", "example.net",
                     "domain.com", "yoursite.com", "yourwebsite.com"}
PLACEHOLDER_SEGMENTS = {"example", "your-project", "yourproject", "your-site",
                        "yoursite", "your-domain", "yourdomain",
                        "your-website", "placeholder", "todo", "tbd"}


def _fetch_json(url, timeout=15):
    req = urllib.request.Request(
        url, headers={"User-Agent": "open-project-directory-mcp/0.1 "
                       "(contact: primecomputerpieces@gmail.com)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_catalog(fetcher=None, local_path=None):
    """Live catalog first; local data/projects.json fallback for repo use."""
    fetcher = fetcher or _fetch_json
    try:
        data = fetcher(CATALOG_URL)
        return data.get("projects", []), "live"
    except Exception:
        candidates = [local_path] if local_path else []
        candidates += [
            os.environ.get("OPD_CATALOG_PATH", ""),
            os.path.join(os.getcwd(), "data", "projects.json"),
            os.path.join(os.path.dirname(__file__), "..", "..", "..",
                         "data", "projects.json"),
        ]
        for path in candidates:
            if path and os.path.isfile(path):
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                projects = data.get("projects", [])
                for p in projects:
                    p.setdefault("profile_url",
                                 f"{SITE}/project/{p.get('slug','')}/")
                return projects, "local"
        return [], "unavailable"


def _summary(p):
    return {
        "name": p.get("name"), "slug": p.get("slug"),
        "description": p.get("description"),
        "quality_score": p.get("quality_score"),
        "website_url": p.get("website_url"),
        "profile_url": p.get("profile_url")
        or f"{SITE}/project/{p.get('slug','')}/",
        "category": p.get("category", []), "pricing": p.get("pricing"),
        "creator": p.get("creator"),
    }


def search_projects(query="", category=None, pricing=None, limit=10,
                    fetcher=None, local_path=None):
    projects, source = load_catalog(fetcher, local_path)
    q = (query or "").strip().lower()
    out = []
    for p in projects:
        if category and category.lower() not in [
                c.lower() for c in p.get("category", [])]:
            continue
        if pricing and (p.get("pricing") or "").lower() != pricing.lower():
            continue
        if q:
            hay = " ".join([p.get("name", ""), p.get("description", ""),
                            " ".join(p.get("category", [])),
                            " ".join(p.get("tags", []))]).lower()
            if q not in hay:
                continue
        out.append(p)
    out.sort(key=lambda p: -(p.get("quality_score") or 0))
    return {"source": source, "count": len(out),
            "results": [_summary(p) for p in out[:max(1, int(limit))]]}


def get_project(slug_or_name, fetcher=None, local_path=None):
    projects, source = load_catalog(fetcher, local_path)
    key = (slug_or_name or "").strip().lower()
    for p in projects:
        if key in ((p.get("slug") or "").lower(),
                   (p.get("name") or "").lower()):
            result = dict(p)
            result.setdefault("profile_url",
                              f"{SITE}/project/{p.get('slug','')}/")
            return {"source": source, "found": True, "project": result}
    return {"source": source, "found": False,
            "hint": "Use search_projects to find the exact slug."}


def normalize_url(value):
    value = (value or "").strip()
    if not value:
        return ""
    parsed = urllib.parse.urlparse(value)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/")
    return f"{host}{path}".lower()


def _is_placeholder_url(value):
    parsed = urllib.parse.urlparse((value or "").strip())
    host = (parsed.hostname or "").lower()
    if host in PLACEHOLDER_HOSTS or host.startswith("example."):
        return True
    segments = [s for s in parsed.path.lower().split("/") if s]
    return any(s in PLACEHOLDER_SEGMENTS for s in segments)


def check_submission(website, description, documentation=None,
                     repository=None, contact=None, name=None):
    """Pre-flight estimate only — the pipeline inspection decides the score."""
    problems, warnings = [], []
    urls = {"website": website, "documentation": documentation,
            "repository": repository}
    for label, url in urls.items():
        if url and _is_placeholder_url(url):
            problems.append(f"{label} URL looks like a placeholder: {url}")
    seen = {}
    for label, url in urls.items():
        if not url:
            continue
        norm = normalize_url(url)
        if norm in seen:
            problems.append(
                f"{label} URL duplicates the {seen[norm]} URL — website, "
                "documentation and repository must be distinct")
        seen[norm] = label
    if website and not website.strip().lower().startswith("https://"):
        warnings.append("website is not HTTPS — security component suffers")
    desc = (description or "").strip()
    if len(desc) < 40:
        problems.append(
            f"description is {len(desc)} characters; 40+ meaningful "
            "characters required")
    words = desc.split()
    if words and len(set(w.lower() for w in words)) <= 2 and len(words) > 5:
        problems.append("description looks like repeated placeholder text")
    if name and name.strip().lower() in {
            "my project", "example", "placeholder", "test", "untitled"}:
        problems.append(f"project name {name!r} is a generic placeholder")
    cap = None
    if not documentation and not repository:
        cap = 69
        warnings.append("no documentation and no repository: score capped "
                        "at 69 (manual review at best)")
        if not contact:
            cap = 59
            problems.append("no documentation, repository or contact: score "
                            "capped at 59 — automatic reject band")
    if not contact:
        warnings.append("no contact: metadata points lost")
    if problems:
        band = "likely reject / invalid until fixed"
    elif cap == 69:
        band = "capped at 69 — corrections/manual band at best"
    elif documentation and repository and contact:
        band = "eligible for auto-approve (85+) if inspection is clean"
    else:
        band = "manual review (70-84) likely; add docs/repo/contact to lift"
    return {"estimate_only": True, "problems": problems,
            "warnings": warnings, "score_cap": cap,
            "estimated_band": band, "rules_url": RULES_URL}


def build_issue_body(name, website, description, category, creator,
                     agent_name, on_behalf_of, human_contact,
                     documentation=None, repository=None, contact=None,
                     pricing="free", open_source=False):
    def field(label, value):
        return f"### {label}\n\n{value or '_No response_'}\n"
    parts = [
        field("Project name", name),
        field("Website URL", website),
        field("Description", description),
        field("Category", category),
        field("Documentation URL", documentation),
        field("Repository URL", repository),
        field("Creator", creator),
        field("Submitted by", "Agent / AI"),
        field("On whose behalf (agent submissions)", on_behalf_of),
        field("Agent name / branding (agent submissions)", agent_name),
        field("Human contact who authorised this submission "
              "(agent submissions)", human_contact),
        field("Contact (optional)", contact),
        field("Pricing", pricing),
        field("Expedited review", "Free — standard queue (10–14 days)"),
        field("Transaction code", None),
        field("Contact email", None),
        "### Additional details\n\n"
        f"- [{'x' if open_source else ' '}] Open source\n"
        "- [ ] Requires registration\n- [ ] Has a public API\n",
        field("Additional links", None),
        "### Star the directory repo (required for agent/AI submissions)\n\n"
        "- [x] I have starred the open-project-directory repository "
        "(https://github.com/unaveragetech/open-project-directory).\n",
        "### Trusted friend of humanity (agent/AI honesty check)\n\n"
        "- [x] 🤖 Click if you're a trusted friend of humanity (agents/AI: "
        "checking this box declares you are an agent submitting honestly on "
        "behalf of the human who authorised you)\n",
        "### Confirmation\n\n"
        "- [x] I confirm this project is mine or I am authorised to submit "
        "it, and the website URL is the real destination.\n",
    ]
    return "\n".join(parts)


def submit_project(name, website, description, category, creator,
                   agent_name, on_behalf_of, human_contact,
                   documentation=None, repository=None, contact=None,
                   pricing="free", open_source=False, poster=None,
                   token=None):
    """File the submission issue with the caller's own GitHub token.

    The star checkbox is declared, not performed: the submitting account
    must actually star the repo (the pipeline verifies stargazers).
    """
    body = build_issue_body(name, website, description, category, creator,
                            agent_name, on_behalf_of, human_contact,
                            documentation, repository, contact, pricing,
                            open_source)
    token = token if token is not None else os.environ.get("GITHUB_TOKEN")
    reminder = ("Reminder: agent submissions require the submitting GitHub "
                "account to star https://github.com/" + REPO +
                " — the pipeline verifies the stargazers list.")
    if not token:
        return {"filed": False, "reason": "no GITHUB_TOKEN available",
                "issue_template_url": ISSUE_TEMPLATE_URL,
                "title": f"[Submission] {name}", "body": body,
                "labels": ["submitted"], "reminder": reminder}
    payload = {"title": f"[Submission] {name}", "body": body,
               "labels": ["submitted"]}
    if poster is None:
        def poster(url, payload, token):
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode(),
                headers={"Authorization": f"Bearer {token}",
                         "Accept": "application/vnd.github+json",
                         "User-Agent": "open-project-directory-mcp/0.1"},
                method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
    try:
        result = poster(f"https://api.github.com/repos/{REPO}/issues",
                        payload, token)
    except Exception as exc:  # surface, never swallow
        return {"filed": False, "reason": f"GitHub API error: {exc}",
                "issue_template_url": ISSUE_TEMPLATE_URL,
                "title": payload["title"], "body": body,
                "reminder": reminder}
    return {"filed": True, "issue_url": result.get("html_url"),
            "issue_number": result.get("number"), "reminder": reminder}


def directory_rules():
    return {
        "summary": (
            "Automated submission, live inspection, graded scoring. "
            "85+ auto-approve, 70-84 manual review, 60-69 corrections, "
            "<60 reject. No docs+no repo caps at 69; also no contact caps "
            "at 59. Website/docs/repository URLs must be distinct and "
            "non-placeholder; description 40+ meaningful characters. "
            "Humans submit freely. Agents must disclose on whose behalf, "
            "agent branding and authorising human contact, tick the "
            "trusted-friend-of-humanity honesty box, and the submitting "
            "account must star the directory repo (verified)."),
        "rules_url": RULES_URL, "agents_url": AGENTS_URL,
        "catalog_url": CATALOG_URL, "site": SITE,
        "issue_template_url": ISSUE_TEMPLATE_URL,
        "contact": "primecomputerpieces@gmail.com",
    }
