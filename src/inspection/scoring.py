"""Quality scoring, 0–100, with hard-fail overrides.

Weights (config/quality_rules.yml): website 20, security/HTTPS 15,
content 20, documentation 15, functionality 15, metadata 10, trust 5.
Components are graded, not binary: security credits HTTPS plus the
five security headers (HTTP header or meta-tag equivalent, so hosts
like GitHub Pages that cannot set headers are not structurally
penalised), content scales with visible body words or interactive/
media element depth (app and showcase pages carry little prose),
functionality is a sum of render/console/mobile/broken-asset
sub-checks, and metadata splits required vs optional fields. Caps: no documentation URL and no
repository URL caps the total at 69; additionally no contact caps it
at 59. Bands: 85+ auto-approve, 70–84 manual review, 60–69 request
corrections, <60 reject/quarantine. Hard fails (malware, phishing,
deceptive redirect, dangerous download) block publication regardless
of score.
"""
import argparse
import json

WEIGHTS = {
    "website_accessibility": 20,
    "security_https": 15,
    "content_quality": 20,
    "documentation": 15,
    "functionality": 15,
    "metadata_completeness": 10,
    "trust_consistency": 5,
}

HARD_FAILS = {
    "malware_detected", "phishing_detected", "deceptive_redirect",
    "dangerous_download", "ssrf_attempt",
}

SECURITY_HEADER_COUNT = 5
SECURITY_HEADERS = {
    "content-security-policy", "strict-transport-security",
    "x-content-type-options", "x-frame-options", "referrer-policy",
}


def decision_for_score(score):
    if score >= 85:
        return "auto_approve"
    if score >= 70:
        return "manual_review"
    if score >= 60:
        return "request_corrections"
    return "reject"


def _security_headers_present(http_result, browser_result=None):
    """How many of the five security policies were present (0–5).

    A policy counts whether it arrived as an HTTP header or as a
    meta-tag equivalent recorded by the browser inspector — hosts
    like GitHub Pages cannot set custom headers, so meta policies
    are their only route to this credit.
    """
    browser_result = browser_result or {}
    meta = {str(m).strip().lower()
            for m in browser_result.get("meta_security") or []}
    meta &= SECURITY_HEADERS
    present = http_result.get("security_headers")
    if isinstance(present, dict) and present:
        names = {str(k).strip().lower() for k in present} & SECURITY_HEADERS
        return min(SECURITY_HEADER_COUNT, len(names | meta))
    missing = http_result.get("missing_security_headers")
    if isinstance(missing, list):
        missing_names = {str(m).strip().lower() for m in missing}
        present_names = SECURITY_HEADERS - missing_names
        count = len(present_names | meta)
        # The missing list also bounds the count (meta policies can
        # cover a missing header, nothing else can).
        cap = SECURITY_HEADER_COUNT - len(missing_names - meta)
        return max(0, min(SECURITY_HEADER_COUNT, count, cap))
    return len(meta)


def _security_score(http_result, browser_result=None):
    """HTTPS base 0.7 + up to 0.3 for security policies present.

    Plain HTTP that at least returns 200 scores 0.3; anything else 0.
    """
    if http_result.get("https_ok"):
        headers = _security_headers_present(http_result, browser_result)
        return 0.7 + 0.3 * (headers / SECURITY_HEADER_COUNT)
    if http_result.get("http_status") == 200:
        return 0.3
    return 0.0


def _content_tier(words):
    """Content credit by visible word count."""
    if not words:
        return 0.0
    if words < 50:
        return 0.2
    if words < 150:
        return 0.4
    if words < 400:
        return 0.6
    if words < 1000:
        return 0.8
    return 1.0


def _interactive_tier(elements):
    """Content credit by interactive + media element count.

    App/tool/showcase pages are deep in controls or media rather than
    prose. Capped at 0.8: interactivity alone never earns full
    content credit — that still takes real visible depth of words.
    """
    if not elements or elements < 3:
        return 0.0
    if elements < 10:
        return 0.4
    if elements < 25:
        return 0.6
    return 0.8


def _content_score(browser_result):
    # Bot-check pages are not the site: when the browser was shown one,
    # the plain HTTP fetch's word count is the content evidence instead
    # — the site is real, the challenge is just in front of it.
    if browser_result.get("bot_challenge"):
        return _content_tier(browser_result.get("http_content_words") or 0)
    if (not browser_result.get("rendered")
            or browser_result.get("empty_page")
            or browser_result.get("placeholder")):
        return 0.0
    elements = ((browser_result.get("interactive_elements") or 0)
                + (browser_result.get("media_elements") or 0))
    interactive = _interactive_tier(elements)
    words = browser_result.get("body_words")
    if words is None:
        # Older inspection results carry no word count; a clean render
        # earns half credit rather than full or nothing.
        return max(0.5, interactive)
    return max(_content_tier(words), interactive)


