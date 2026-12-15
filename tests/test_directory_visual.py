"""Visual directory home page: hero stats, featured strip, card identity,
category chips, sort control, and preserved ad slot."""
import json
import os

from src.publishing.generator import enrich_for_directory, generate_site

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")


def _index(tmp_path):
    generate_site(os.path.join(REPO_ROOT, "data", "projects.json"),
                  str(tmp_path / "site"))
    return (tmp_path / "site" / "index.html").read_text(encoding="utf-8")


def test_home_has_search_chips_sort_and_featured(tmp_path):
    index = _index(tmp_path)
    assert 'class="hero-search"' in index
    assert 'id="search"' in index
    assert 'class="cat-chip' in index
    assert 'id="sort"' in index
    assert 'id="featured"' in index
    assert "Top-scored projects" in index
    assert 'class="score-badge' in index
    assert 'class="monogram"' in index
    assert "<img" not in index  # no hotlinked imagery
    # Calm theme: no per-card hue bands or gradients on the home page.
    assert "--hue" not in index
    css = open(os.path.join(REPO_ROOT, "static", "css", "main.css")).read()
    assert "gradient" not in css
    assert "--bg: #f7f6f3" in css  # light neutral background


def test_home_preserves_ad_slot_and_links(tmp_path):
    index = _index(tmp_path)
    assert 'data-placement="directory-top"' in index
    assert 'data-ad-network="adsterra"' in index
    assert 'class="sponsored-link"' in index
    assert 'rel="sponsored noopener"' in index
    assert "/rules/" in index
    assert "/agents/" in index
    assert "/expedited-review/" in index
    assert "template=submit-project.yml" in index


def test_enrichment_is_deterministic_and_stats_real():
    projects = json.load(
        open(os.path.join(REPO_ROOT, "data", "projects.json")))["projects"]
    featured, chips, stats = enrich_for_directory([dict(p) for p in projects])
    assert stats["project_count"] == len(projects)
    assert 0 < len(featured) <= 6
    scores = [p["quality_score"] for p in featured]
    assert scores == sorted(scores, reverse=True)
    assert all(c["count"] >= 5 for c in chips)
    again, _, _ = enrich_for_directory([dict(p) for p in projects])
    assert [p["monogram"] for p in featured] == [p["monogram"] for p in again]
    assert all("hue" not in p for p in featured)
