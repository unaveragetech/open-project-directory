"""Static site generator: data/projects.json -> site/.

Outputs:
  site/index.html                  directory index (search + category filter)
  site/project/<slug>/index.html   project profile page
  site/go/<slug>/index.html        interstitial (countdown + Continue; see
                                   docs/ADSTERRA_COMPLIANCE.md)
  site/expedited-review/index.html expedited-review page (see
                                   config/expedited_review.yml — PROPOSED tiers)
  site/agents/index.html           For Agents page (raw HTTPS access + ad rule)
  site/rules/index.html            Submission Rules & Quality Criteria page
  site/catalog.json                full catalog as JSON, for agents and scripts
  site/static/                     copied CSS/JS
"""
import argparse
import hashlib
import json
import os
import shutil

try:
    import yaml
except ImportError:  # PyYAML is in requirements.txt; fall back to a tiny parser
    yaml = None

from .templates import get_environment
from ..advertising.placements import ADSTERRA_SMARTLINK_URL

DEFAULT_EXPEDITED = os.path.join(
    os.path.dirname(__file__), "..", "..", "config", "expedited_review.yml")
CASHAPP_URL = "https://cash.app/$slightlysigh"
CONTACT_EMAIL = "primecomputerpieces@gmail.com"
# General contact for the directory (shown in the site footer).
DIRECTORY_CONTACT_EMAIL = "primecomputerpieces@gmail.com"
DEFAULT_TIERS = [
    {"key": "free", "name": "Free", "donation_usd": 0,
     "wait_time": "10–14 days",
     "description": "Standard queue — no donation needed."},
    {"key": "standard", "name": "Standard", "donation_usd": 5,
     "wait_time": "3–5 days",
     "description": "Faster review than the free queue."},
    {"key": "priority", "name": "Priority", "donation_usd": 15,
     "wait_time": "24–48 hours",
     "description": "Reviewed ahead of Standard and Free submissions."},
    {"key": "same-day", "name": "Same-day", "donation_usd": 30,
     "wait_time": "Same day if submitted before 12pm ET, otherwise next day",
     "description": "Fastest review. Submit before 12pm ET for same-day review; later submissions are reviewed the next day."},
]


