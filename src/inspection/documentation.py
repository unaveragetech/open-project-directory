"""Documentation extraction: README / docs / API references.

Fetches the documentation URL (and a repo README when a GitHub repo is
given) and extracts headings and feature-like lines, each tied to its
source URL. Nothing is invented: extraction only returns text actually
present on the fetched pages.
"""
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from .security_inspector import check_url_safe

TIMEOUT = 15.0
USER_AGENT = "OpenProjectDirectory-Bot/1.0 (+https://unaveragetech.github.io/open-project-directory)"
MAX_BYTES = 2 * 1024 * 1024


def extract_from_html(html, source_url):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])]
    text = soup.get_text(" ", strip=True)
    return {
        "source_url": source_url,
        "headings": headings[:30],
        "text_excerpt": text[:4000],
        "word_count": len(text.split()),
    }


_GITHUB_FILE_RE = re.compile(
    r"^/([^/]+)/([^/]+)/(?:blob|raw)/([^/]+)/(.+)$")


def raw_fetch_url(url):
    """Return the URL to actually fetch for a documentation link.

    GitHub ``blob`` pages are HTML viewers that answer bots with 503,
    so a submission linking its docs that way scored zero documentation
    credit even when the docs exist. Fetch the raw file instead:
    ``github.com/<owner>/<repo>/blob/<ref>/<path>`` becomes
    ``raw.githubusercontent.com/<owner>/<repo>/<ref>/<path>``.
    Anything else is returned unchanged.
    """
    parsed = urlparse(url or "")
    if parsed.netloc.lower() not in ("github.com", "www.github.com"):
        return url
    match = _GITHUB_FILE_RE.match(parsed.path)
    if not match:
        return url
    owner, repo, ref, path = match.groups()
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"


def fetch_documentation(doc_url, repo_url=None):
    """Return extracted docs info; every item carries its source URL."""
    results = {"documentation": None, "readme": None, "errors": []}
    for url, key in ((doc_url, "documentation"), (repo_url, "readme")):
        if not url:
            continue
        safe, reason = check_url_safe(url)
        if not safe:
            results["errors"].append(f"{key}: SSRF guard: {reason}")
            continue
        fetch_url = raw_fetch_url(url)
        if fetch_url != url:
            safe, reason = check_url_safe(fetch_url)
            if not safe:
                results["errors"].append(f"{key}: SSRF guard: {reason}")
                continue
        try:
            with httpx.Client(timeout=TIMEOUT, follow_redirects=True,
                              headers={"User-Agent": USER_AGENT}) as client:
                response = client.get(fetch_url)
                if response.status_code != 200:
                    results["errors"].append(f"{key}: HTTP {response.status_code}")
                    continue
                content = response.content[:MAX_BYTES]
                if "text/html" in (response.headers.get("content-type") or ""):
                    results[key] = extract_from_html(content.decode("utf-8", "ignore"), url)
                else:
                    results[key] = {"source_url": url,
                                    "text_excerpt": content.decode("utf-8", "ignore")[:4000],
                                    "word_count": len(content.split())}
        except httpx.HTTPError as exc:
            results["errors"].append(f"{key}: {exc}")
    return results
