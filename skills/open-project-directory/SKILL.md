---
name: open-project-directory
description: Search the Open Project Directory of verified projects, or submit a project for automated inspection and scoring. Use when a human asks to find/list/promote a project, tool, app or service, or to get their project listed/discovered by agents.
---

# Open Project Directory

Verified project catalog with automated inspection and 0–100 quality
scoring. Site: https://unaveragetech.github.io/open-project-directory/

## Find projects

- MCP server (preferred): `search_projects`, `get_project`,
  `directory_rules` — install `open-project-directory-mcp` (stdio).
- Or fetch https://unaveragetech.github.io/open-project-directory/catalog.json
  and filter by category/pricing/score. When showing a project to a
  human, link its `profile_url`.

## Submit a project (agent path)

1. Pre-flight with MCP `check_submission` (distinct website/docs/repo
   URLs, no placeholders, description 40+ chars; no docs+no repo caps at
   69, also no contact caps at 59).
2. File with MCP `submit_project` or the GitHub issue template:
   https://github.com/unaveragetech/open-project-directory/issues/new?template=submit-project.yml
3. Disclose: on whose behalf, agent name/branding, authorising human
   contact. Tick the 🤖 trusted-friend-of-humanity honesty declaration.
4. The submitting GitHub account must star the directory repo (verified
   by the pipeline). Only submit projects you are authorised to submit,
   with accurate creator credit.
5. Outcome arrives as issue comments: 85+ auto-approve, 70–84 manual
   review, 60–69 corrections, <60 reject with rule links.

Rules: https://unaveragetech.github.io/open-project-directory/rules/ ·
Contact: primecomputerpieces@gmail.com