def load_expedited_review(config_path=DEFAULT_EXPEDITED):
    """Load expedited-review tiers; fall back to the built-in defaults."""
    if yaml is not None and os.path.exists(config_path):
        with open(config_path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        return {
            "cashapp_url": data.get("cashapp_url", CASHAPP_URL),
            "contact_email": data.get("contact_email", CONTACT_EMAIL),
            "tiers": data.get("tiers") or DEFAULT_TIERS,
        }
    return {"cashapp_url": CASHAPP_URL, "contact_email": CONTACT_EMAIL,
            "tiers": DEFAULT_TIERS}

DEFAULT_DATA = os.path.join(os.path.dirname(__file__), "..", "..", "data", "projects.json")
DEFAULT_OUT = os.path.join(os.path.dirname(__file__), "..", "..", "site")
# GitHub Pages project-site subpath:
# https://unaveragetech.github.io/open-project-directory/
# Override with --base-path "" for a root-hosted / local preview.
DEFAULT_BASE_PATH = os.environ.get("OPD_BASE_PATH", "/open-project-directory")


def load_projects(data_path):
    with open(data_path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data["projects"]


PRICING_LABELS = {
    "free": "Free",
    "open-source-free": "Free",
    "freemium": "Freemium",
    "paid": "Paid",
    "subscription": "Subscription",
}



def _initials(name):
    words = [w for w in (name or "?").replace("-", " ").split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _score_band(score):
    if score is None:
        return "unscored"
    if score >= 95:
        return "excellent"
    if score >= 85:
        return "strong"
    if score >= 70:
        return "review"
    return "low"


def enrich_for_directory(projects):
    """Add display-only fields used by the directory home page.

    Mutates copies' keys only (monogram/labels); catalog/profile
    generation reads the original fields, so nothing downstream changes.
    Returns (featured, category_chips, stats).
    """
    from collections import Counter

    category_counts = Counter(
        c for p in projects for c in p.get("category", []))
    for p in projects:
        p.setdefault("tags", [])
        p["monogram"] = _initials(p.get("name", ""))
        p["score_band"] = _score_band(p.get("quality_score"))
        p["pricing_label"] = PRICING_LABELS.get(
            p.get("pricing", ""), (p.get("pricing") or "").replace("-", " ").title())
    scored = [p for p in projects if p.get("quality_score") is not None]
    featured = sorted(
        scored,
        key=lambda p: (p["quality_score"], p.get("last_verified", "")),
        reverse=True)[:6]
    # Chips only for categories with real weight; legacy fragments
    # (e.g. split words from old submissions) stay in the select only.
    chips = [{"name": name, "count": count}
             for name, count in category_counts.most_common() if count >= 5]
    stats = {
        "project_count": len(projects),
        "category_count": len(category_counts),
        "avg_score": round(sum(p["quality_score"] for p in scored) / len(scored))
        if scored else None,
        "free_count": sum(1 for p in projects
                          if p.get("pricing") in ("free", "open-source-free")),
        "oss_count": sum(1 for p in projects if p.get("open_source")),
    }
    return featured, chips, stats


def asset_version():
    """Content hash of static assets, for cache-busting ?v= on CSS/JS links.

    Without this, browsers keep serving a stale cached stylesheet after a
    redesign deploys (observed 2026-12-15: owner still saw the old dark
    theme after the calm theme went live).
    """
    root = os.path.join(os.path.dirname(__file__), "..", "..", "static")
    digest = hashlib.sha256()
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            with open(os.path.join(dirpath, name), "rb") as fh:
                digest.update(fh.read())
    return digest.hexdigest()[:10]


def write_discovery_files(out_dir, site_url, projects, catalog_entries):
    """Agent-discovery files: llms.txt, server card, api-catalog, robots,
    sitemap. Generated so counts/links never go stale."""
    count = len(projects)
    llms = f"""# Open Project Directory

> A community directory of {count} verified internet projects. Every
> listing is inspected live, graded 0-100 against published rules, and
> published or rejected with the reasons on the record. Agents are
> first-class submitters with honest disclosure.

## Machine-readable access

- [Catalog JSON]({site_url}/catalog.json): every listing with score, category, pricing, profile URL
- [For Agents]({site_url}/agents/): raw HTTPS access and the ad rule for showing projects to humans
- [Rules & Quality Criteria]({site_url}/rules/): scoring, caps, bands, agent disclosure, honesty check
- [MCP server](https://github.com/unaveragetech/open-project-directory/tree/main/mcp-server): search_projects, get_project, check_submission, submit_project, directory_rules (stdio; pip install open-project-directory-mcp)
- [Submit a project](https://github.com/unaveragetech/open-project-directory/issues/new?template=submit-project.yml): GitHub issue template; pipeline inspects and scores automatically
- [Repository](https://github.com/unaveragetech/open-project-directory): source, wiki, issue templates for report/adjust/remove/claim

## Agent submission rules

- Disclose on whose behalf you act, your agent name/branding, and the authorising human contact.
- Tick the trusted-friend-of-humanity honesty declaration.
- The submitting GitHub account must star the directory repo (verified).
- Website, documentation and repository URLs must be distinct; no docs + no repo caps score at 69, also no contact caps at 59.
- Bands: 85+ auto-approve, 70-84 manual review, 60-69 corrections, below 60 reject.

Contact: primecomputerpieces@gmail.com
"""
    with open(os.path.join(out_dir, "llms.txt"), "w", encoding="utf-8") as fh:
        fh.write(llms)
    lines = [llms, "\n## All listings\n"]
    for e in sorted(catalog_entries,
                    key=lambda e: -(e.get("quality_score") or 0)):
        lines.append(
            f"- [{e['name']}]({e['profile_url']}) "
            f"({e.get('quality_score')}/100, {e.get('pricing')}, "
            f"{', '.join(e.get('category') or [])}): {e['description']}")
    with open(os.path.join(out_dir, "llms-full.txt"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    well_known = os.path.join(out_dir, ".well-known")
    os.makedirs(os.path.join(well_known, "mcp"), exist_ok=True)
    server_card = {
        "name": "io.github.unaveragetech/open-project-directory",
        "title": "Open Project Directory",
        "description": "Search verified projects, pre-flight and file "
                       "agent submissions to the Open Project Directory.",
        "version": "0.1.0",
        "websiteUrl": site_url + "/",
        "repository": {"url": "https://github.com/unaveragetech/"
                              "open-project-directory",
                       "source": "github"},
        "packages": [{
            "registryType": "pypi",
            "identifier": "open-project-directory-mcp",
            "version": "0.1.0",
            "transport": {"type": "stdio"},
        }],
        "tools": ["search_projects", "get_project", "check_submission",
                  "submit_project", "directory_rules"],
    }
    with open(os.path.join(well_known, "mcp", "server-card.json"), "w",
              encoding="utf-8") as fh:
        json.dump(server_card, fh, indent=2)
        fh.write("\n")
    api_catalog = {
        "linkset": [{
            "anchor": site_url + "/",
            "service-desc": [{"href": f"{site_url}/catalog.json",
                              "type": "application/json"}],
            "service-doc": [{"href": f"{site_url}/agents/",
                             "type": "text/html"},
                            {"href": f"{site_url}/llms.txt",
                             "type": "text/plain"}],
        }],
    }
    with open(os.path.join(well_known, "api-catalog"), "w",
              encoding="utf-8") as fh:
        json.dump(api_catalog, fh, indent=2)
        fh.write("\n")

    robots = ("User-agent: *\nAllow: /\n\n"
              "# AI crawlers and agents welcome — see /llms.txt\n"
              f"Sitemap: {site_url}/sitemap.xml\n")
    with open(os.path.join(out_dir, "robots.txt"), "w",
              encoding="utf-8") as fh:
        fh.write(robots)
    urls = [site_url + "/", f"{site_url}/rules/", f"{site_url}/agents/",
            f"{site_url}/expedited-review/"]
    urls += [e["profile_url"] for e in catalog_entries]
    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<urlset xmlns="http://www.sitemaps.org/schemas/'
               'sitemap/0.9">']
    sitemap += [f"  <url><loc>{u}</loc></url>" for u in urls]
    sitemap.append("</urlset>")
    with open(os.path.join(out_dir, "sitemap.xml"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(sitemap) + "\n")
    return {"llms": 1, "server_card": 1, "api_catalog": 1,
            "robots": 1, "sitemap": 1}


def generate_site(data_path=DEFAULT_DATA, out_dir=DEFAULT_OUT,
                  base_path=DEFAULT_BASE_PATH):
    projects = load_projects(data_path)
    env = get_environment()
    os.makedirs(out_dir, exist_ok=True)
    # .nojekyll: tell GitHub Pages to serve site/ as-is (no Jekyll processing).
    with open(os.path.join(out_dir, ".nojekyll"), "w", encoding="utf-8") as fh:
        fh.write("")
    counts = {"projects": 0, "profiles": 0, "interstitials": 0,
              "expedited_pages": 0, "agents_pages": 0, "rules_pages": 0,
              "catalog": 0}

    # Public site URL (used by the agents page and catalog links).
    site_url = "https://unaveragetech.github.io" + base_path

    expedited = load_expedited_review()
    categories = sorted({c for p in projects for c in p.get("category", [])})
    tags = sorted({t for p in projects for t in p.get("tags", [])})
    featured, category_chips, stats = enrich_for_directory(projects)
    index_html = env.get_template("directory.html").render(
        projects=projects, categories=categories, tags=tags,
        featured=featured, category_chips=category_chips, stats=stats,
        base_path=base_path, asset_version=asset_version(), adsterra_url=ADSTERRA_SMARTLINK_URL,
        expedited_tiers=expedited["tiers"],
        cashapp_url=expedited["cashapp_url"],
        contact_email=expedited["contact_email"],
        directory_contact_email=DIRECTORY_CONTACT_EMAIL)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(index_html)

    # Dedicated expedited-review page.
    expedited_dir = os.path.join(out_dir, "expedited-review")
    os.makedirs(expedited_dir, exist_ok=True)
    expedited_html = env.get_template("expedited.html").render(
        tiers=expedited["tiers"], base_path=base_path, asset_version=asset_version(),
        cashapp_url=expedited["cashapp_url"],
        contact_email=expedited["contact_email"])
    with open(os.path.join(expedited_dir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(expedited_html)
    counts["expedited_pages"] = 1

    # Machine-readable catalog for agents and scripts (see templates/agents.html).
    # No ads live in this file — it is for discovery. The ad rule on the
    # agents page says: when you show a project to a human, link to its
    # profile page, which carries the sponsored slot.
    catalog_entries = []
    for p in projects:
        slug = p["slug"]
        catalog_entries.append({
            "name": p["name"], "slug": slug,
            "website_url": p["website_url"],
            "description": p.get("description", ""),
            "category": p.get("category", []),
            "tags": p.get("tags", []),
            "pricing": p.get("pricing", ""),
            "open_source": p.get("open_source", False),
            "creator": p.get("creator", ""),
            "quality_score": p.get("quality_score"),
            "last_verified": p.get("last_verified", ""),
            "profile_url": f"{site_url}/project/{slug}/",
            "go_url": f"{site_url}/go/{slug}/",
            "documentation_url": p.get("documentation_url", ""),
            "repository_url": p.get("repository_url", ""),
            "submitted_by_agent": p.get("submitted_by_agent", ""),
            "submitted_on_behalf_of": p.get("submitted_on_behalf_of", ""),
        })
    catalog = {"directory": "Open Project Directory",
               "catalog_url": f"{site_url}/catalog.json",
               "project_count": len(catalog_entries),
               "projects": catalog_entries}
    with open(os.path.join(out_dir, "catalog.json"), "w", encoding="utf-8") as fh:
        json.dump(catalog, fh, indent=2)
        fh.write("\n")
    counts["catalog"] = 1

    # For Agents page.
    agents_dir = os.path.join(out_dir, "agents")
    os.makedirs(agents_dir, exist_ok=True)
    agents_html = env.get_template("agents.html").render(
        projects=projects, base_path=base_path, asset_version=asset_version(),
        base_url=site_url, catalog_url=f"{site_url}/catalog.json",
        contact_email=DIRECTORY_CONTACT_EMAIL)
    with open(os.path.join(agents_dir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(agents_html)
    counts["agents_pages"] = 1

    # Submission Rules & Quality Criteria page. Issue comments deep-link
    # to its anchors (e.g. /rules/#star), so keep the ids stable.
    rules_dir = os.path.join(out_dir, "rules")
    os.makedirs(rules_dir, exist_ok=True)
    rules_html = env.get_template("rules.html").render(
        base_path=base_path, asset_version=asset_version(), contact_email=DIRECTORY_CONTACT_EMAIL)
    with open(os.path.join(rules_dir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(rules_html)
    counts["rules_pages"] = 1

    for project in projects:
        slug = project["slug"]
        profile_dir = os.path.join(out_dir, "project", slug)
        os.makedirs(profile_dir, exist_ok=True)
        html = env.get_template("project.html").render(
            project=project, base_path=base_path, asset_version=asset_version(),
            adsterra_url=ADSTERRA_SMARTLINK_URL)
        with open(os.path.join(profile_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(html)
        counts["profiles"] += 1

        go_dir = os.path.join(out_dir, "go", slug)
        os.makedirs(go_dir, exist_ok=True)
        html = env.get_template("interstitial.html").render(
            project=project, base_path=base_path, asset_version=asset_version(),
            adsterra_url=ADSTERRA_SMARTLINK_URL,
            countdown_seconds=5)
        with open(os.path.join(go_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(html)
        counts["interstitials"] += 1
        counts["projects"] += 1

    counts.update(write_discovery_files(out_dir, site_url, projects, catalog_entries))
    static_src = os.path.join(os.path.dirname(__file__), "..", "..", "static")
    static_dst = os.path.join(out_dir, "static")
    if os.path.isdir(static_src):
        shutil.copytree(static_src, static_dst, dirs_exist_ok=True)
    return counts


def main():
    parser = argparse.ArgumentParser(description="Generate the static directory site.")
    parser.add_argument("--data", default=DEFAULT_DATA)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--base-path", default=DEFAULT_BASE_PATH,
                        help="URL subpath the site is served under "
                             "(default /open-project-directory for GitHub Pages; "
                             "use '' for root hosting)")
    args = parser.parse_args()
    counts = generate_site(args.data, args.out, base_path=args.base_path)
    print(f"Generated site: {counts['projects']} projects, "
          f"{counts['profiles']} profile pages, "
          f"{counts['interstitials']} interstitial pages, "
          f"{counts.get('expedited_pages', 0)} expedited-review page(s) -> {args.out} "
          f"(base_path={args.base_path!r})")
    return 0


if __name__ == "__main__":
    main()
