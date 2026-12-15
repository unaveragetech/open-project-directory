"""Submission quality gates: star requirement, agent/AI disclosure,
distinct non-placeholder URLs, meaningful name/description.

See src/submission/validator.py and the star check in
src/pipeline/process_issue.py.
"""
import json
import os

import yaml

from src.pipeline.process_issue import (
    GitHubClient,
    check_star,
    run_pipeline,
    submission_to_project,
)
from src.submission.parser import parse_issue_body
from src.submission.validator import validate_submission
from tests.test_pipeline import BODY, FakeClient, _catalog, _fake_inspect

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")


def _valid(**overrides):
    data = {"name": "Widget Forge", "website": "https://widgetforge.dev",
            "description": "Builds and ships small developer widgets "
                           "from the browser.",
            "category": ["AI"], "creator": "Someone",
            "submitted_by": "Human"}
    data.update(overrides)
    return data


def _agent(**overrides):
    data = _valid(submitted_by="Agent / AI",
                  agent_on_behalf_of="Widget Forge Ltd",
                  agent_name="ForgeBot",
                  agent_human_contact="Jane Doe jane@widgetforge.dev",
                  star_confirmed="- [x] I have starred the repo.",
                  trusted_friend="- [x] \U0001f916 Click if you're a "
                                 "trusted friend of humanity")
    data.update(overrides)
    return data


# --- distinct / placeholder URLs -------------------------------------------

def test_docs_url_equal_to_website_fails():
    ok, errors = validate_submission(
        _valid(documentation="https://widgetforge.dev"))
    assert not ok
    assert any("documentation URL must differ from the website URL" in e
               for e in errors)


def test_docs_url_equal_after_normalisation_fails():
    # scheme, www, trailing slash and case are all ignored.
    ok, errors = validate_submission(
        _valid(documentation="http://www.WidgetForge.dev/"))
    assert not ok
    assert any("must differ" in e for e in errors)


def test_repository_equal_to_website_or_docs_fails():
    ok, errors = validate_submission(
        _valid(repository="https://www.widgetforge.dev/"))
    assert not ok
    assert any("repository URL must differ from the website URL" in e
               for e in errors)
    ok, errors = validate_submission(_valid(
        documentation="https://docs.widgetforge.dev",
        repository="https://docs.widgetforge.dev/"))
    assert not ok
    assert any("repository URL must differ from the documentation URL" in e
               for e in errors)


def test_distinct_urls_pass():
    ok, errors = validate_submission(_valid(
        documentation="https://docs.widgetforge.dev",
        repository="https://github.com/widgetforge/widget-forge"))
    assert ok, errors


def test_placeholder_urls_rejected():
    for field, url in [
            ("website", "https://example.com"),
            ("website", "https://your-project.com"),
            ("documentation", "https://docs.example.com"),
            ("documentation", "https://widgetforge.dev/todo"),
            ("repository", "https://github.com/example/project"),
            ("website", "https://lorem-ipsum.dev")]:
        ok, errors = validate_submission(_valid(**{field: url}))
        assert not ok, (field, url)
        assert any("placeholder" in e for e in errors), (field, url, errors)


def test_non_http_url_rejected():
    ok, errors = validate_submission(_valid(documentation="ftp://files.dev"))
    assert not ok
    assert any("documentation must be a valid http(s) URL" in e
               for e in errors)


# --- name / description gates ----------------------------------------------

def test_generic_project_names_rejected():
    for name in ("My Project", "Test", "Untitled", "test project",
                 "Example", "Coming Soon"):
        ok, errors = validate_submission(_valid(name=name))
        assert not ok, name
        assert any("generic placeholder" in e for e in errors), name


def test_short_description_rejected():
    ok, errors = validate_submission(_valid(description="Does things."))
    assert not ok
    assert any("too short" in e for e in errors)


def test_placeholder_and_repeated_description_rejected():
    ok, errors = validate_submission(_valid(
        description="Lorem ipsum dolor sit amet, consectetur adipiscing "
                    "elit sed do eiusmod tempor."))
    assert not ok and any("placeholder" in e for e in errors)
    ok, errors = validate_submission(_valid(
        description="widget widget widget widget widget widget widget "
                    "widget widget widget widget widget"))
    assert not ok and any("repeated" in e for e in errors)


# --- agent/AI disclosure ----------------------------------------------------

def test_submitted_by_required():
    # New-template submission (star field present) without submitted_by.
    data = _valid(star_confirmed="- [x] I have starred the repo.")
    del data["submitted_by"]
    ok, errors = validate_submission(data)
    assert not ok
    assert any("submitted_by" in e for e in errors)


def test_legacy_submission_grandfathered():
    # Old template: neither submitted_by nor star_confirmed present.
    data = _valid()
    del data["submitted_by"]
    ok, errors = validate_submission(data)
    assert ok, errors


