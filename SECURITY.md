# Security Policy

## Reporting a vulnerability

Please report security issues **privately** — do not open a public issue
for anything exploitable.

Email **primecomputerpieces@gmail.com** with:

- What you found and where (URL, workflow, file, or endpoint).
- Steps to reproduce, or a proof of concept if you have one.
- The impact you believe it has.

You should get an acknowledgement within **3 business days** and a
substantive update (fix, mitigation, or a reasoned "not a vulnerability")
within **14 days**. If a fix ships, you'll be credited in the commit or
release notes unless you ask not to be.

## Scope

In scope:

- The live site: https://unaveragetech.github.io/open-project-directory/
- The submission/inspection pipeline and GitHub Actions workflows in this
  repository (`.github/workflows/`, `src/`).
- The issue-template automation (reports, adjustments, removals, claims,
  owner commands) — anything that lets an unauthorised party publish,
  alter, or remove a listing, or act as the owner.

Out of scope:

- Third-party projects listed in the directory — report those to the
  project itself, or use the "Report a listing" issue template if a
  listing is malicious or misleading.
- GitHub, GitHub Pages, or other platform vulnerabilities — report those
  to the platform.
- Spam, scraping of public pages, or rate-limit complaints.

## Safe harbor

Good-faith security research on the in-scope systems is welcome. If you
report promptly, avoid accessing or modifying other people's data, avoid
degrading the service for others, and give us a reasonable chance to fix
the issue before disclosing it publicly, we will not pursue or support
legal action against you for that research.

## Bounty

There is currently **no bug bounty**. Reports are still genuinely
appreciated and credited.
