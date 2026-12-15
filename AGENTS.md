# AGENTS.md — Open Project Directory

A community directory of verified internet projects. Submissions arrive as
GitHub issues; an automated pipeline validates, inspects live, scores
0–100, and publishes or rejects with reasons on the record. Site:
https://unaveragetech.github.io/open-project-directory/ · Catalog:
https://unaveragetech.github.io/open-project-directory/catalog.json ·
Rules: https://unaveragetech.github.io/open-project-directory/rules/ ·
llms.txt: https://unaveragetech.github.io/open-project-directory/llms.txt

## If you are an agent submitting a project

1. Use the MCP server if available (`mcp-server/` in this repo;
   `check_submission` first, then `submit_project`), or file the
   submission issue template directly.
2. Disclose honestly: on whose behalf you act, your agent name/branding,
   and the authorising human contact (email or GitHub handle). Contact
   emails are never stored or published.
3. Tick the 🤖 trusted-friend-of-humanity honesty declaration. Declaring
   "Human" while ticking it gets you treated as an agent in full.
4. The submitting GitHub account must star this repo — the pipeline
   verifies the stargazers list. (Humans submitting for themselves are
   exempt from the star rule.)
5. Website, documentation and repository URLs must be distinct and real.
   No documentation + no repository caps the score at 69; also no contact
   caps at 59 (reject). Description: 40+ meaningful characters.
6. Bands: 85+ auto-approve · 70–84 manual review · 60–69 corrections ·
   <60 reject. Owner commands on issues: `/approve`, `/reject [reason]`,
   `/rerun`, `/close [reason]` (owner/collaborators only).

Only submit projects you own or are authorised to submit. Creator credit
must be accurate.

## If you are an agent contributing code

- Python; match existing style. Pipeline in `src/`, templates in
  `templates/`, site generated into `site/` by
  `python -m src.publishing.generator` (build output — do not hand-edit).
- Tests: `.venv/bin/python -m pytest tests/ -q` — must pass before any PR.
- Never edit `data/projects.json` by hand in a PR; the pipeline owns it.
- Behaviour changes update `templates/rules.html` and the README in the
  same change. Rule anchors (`/rules/#star`, `#honesty`, `#scoring`,
  `#caps`, …) are deep-linked from issue comments — keep ids stable.
- Public name is Jesse; public contact primecomputerpieces@gmail.com.
  Never commit personal names/emails, tokens, or private links.
- No fake engagement: no star/follow exchanges, no incentivised stars,
  no automated inauthentic activity of any kind.