def test_agent_submission_with_full_disclosure_passes():
    ok, errors = validate_submission(_agent())
    assert ok, errors
    ok, errors = validate_submission(
        _agent(agent_human_contact="@janedoe"))
    assert ok, errors


def test_agent_submission_missing_each_disclosure_field_fails():
    for field, needle in [
            ("agent_on_behalf_of", "on whose behalf"),
            ("agent_name", "agent's name/branding"),
            ("agent_human_contact", "human contact")]:
        ok, errors = validate_submission(_agent(**{field: ""}))
        assert not ok, field
        assert any(needle in e for e in errors), (field, errors)


def test_agent_disclosure_placeholder_values_rejected():
    ok, errors = validate_submission(_agent(
        agent_on_behalf_of="the owner", agent_name="AI",
        agent_human_contact="Jane Doe"))
    assert not ok
    assert any("on whose behalf" in e for e in errors)
    assert any("agent's name/branding" in e for e in errors)
    # A bare name is not a contact: email or GitHub handle required.
    assert any("email address or a GitHub handle" in e for e in errors)


def test_agent_fields_without_declaration_still_require_disclosure():
    data = _valid()
    del data["submitted_by"]
    data["agent_name"] = "ForgeBot"
    ok, errors = validate_submission(data)
    assert not ok
    assert any("on whose behalf" in e for e in errors)


def test_agent_contact_email_never_stored_in_project():
    submission = dict(_agent(), slug="widget-forge")
    project, _ = submission_to_project(submission, None)
    assert project["submitted_by_agent"] == "ForgeBot"
    assert project["submitted_on_behalf_of"] == "Widget Forge Ltd"
    assert "submitted_by_handle" not in project
    assert "jane@widgetforge.dev" not in json.dumps(project)


def test_agent_github_handle_may_be_stored():
    submission = dict(_agent(agent_human_contact="Jane Doe @janedoe"),
                      slug="widget-forge")
    project, _ = submission_to_project(submission, None)
    assert project["submitted_by_handle"] == "janedoe"


def test_human_submission_has_no_agent_fields():
    project, _ = submission_to_project(
        dict(_valid(), slug="widget-forge"), None)
    assert "submitted_by_agent" not in project


AGENT_BODY = BODY.replace("### Submitted by\nHuman", """### Submitted by
Agent / AI

### On whose behalf (agent submissions)
Widget Forge Ltd

### Agent name / branding (agent submissions)
ForgeBot

### Human contact who authorised this submission (agent submissions)
Jane Doe @janedoe

### Star the directory repo (required for agent/AI submissions)
- [x] I have starred the open-project-directory repository.

### Trusted friend of humanity (agent/AI honesty check)
- [x] \U0001f916 Click if you're a trusted friend of humanity""")

# --- star requirement (agent/AI submissions only) ---------------------------

class StarClient(FakeClient):
    """FakeClient with an author login and a stargazer set."""

    def __init__(self, login="janedoe", starred=True, star_error=None,
                 **kwargs):
        super().__init__(**kwargs)
        self.login = login
        self.starred = starred
        self.star_error = star_error
        self.star_calls = 0

    def get_issue(self, number):
        issue = super().get_issue(number)
        issue["user"] = {"login": self.login}
        return issue

    def has_starred(self, login):
        self.star_calls += 1
        if self.star_error is not None:
            raise self.star_error
        return self.starred and login == self.login


def test_unstarred_submitter_is_rejected_with_star_reason(tmp_path):
    client = StarClient(starred=False)
    outcome = run_pipeline(1, AGENT_BODY, _catalog(tmp_path, []), client,
                           inspect_fn=_fake_inspect("perfect"))
    assert outcome["outcome"] == "invalid"
    assert any("star required" in e for e in outcome["errors"])
    assert client.closed and "failed" in client.labels
    assert any("star" in c.lower() for c in client.comments)


def test_starred_submitter_proceeds(tmp_path):
    client = StarClient(starred=True)
    outcome = run_pipeline(1, AGENT_BODY, _catalog(tmp_path, []), client,
                           inspect_fn=_fake_inspect("perfect"))
    assert outcome["outcome"] == "publish"


def test_star_api_failure_retries_once_and_does_not_block(tmp_path):
    client = StarClient(star_error=RuntimeError("API down"))
    outcome = run_pipeline(1, AGENT_BODY, _catalog(tmp_path, []), client,
                           inspect_fn=_fake_inspect("perfect"))
    assert outcome["outcome"] == "publish"
    assert client.star_calls == 2  # initial attempt + one retry
    assert any("star check could not reach" in c for c in client.comments)


def test_check_star_unknown_without_login_or_method():
    assert check_star(FakeClient(), "janedoe") is None
    assert check_star(StarClient(), "") is None
    assert check_star(StarClient(starred=True), "janedoe") is True
    assert check_star(StarClient(starred=False), "janedoe") is False


