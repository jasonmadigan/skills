# skills

Claude Code plugin by Jason Madigan.

## Skills

| Skill | Description |
|-|-|
| `cvss-calibrator` | Challenge CVSS metric values against what a bug bounty PoC actually proved (HackerOne CVSS 3.0, CVSS 3.1, CVSS 4.0) |
| `external-contribs` | Find external issues/PRs in a GitHub org that need attention |
| `gdoc-sync` | Sync a markdown file with one tab of a Google Doc, editing in place so comments on untouched text survive |
| `irish-british-humour` | Write casual or technical prose in a dry Irish or British comedic voice |
| `pr-triage` | Sort a repo's open PRs by origin, apply neutral `triage/*` labels and print a private maintainer report |
| `rhcl-upstream-tracing` | Map Red Hat Connectivity Link (RHCL) releases to upstream Kuadrant versions, plan console plugin releases and trace what a release shipped |
| `scope-fit-review` | Judge whether an issue or PR fits a project's scope and direction, with cited evidence |

## Install

```
/plugin marketplace add jasonmadigan/skills
/plugin install jasonmadigan
```

Then:

```
/jasonmadigan:cvss-calibrator score this finding: <write-up or PoC summary>
/jasonmadigan:external-contribs Kuadrant
/jasonmadigan:gdoc-sync push notes.md to https://docs.google.com/document/d/<id>/edit as you@example.com
/jasonmadigan:irish-british-humour write a leaving card for a colleague
/jasonmadigan:pr-triage --dry-run
/jasonmadigan:rhcl-upstream-tracing which console plugin versions ship in RHCL 1.5?
/jasonmadigan:scope-fit-review https://github.com/<owner>/<repo>/pull/<number>
```

## Prerequisites

- `external-contribs`: `gh` (GitHub CLI), authenticated, and `jq`
- `gdoc-sync`: `uv`, and a [workspace-mcp](https://workspacemcp.com/) OAuth token for the Google account in `~/.google_workspace_mcp/credentials/<email>.json` (or `WORKSPACE_MCP_CREDENTIALS_DIR`). Without the Drive scope it cannot warn about comments a push would orphan
- `pr-triage`: Python 3.10+ and `gh`, authenticated, run from a checkout of the repo. Without `--dry-run` it creates and applies `triage/*` labels, so it needs permission to label PRs there
- `rhcl-upstream-tracing`: `gh`, authenticated, plus `curl` and `python3` for the Red Hat catalogue and lifecycle APIs. Jira changes need Jira credentials or an Atlassian MCP server
- `scope-fit-review`: `gh`, authenticated, for precedent searches. Without it, it reads a local checkout and the PR's `.patch`
