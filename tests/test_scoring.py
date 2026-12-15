from src.inspection.scoring import score_inspection, decision_for_score


ALL_HEADERS = {
    "content-security-policy": "default-src 'self'",
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
}


def _http_ok():
    return {"http_status": 200, "dns_ok": True, "https_ok": True,
            "security_headers": dict(ALL_HEADERS),
            "missing_security_headers": []}


def _browser_ok():
    return {"rendered": True, "empty_page": False, "placeholder": False,
            "console_errors": [], "body_words": 1200, "mobile_ok": True,
            "broken_images": [], "broken_links": []}


def _docs_ok():
    return {"documentation": {"word_count": 500, "source_url": "https://docs.example.com"}}


def _meta():
    return {"name": "Example", "website": "https://example.com",
            "description": "Does things.", "category": ["AI"],
            "creator": "Someone", "documentation": "https://docs.example.com",
            "repository": "https://github.com/example/project", "pricing": "free",
            "contact": "team@example.com"}


def test_perfect_inspection_auto_approves():
    result = score_inspection(_http_ok(), _browser_ok(), _docs_ok(), _meta())
    assert result["score"] == 100
    assert result["decision"] == "auto_approve"


def test_bands():
    assert decision_for_score(85) == "auto_approve"
    assert decision_for_score(84) == "manual_review"
    assert decision_for_score(70) == "manual_review"
    assert decision_for_score(69) == "request_corrections"
    assert decision_for_score(60) == "request_corrections"
    assert decision_for_score(59) == "reject"


def test_failed_http_scores_low():
    result = score_inspection({"http_status": None, "dns_ok": False, "https_ok": False},
                              {}, {}, _meta())
    assert result["score"] < 50
    assert result["decision"] == "reject"


def test_hard_fail_overrides_high_score():
    meta = _meta()
    meta["hard_fail_flags"] = ["malware_detected"]
    result = score_inspection(_http_ok(), _browser_ok(), _docs_ok(), meta)
    assert result["decision"] == "reject"
    assert "malware_detected" in result["hard_fails"]


def test_weights_sum_to_100():
    from src.inspection.scoring import WEIGHTS
    assert sum(WEIGHTS.values()) == 100


def test_flags_do_not_zero_trust():
    # Regression: any submission flags ("Has a public API", …) used to
    # zero the trust component, costing 5 points for flagged projects.
    http = _http_ok()
    browser = _browser_ok()
    docs = {"documentation": {"word_count": 500}}
    meta = {"name": "X", "website": "https://example.com",
            "description": "d", "category": ["AI"], "creator": "Jesse",
            "documentation": "https://example.com/docs",
            "repository": "https://github.com/example/x",
            "pricing": "freemium", "flags": "Has a public API"}
    result = score_inspection(http, browser, docs, meta)
    assert result["components"]["trust_consistency"] == 1.0
    assert result["score"] >= 85
    assert result["decision"] == "auto_approve"


def test_browser_uses_load_not_networkidle():
    import pathlib
    src = pathlib.Path(__file__).parent.parent.joinpath(
        "src", "inspection", "browser_inspector.py").read_text()
    assert 'wait_until="load"' in src
    assert 'wait_until="networkidle"' not in src


def test_bot_challenge_uses_http_content():
    # Regression from TokenBroker issue #2: Cloudflare showed the
    # browser "Just a moment…", so content/functionality scored 0 even
    # though the site is real (206 words via plain HTTP).
    from src.inspection.browser_inspector import is_bot_challenge
    assert is_bot_challenge("Just a moment...", "Checking your browser")
    assert not is_bot_challenge("TokenBroker", "One API key. Every model.")
    http = {"http_status": 200, "dns_ok": True, "https_ok": True,
            "security_headers": {"content-security-policy": "x",
                                 "x-content-type-options": "nosniff",
                                 "referrer-policy": "no-referrer"},
            "missing_security_headers": ["strict-transport-security",
                                         "x-frame-options"]}
    browser = {"rendered": False, "empty_page": False, "placeholder": False,
               "console_errors": ["e1", "e2"], "bot_challenge": True,
               "http_content_words": 206}
    docs = {"documentation": {"word_count": 512}}
    meta = {"name": "TokenBroker", "website": "https://tokenbroker.org",
            "description": "d", "category": ["AI", "Developer Tools"],
            "creator": "Jesse",
            "documentation": "https://unaveragetech.github.io/tokenbroker-docs/",
            "pricing": "freemium", "flags": "Has a public API"}
    result = score_inspection(http, browser, docs, meta)
    # Graded scoring: 206 words of HTTP content is the 0.6 tier, not
    # full marks, so this now lands in manual review instead of
    # auto-approving as it did under binary scoring.
    assert result["components"]["content_quality"] == 0.6
    assert result["components"]["functionality"] == 0.5
    assert result["score"] == 79.6
    assert result["decision"] == "manual_review"


# --- graded scoring (issue #51 regression) --------------------------------

def test_clickless_browser_lab_rejected():
    # Issue #51 "Clickless Browser Lab" scored 83/100 (manual review)
    # under binary scoring despite no docs, no repo, no contact, a thin
    # description, all five security headers missing and a subpath demo
    # page. Graded scoring + caps must reject it.
    http = {"http_status": 200, "dns_ok": True, "https_ok": True,
            "security_headers": {},
            "missing_security_headers": [
                "content-security-policy", "strict-transport-security",
                "x-content-type-options", "x-frame-options",
                "referrer-policy"]}
    browser = {"rendered": True, "empty_page": False, "placeholder": False,
               "console_errors": [], "body_words": 120, "mobile_ok": True,
               "broken_images": [], "broken_links": []}
    docs = {"documentation": None, "errors": []}
    meta = {"name": "Clickless Browser Lab",
            "website": "https://example.dev/clickless-browser-lab/",
            "description": "A small browser lab demo.",
            "category": ["Developer Tools"], "creator": "Someone",
            "pricing": "free"}
    result = score_inspection(http, browser, docs, meta)
    assert result["components"]["security_https"] == 0.6
    assert result["components"]["content_quality"] == 0.4
    assert result["components"]["documentation"] == 0.0
    assert result["components"]["metadata_completeness"] == 0.62
    assert result["uncapped_score"] == 63.25
    assert result["score"] == 59
    assert result["score"] < 60
    assert result["decision"] == "reject"
    assert any("capped at 59" in cap for cap in result["caps_applied"])


