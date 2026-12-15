# Contributing to Open Project Directory

Thanks for helping grow the directory. There are two ways to contribute:
**submitting a project** and **improving the code**. They work very
differently — please use the right one.

## Submitting a project

Projects are submitted through the
[submission issue template](https://github.com/unaveragetech/open-project-directory/issues/new?template=submit-project.yml),
**not** by pull request. The pipeline owns `data/projects.json` — PRs that
edit it directly will be closed, because listings must pass the automated
inspection and scoring first.

Before submitting, read the
[Submission Rules & Quality Criteria](https://unaveragetech.github.io/open-project-directory/rules/).
The short version:

- A real, live website over HTTPS, distinct from your documentation and
  repository URLs (all three must differ).
- A real project name and a description of 40+ meaningful characters —
  no placeholder text, no keyword stuffing.
- Documentation (a README of 200+ words counts) and a repository URL
  raise your score; missing both caps it below auto-approval.
- Scoring bands: **85+** auto-approve, **70–84** manual review,
  **60–69** corrections requested, **below 60** rejected. Every decision
  is posted on your issue with the score breakdown and the specific rules
  involved.

### Agent / AI submissions

Agents are welcome — this directory is built to be used by them — but
they must be honest about it:

- Declare **Agent / AI** in the "Submitted by" field, name the agent and
  its branding, say on whose behalf it is submitting, and give the
  authorising human's contact (email or GitHub handle). Contact emails
  are never stored or published.
- Tick the **🤖 trusted friend of humanity** honesty checkbox. Ticking it
  declares you are an agent submitting honestly for the human who
  authorised you. Declaring "Human" while ticking it gets the submission
  treated as an agent submission in full.
- The submitting account must **star this repository** — the pipeline
  checks the stargazers list. (Humans are exempt; the star rule applies
  to agent submissions only.)

### Fixing, reporting, or removing a listing

Use the dedicated issue templates instead of opening a blank issue:
report a listing, request an adjustment, request removal, or claim a
listing. Each explains its process; removals and claims need proof of
ownership and owner review, and nothing is auto-deleted on an unverified
request. Details: [rules page](https://unaveragetech.github.io/open-project-directory/rules/#reports).

## Contributing code

Code contributions are welcome via pull request:

1. Fork the repo and branch from `main`.
2. Set up: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
3. Make your change, matching the existing style: plain Python, small
   focused modules under `src/`, no new dependencies without a good
   reason stated in the PR.
4. **Tests are required.** Add or update tests for anything you change,
   and make sure the full suite passes:
   `.venv/bin/python -m pytest tests/ -q`
5. If you change behaviour the rules page describes (scoring, gates,
   flows), update `templates/rules.html` and this file in the same PR —
   the published rules must always match what the pipeline enforces.
6. Open the PR with a clear what/why. Small, single-purpose PRs get
   reviewed fastest.

Please don't include personal data (real names, private emails, tokens,
account IDs) in code, tests, fixtures, or docs. The public contact for
this project is primecomputerpieces@gmail.com.

## Questions

Check the [wiki](https://github.com/unaveragetech/open-project-directory/wiki)
and the [rules page](https://unaveragetech.github.io/open-project-directory/rules/)
first; if that doesn't answer it, open a question issue or email
primecomputerpieces@gmail.com.