def _functionality_score(browser_result):
    # Through a bot challenge, JS could not be verified: partial only.
    if browser_result.get("bot_challenge"):
        return 0.5
    score = 0.0
    if browser_result.get("rendered"):
        score += 0.5
    if not browser_result.get("console_errors"):
        score += 0.2
    if browser_result.get("mobile_ok"):
        score += 0.15
    if (not browser_result.get("broken_images")
            and not browser_result.get("broken_links")):
        score += 0.15
    return round(score, 2)


def _has_contact(metadata):
    return bool(metadata.get("contact") or metadata.get("contact_email")
                or metadata.get("agent_human_contact"))


def _metadata_score(metadata):
    """Required fields are half the component, optional fields half."""
    filled = sum(1 for f in ("name", "website", "description",
                             "category", "creator") if metadata.get(f))
    optional = sum(1 for f in ("documentation", "repository", "pricing")
                   if metadata.get(f))
    if _has_contact(metadata):
        optional += 1
    return (filled / 5.0) * 0.5 + (optional / 4.0) * 0.5


def score_inspection(http_result, browser_result, doc_result, metadata):
    """Score component results (each 0.0–1.0) into a 0–100 total + decision.

    http_result / browser_result / doc_result are the dicts produced by the
    inspectors; metadata is the normalised submission dict. Missing data
    scores 0 for that component rather than raising. The result carries
    ``caps_applied`` (caps that actually reduced the total) and
    ``uncapped_score``.
    """
    http_result = http_result or {}
    browser_result = browser_result or {}
    doc_result = doc_result or {}
    metadata = metadata or {}

    components = {}
    components["website_accessibility"] = 1.0 if http_result.get("http_status") == 200 and http_result.get("dns_ok") else 0.0
    components["security_https"] = _security_score(http_result, browser_result)
    text_len = 0
    if doc_result.get("documentation"):
        text_len = doc_result["documentation"].get("word_count", 0)
    components["content_quality"] = _content_score(browser_result)
    components["documentation"] = 1.0 if text_len >= 200 else (0.5 if text_len > 0 else 0.0)
    components["functionality"] = _functionality_score(browser_result)
    components["metadata_completeness"] = _metadata_score(metadata)
    # Trust: submission flags ("open source", "has a public API", …) are
    # just metadata, not a reason to distrust a project — they used to
    # zero this component for any flagged submission. Trust is full
    # unless a hard fail was recorded (handled below via the decision).
    components["trust_consistency"] = 1.0
    total = round(sum(components[k] * WEIGHTS[k] for k in WEIGHTS), 2)
    uncapped = total
    # Caps: a listing with nowhere to read more (no docs, no repo) can
    # never reach manual review; with no contact either, it is rejected
    # outright however polished the demo page is.
    caps_applied = []
    if not metadata.get("documentation") and not metadata.get("repository"):
        if total > 69:
            caps_applied.append(
                "capped at 69: no documentation URL and no repository URL")
            total = 69.0
        if not _has_contact(metadata) and total > 59:
            caps_applied.append(
                "capped at 59: no documentation URL, no repository URL "
                "and no contact")
            total = 59.0
    hard_fails = sorted(set(metadata.get("hard_fail_flags") or []) & HARD_FAILS)
    decision = "reject" if hard_fails else decision_for_score(total)
    return {
        "score": total,
        "uncapped_score": uncapped,
        "caps_applied": caps_applied,
        "components": {k: round(v, 2) for k, v in components.items()},
        "weights": dict(WEIGHTS),
        "decision": decision,
        "hard_fails": hard_fails,
    }


def main():
    parser = argparse.ArgumentParser(description="Score an inspection from JSON files.")
    parser.add_argument("--issue", default="")
    parser.add_argument("--http", default="")
    parser.add_argument("--browser", default="")
    parser.add_argument("--docs", default="")
    parser.add_argument("--metadata", default="{}")
    args = parser.parse_args()

    def load(path):
        if not path:
            return {}
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    result = score_inspection(load(args.http), load(args.browser),
                              load(args.docs), json.loads(args.metadata))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    main()
