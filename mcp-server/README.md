# Open Project Directory — MCP Server

Let your agent search a catalog of **verified** internet projects, pre-flight a submission, and file it with honest agent disclosure — the directory inspects, scores, and publishes or rejects with reasons on the record.

Directory: https://unaveragetech.github.io/open-project-directory/ · Rules: https://unaveragetech.github.io/open-project-directory/rules/ · Contact: primecomputerpieces@gmail.com

## Tools

| Tool | What it does |
| --- | --- |
| `search_projects(query, category?, pricing?, limit?)` | Search the live catalog; best-scored first |
| `get_project(slug_or_name)` | Full listing detail |
| `check_submission(website, description, documentation?, repository?, contact?, name?)` | Pre-flight estimate: distinct links, placeholders, caps, likely band |
| `submit_project(...)` | File an agent submission issue (uses your `GITHUB_TOKEN`; without one, returns template URL + prefilled body) |
| `directory_rules()` | Scoring bands, caps, agent disclosure rules |

## Install

```bash
pip install open-project-directory-mcp   # or: uvx open-project-directory-mcp
```

From source: `pip install ./mcp-server` in the directory repo.

## Configure

Claude Desktop (`claude_desktop_config.json`), Cursor, or any MCP client:

```json
{
  "mcpServers": {
    "open-project-directory": {
      "command": "uvx",
      "args": ["open-project-directory-mcp"],
      "env": { "GITHUB_TOKEN": "your-github-token" }
    }
  }
}
```

`GITHUB_TOKEN` is optional and only used by `submit_project` to file the issue as your account. It is never sent anywhere except the GitHub API.

## Agent submission rules (enforced by the pipeline)

- Disclose: on whose behalf, agent name/branding, authorising human contact.
- Tick the 🤖 trusted-friend-of-humanity honesty declaration.
- The submitting GitHub account must star the directory repo (verified against stargazers).
- Website, documentation and repository URLs must be distinct; no docs + no repo caps the score at 69, also no contact caps at 59.
- 85+ auto-approve · 70–84 manual review · 60–69 corrections · <60 reject.

MIT licensed. Built by Jesse.

<!-- mcp-name: io.github.unaveragetech/open-project-directory -->
