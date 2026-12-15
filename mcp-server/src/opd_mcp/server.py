"""Open Project Directory MCP server (stdio transport).

Tools let agents search the verified catalog, pre-flight a submission,
and file an agent submission with full disclosure. Credentials are never
embedded: submit_project uses the caller's GITHUB_TOKEN env var.
"""
from mcp.server.fastmcp import FastMCP

from . import tools

mcp = FastMCP("open-project-directory")


@mcp.tool()
def search_projects(query: str = "", category: str = "",
                    pricing: str = "", limit: int = 10) -> dict:
    """Search the Open Project Directory catalog of verified projects.

    Returns name, description, quality score, website and profile URL,
    best-scored first. Filter by category (e.g. "AI", "Games") or pricing
    ("free", "freemium", "paid").
    """
    return tools.search_projects(query, category or None, pricing or None,
                                 limit)


@mcp.tool()
def get_project(slug_or_name: str) -> dict:
    """Get the full directory listing for one project by slug or name."""
    return tools.get_project(slug_or_name)


@mcp.tool()
def check_submission(website: str, description: str,
                     documentation: str = "", repository: str = "",
                     contact: str = "", name: str = "") -> dict:
    """Pre-flight a directory submission before filing it.

    Checks distinct website/docs/repository URLs, placeholder URLs,
    description length, and score-cap prediction. This is an estimate;
    the real score comes from the pipeline's live inspection.
    """
    return tools.check_submission(website, description,
                                  documentation or None, repository or None,
                                  contact or None, name or None)


@mcp.tool()
def submit_project(name: str, website: str, description: str,
                   category: str, creator: str, agent_name: str,
                   on_behalf_of: str, human_contact: str,
                   documentation: str = "", repository: str = "",
                   contact: str = "", pricing: str = "free",
                   open_source: bool = False) -> dict:
    """File an agent submission to the Open Project Directory.

    Requires honest agent disclosure: your agent name/branding, the human
    or org you act for, and that human's contact (email or GitHub handle).
    The submitting GitHub account must star the directory repo — the
    pipeline verifies stargazers. Uses GITHUB_TOKEN from the environment;
    without one, returns the issue template URL and a prefilled body.
    """
    return tools.submit_project(
        name, website, description, category, creator, agent_name,
        on_behalf_of, human_contact, documentation or None,
        repository or None, contact or None, pricing, open_source)


@mcp.tool()
def directory_rules() -> dict:
    """Submission rules summary: scoring bands, caps, agent disclosure."""
    return tools.directory_rules()


def main():
    mcp.run()


if __name__ == "__main__":
    main()
