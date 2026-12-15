"""MCP server tool logic + protocol smoke test."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                "mcp-server", "src"))
from opd_mcp import tools  # noqa: E402

CATALOG = {"projects": [
    {"name": "Alpha Tool", "slug": "alpha-tool", "description": "AI helper",
     "quality_score": 92.0, "website_url": "https://alpha.example.org",
     "profile_url": "https://x/project/alpha-tool/",
     "category": ["AI"], "pricing": "free", "creator": "Alpha",
     "tags": ["llm"]},
    {"name": "Beta Game", "slug": "beta-game", "description": "fun game",
     "quality_score": 80.0, "website_url": "https://beta.example.org",
     "category": ["Games"], "pricing": "paid", "creator": "Beta",
     "tags": []},
]}


def fake_fetcher(url):
    assert url == tools.CATALOG_URL
    return CATALOG


def test_search_filters_and_sorts():
    out = tools.search_projects("ai", fetcher=fake_fetcher)
    assert out["source"] == "live" and out["count"] == 1
    assert out["results"][0]["slug"] == "alpha-tool"
    out = tools.search_projects(category="Games", fetcher=fake_fetcher)
    assert [r["slug"] for r in out["results"]] == ["beta-game"]
    out = tools.search_projects(pricing="free", fetcher=fake_fetcher)
    assert out["count"] == 1


def test_search_local_fallback(tmp_path):
    path = tmp_path / "projects.json"
    path.write_text(json.dumps(CATALOG))

    def boom(url):
        raise OSError("offline")
    out = tools.search_projects(fetcher=boom, local_path=str(path))
    assert out["source"] == "local" and out["count"] == 2
    assert out["results"][0]["profile_url"].endswith("/alpha-tool/")


def test_get_project():
    assert tools.get_project("Beta Game", fetcher=fake_fetcher)["found"]
    assert not tools.get_project("nope", fetcher=fake_fetcher)["found"]


def test_check_submission_caps_and_placeholders():
    out = tools.check_submission("https://example.com/your-project",
                                 "short")
    assert out["estimate_only"] and out["score_cap"] == 59
    assert any("placeholder" in p for p in out["problems"])
    out = tools.check_submission(
        "https://real.dev", "A real description with plenty of meaning "
        "and detail about the project.", documentation="https://real.dev",
        repository="https://github.com/x/real", contact="a@b.co")
    assert any("duplicates" in p for p in out["problems"])
    out = tools.check_submission(
        "https://real.dev", "A real description with plenty of meaning "
        "and detail about the project.",
        documentation="https://docs.real.dev",
        repository="https://github.com/x/real", contact="a@b.co")
    assert not out["problems"] and "auto-approve" in out["estimated_band"]


def test_submit_without_token_returns_prefilled():
    out = tools.submit_project(
        "Real", "https://real.dev", "desc " * 12, "AI", "Creator",
        "AgentX", "Human Org", "@human", token="")
    assert not out["filed"] and "submit-project.yml" in \
        out["issue_template_url"]
    assert "trusted friend of humanity" in out["body"]
    assert "Agent / AI" in out["body"] and "star" in out["reminder"]


def test_submit_with_token_posts_issue():
    seen = {}

    def poster(url, payload, token):
        seen.update(url=url, payload=payload, token=token)
        return {"html_url": "https://github.com/x/y/issues/1", "number": 1}
    out = tools.submit_project(
        "Real", "https://real.dev", "desc " * 12, "AI", "Creator",
        "AgentX", "Human Org", "@human", poster=poster, token="tok")
    assert out["filed"] and out["issue_number"] == 1
    assert seen["payload"]["labels"] == ["submitted"]


def test_rules_summary():
    rules = tools.directory_rules()
    assert "85+" in rules["summary"] and rules["rules_url"].endswith(
        "/rules/")


def test_protocol_smoke():
    exe = os.path.join(os.path.dirname(sys.executable),
                       "open-project-directory-mcp")
    if not os.path.isfile(exe):
        import pytest
        pytest.skip("mcp server not installed in venv")
    msgs = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05",
                               "capabilities": {},
                               "clientInfo": {"name": "t",
                                              "version": "0"}}}),
        json.dumps({"jsonrpc": "2.0",
                    "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]) + "\n"
    # Keep stdin open until the tools/list reply arrives: closing it
    # immediately races the stdio server, which can exit on EOF before
    # answering (flaky under full-suite load).
    import select
    import time
    proc = subprocess.Popen([exe], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    try:
        proc.stdin.write(msgs)
        proc.stdin.flush()
        lines = []
        deadline = time.time() + 30
        while time.time() < deadline:
            ready, _, _ = select.select([proc.stdout], [], [], 1.0)
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            line = proc.stdout.readline()
            if not line:
                break
            if line.strip():
                lines.append(json.loads(line))
            if any(l.get("id") == 2 for l in lines):
                break
    finally:
        proc.stdin.close()
        proc.wait(timeout=30)
    tools_list = [l for l in lines if l.get("id") == 2][0]["result"]["tools"]
    names = {t["name"] for t in tools_list}
    assert names == {"search_projects", "get_project", "check_submission",
                     "submit_project", "directory_rules"}
