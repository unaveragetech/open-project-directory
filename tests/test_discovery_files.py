"""Agent-discovery files generated with the site."""
import json
import os

from src.publishing.generator import generate_site


def _gen(tmp_path):
    out = str(tmp_path / "site")
    counts = generate_site(out_dir=out)
    return out, counts


def test_discovery_files_generated(tmp_path):
    out, counts = _gen(tmp_path)
    for rel in ("llms.txt", "llms-full.txt", "robots.txt", "sitemap.xml",
                ".well-known/mcp/server-card.json",
                ".well-known/api-catalog"):
        assert os.path.isfile(os.path.join(out, rel)), rel
    assert counts["llms"] == 1 and counts["sitemap"] == 1
    llms = open(os.path.join(out, "llms.txt")).read()
    assert "catalog.json" in llms and "trusted-friend" in llms
    assert "primecomputerpieces@gmail.com" in llms
    card = json.load(open(os.path.join(
        out, ".well-known/mcp/server-card.json")))
    assert card["name"] == "io.github.unaveragetech/open-project-directory"
    assert "submit_project" in card["tools"]
    catalog = json.load(open(os.path.join(out, ".well-known/api-catalog")))
    assert catalog["linkset"][0]["service-desc"][0]["href"].endswith(
        "/catalog.json")
    sitemap = open(os.path.join(out, "sitemap.xml")).read()
    assert sitemap.count("<url>") > 50
    robots = open(os.path.join(out, "robots.txt")).read()
    assert "Allow: /" in robots and "sitemap.xml" in robots


def test_repo_discovery_docs_exist():
    root = os.path.join(os.path.dirname(__file__), "..")
    for rel in ("AGENTS.md", "skills/open-project-directory/SKILL.md",
                "mcp-server/README.md", "server.json"):
        assert os.path.isfile(os.path.join(root, rel)), rel