def test_security_headers_grading():
    def security(http):
        return score_inspection(http, {}, {}, {})["components"]["security_https"]
    base = {"http_status": 200, "dns_ok": True, "https_ok": True}
    assert security({**base, "security_headers": {},
                     "missing_security_headers": ["a", "b", "c", "d", "e"]}) == 0.6
    assert security({**base, "security_headers": dict(ALL_HEADERS),
                     "missing_security_headers": []}) == 1.0
    two = dict(list(ALL_HEADERS.items())[:2])
    assert security({**base, "security_headers": two,
                     "missing_security_headers": ["a", "b", "c"]}) == 0.76
    # Missing list alone is enough to derive the present count.
    assert security({**base, "missing_security_headers": []}) == 1.0
    # No HTTPS: a 200 over plain HTTP caps at 0.3, failure scores 0.
    assert security({"http_status": 200, "dns_ok": True,
                     "https_ok": False}) == 0.3
    assert security({"http_status": None, "dns_ok": False,
                     "https_ok": False}) == 0.0


def test_content_word_tiers():
    def content(browser):
        return score_inspection({}, browser, {}, {})["components"]["content_quality"]
    clean = {"rendered": True, "empty_page": False, "placeholder": False}
    assert content({**clean, "body_words": 0}) == 0.0
    assert content({**clean, "body_words": 30}) == 0.2
    assert content({**clean, "body_words": 49}) == 0.2
    assert content({**clean, "body_words": 50}) == 0.4
    assert content({**clean, "body_words": 149}) == 0.4
    assert content({**clean, "body_words": 150}) == 0.6
    assert content({**clean, "body_words": 399}) == 0.6
    assert content({**clean, "body_words": 400}) == 0.8
    assert content({**clean, "body_words": 999}) == 0.8
    assert content({**clean, "body_words": 1000}) == 1.0
    # No word data (older results): clean render earns half credit.
    assert content(clean) == 0.5
    # Empty / placeholder / not rendered earns nothing at any length.
    assert content({**clean, "empty_page": True, "body_words": 2000}) == 0.0
    assert content({**clean, "placeholder": True, "body_words": 2000}) == 0.0
    assert content({"rendered": False, "body_words": 2000}) == 0.0
    # Bot challenge grades on the HTTP fetch word count.
    assert content({"bot_challenge": True, "http_content_words": 120}) == 0.4
    assert content({"bot_challenge": True, "http_content_words": 0}) == 0.0


def test_functionality_grading():
    def functionality(browser):
        return score_inspection({}, browser, {}, {})["components"]["functionality"]
    assert functionality(_browser_ok()) == 1.0
    assert functionality({**_browser_ok(), "console_errors": ["boom"]}) == 0.8
    assert functionality({**_browser_ok(), "mobile_ok": False}) == 0.85
    assert functionality({**_browser_ok(), "broken_images": ["x.png"]}) == 0.85
    assert functionality({**_browser_ok(), "broken_links": ["/gone"]}) == 0.85
    assert functionality({"bot_challenge": True, "rendered": True,
                          "mobile_ok": True, "console_errors": []}) == 0.5


def test_metadata_split():
    def metadata(meta):
        return score_inspection({}, {}, {}, meta)["components"]["metadata_completeness"]
    required = {"name": "X", "website": "https://x.dev",
                "description": "d", "category": ["AI"], "creator": "C"}
    assert metadata(required) == 0.5
    assert metadata({**required, "pricing": "free"}) == 0.62
    assert metadata({**required, "documentation": "https://x.dev/docs",
                     "repository": "https://github.com/x/y",
                     "pricing": "free"}) == 0.88
    assert metadata(_meta()) == 1.0


def test_caps_no_docs_no_repo():
    # Otherwise-perfect submission with nowhere to read more.
    meta = _meta()
    del meta["documentation"], meta["repository"]
    result = score_inspection(_http_ok(), _browser_ok(),
                              {"documentation": None}, meta)
    assert result["uncapped_score"] > 69
    assert result["score"] == 69
    assert result["decision"] == "request_corrections"
    assert any("capped at 69" in cap for cap in result["caps_applied"])
    # Additionally no contact: capped at 59, rejected.
    del meta["contact"]
    result = score_inspection(_http_ok(), _browser_ok(),
                              {"documentation": None}, meta)
    assert result["score"] == 59
    assert result["decision"] == "reject"
    assert len(result["caps_applied"]) == 2
    # A repository alone lifts both caps.
    meta["repository"] = "https://github.com/example/project"
    result = score_inspection(_http_ok(), _browser_ok(),
                              {"documentation": None}, meta)
    assert result["caps_applied"] == []
    assert result["score"] == result["uncapped_score"]


def test_browser_inspector_records_body_words():
    import pathlib
    src = pathlib.Path(__file__).parent.parent.joinpath(
        "src", "inspection", "browser_inspector.py").read_text()
    assert '"body_words"' in src
    assert 'len(body_text.split())' in src