def test_github_client_has_starred_paginates():
    client = GitHubClient("token")
    pages = {
        1: [{"login": f"user{i}"} for i in range(100)],
        2: [{"login": "SomeoneElse"}, {"login": "JaneDoe"}],
    }
    calls = []

    def fake_request(method, path, payload=None):
        calls.append(path)
        page = int(path.rsplit("page=", 1)[1])
        return pages.get(page, [])

    client._request = fake_request
    assert client.has_starred("janedoe") is True  # case-insensitive
    assert len(calls) == 2
    assert client.has_starred("nobody") is False


def test_unchecked_star_checkbox_rejected_for_agents_only():
    # Humans never need to star: unchecked or absent both pass.
    ok, errors = validate_submission(_valid(
        star_confirmed="- [ ] I have starred the repo.",
        trusted_friend="- [ ] Click if you're a trusted friend"))
    assert ok, errors
    ok, errors = validate_submission(_valid())
    assert ok, errors
    # Agents must tick it (and actually star).
    ok, errors = validate_submission(_agent(
        star_confirmed="- [ ] I have starred the repo."))
    assert not ok
    assert any("star confirmation is unchecked" in e for e in errors)
    ok, errors = validate_submission(_agent(star_confirmed=""))
    assert not ok
    assert any("star confirmation is unchecked" in e for e in errors)


def test_agent_without_honesty_check_fails():
    ok, errors = validate_submission(_agent(
        trusted_friend="- [ ] Click if you're a trusted friend"))
    assert not ok
    assert any("honesty check" in e for e in errors)
    ok, errors = validate_submission(_agent(trusted_friend=""))
    assert not ok
    assert any("honesty check" in e for e in errors)


def test_human_declared_with_honesty_box_is_agent_in_full():
    # Ticking the honesty box declares an agent, whatever submitted_by
    # says: disclosure + star rules apply in full.
    ok, errors = validate_submission(_valid(
        trusted_friend="- [x] Click if you're a trusted friend of "
                       "humanity"))
    assert not ok
    assert any("on whose behalf" in e for e in errors)
    assert any("star confirmation is unchecked" in e for e in errors)
    # With disclosure + star supplied, the same submission passes.
    ok, errors = validate_submission(_agent(submitted_by="Human"))
    assert ok, errors


def test_human_pipeline_skips_star_api_entirely(tmp_path):
    # Unstarred human: publishes, star API never called, no note.
    client = StarClient(starred=False)
    outcome = run_pipeline(1, BODY, _catalog(tmp_path, []), client,
                           inspect_fn=_fake_inspect("perfect"))
    assert outcome["outcome"] == "publish"
    assert client.star_calls == 0
    assert not any("star check" in c for c in client.comments)


# --- template / parser wiring ------------------------------------------------

def test_issue_template_has_star_and_agent_fields():
    path = os.path.join(REPO_ROOT, ".github", "ISSUE_TEMPLATE",
                        "submit-project.yml")
    with open(path, encoding="utf-8") as fh:
        template = yaml.safe_load(fh)
    fields = {item.get("id"): item for item in template["body"]
              if item.get("id")}
    for field in ("submitted_by", "agent_on_behalf_of", "agent_name",
                  "agent_human_contact", "star_confirmed",
                  "trusted_friend"):
        assert field in fields, field
    assert fields["submitted_by"]["validations"]["required"] is True
    # Star + honesty are optional in the form (humans skip both) and
    # enforced by the pipeline for agent submissions only.
    star_option = fields["star_confirmed"]["attributes"]["options"][0]
    assert star_option.get("required") is not True
    assert "starred" in star_option["label"]
    assert "agent" in fields["star_confirmed"]["attributes"]["label"].lower()
    friend_option = fields["trusted_friend"]["attributes"]["options"][0]
    assert friend_option.get("required") is not True
    assert "trusted friend of humanity" in friend_option["label"]


def test_parser_maps_agent_and_star_fields():
    body = BODY + """
### Submitted by
Agent / AI

### On whose behalf (agent submissions)
Widget Forge Ltd

### Agent name / branding (agent submissions)
ForgeBot

### Human contact who authorised this submission (agent submissions)
Jane Doe @janedoe

### Star the directory repo (required for agent/AI submissions)
- [x] I have starred the open-project-directory repository.

### Trusted friend of humanity (agent/AI honesty check)
- [x] \U0001f916 Click if you're a trusted friend of humanity
"""
    data = parse_issue_body(body)
    assert data["submitted_by"] == "Agent / AI"
    assert data["agent_on_behalf_of"] == "Widget Forge Ltd"
    assert data["agent_name"] == "ForgeBot"
    assert data["agent_human_contact"] == "Jane Doe @janedoe"
    assert "[x]" in data["star_confirmed"]
    assert "[x]" in data["trusted_friend"]
    # The pre-rename star heading still parses (issues filed earlier).
    legacy = parse_issue_body(
        "### Star the directory repo\n- [x] I have starred it.\n")
    assert "[x]" in legacy["star_confirmed"]
