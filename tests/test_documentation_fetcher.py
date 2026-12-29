"""GitHub blob documentation links must fetch the raw file.

Regression: issue #51 linked its docs as a github.com blob page, the
fetcher got HTTP 503 from the HTML viewer, and the submission scored
zero documentation credit despite 357 words of real docs.
"""
from src.inspection import documentation
from src.inspection.documentation import fetch_documentation, raw_fetch_url


def test_blob_url_becomes_raw():
    assert raw_fetch_url(
        "https://github.com/smresponsibilities/"
        "smresponsibilities.github.io/blob/main/docs/clickless-desktop-lab.md"
    ) == (
        "https://raw.githubusercontent.com/smresponsibilities/"
        "smresponsibilities.github.io/main/docs/clickless-desktop-lab.md")


def test_raw_path_url_becomes_raw():
    assert raw_fetch_url(
        "https://github.com/owner/repo/raw/v1.2/README.md"
    ) == "https://raw.githubusercontent.com/owner/repo/v1.2/README.md"


def test_non_github_and_repo_urls_unchanged():
    assert raw_fetch_url("https://example.com/docs") == \
        "https://example.com/docs"
    assert raw_fetch_url("https://github.com/owner/repo") == \
        "https://github.com/owner/repo"
    assert raw_fetch_url("") == ""


class _FakeResponse:
    status_code = 200
    headers = {"content-type": "text/plain; charset=utf-8"}
    content = b"# Docs\n" + b"word " * 250


class _FakeClient:
    requested = []

    def __init__(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url):
        _FakeClient.requested.append(url)
        return _FakeResponse()


def test_fetch_documentation_fetches_raw_and_keeps_source(monkeypatch):
    _FakeClient.requested = []
    monkeypatch.setattr(documentation.httpx, "Client", _FakeClient)
    monkeypatch.setattr(documentation, "check_url_safe",
                        lambda url: (True, ""))
    blob = "https://github.com/owner/repo/blob/main/docs/guide.md"
    result = fetch_documentation(blob)
    assert _FakeClient.requested == [
        "https://raw.githubusercontent.com/owner/repo/main/docs/guide.md"]
    assert result["errors"] == []
    assert result["documentation"]["source_url"] == blob
    assert result["documentation"]["word_count"] >= 200
