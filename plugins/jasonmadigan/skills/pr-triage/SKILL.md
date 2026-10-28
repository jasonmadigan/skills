---
name: pr-triage
description: >
  Classify and label open PRs by origin (maintainer issue, self-filed, no issue, duplicate,
  superseded, stale). Applies neutral public labels and prints a private maintainer report with
  gaming analysis. Use when drowning in external PRs and need to sort signal from noise.
argument-hint: "[--dry-run]"
---

# PR Triage

Run `triage.py` to classify open PRs, then format the report and optionally apply labels.

## Step 1: Run the script

From a checkout of the repo being triaged, run the bundled script:

```bash
python3 "${CLAUDE_SKILL_DIR}/triage.py"
```

Capture stdout as JSON. If exit code is non-zero, report the error from stderr and stop.

## Step 2: Parse and check

Parse the JSON output. If `summary.external_triaged` is 0, say "no external PRs to triage" and stop.

## Step 2.5: Contributing compliance (done by you, not the script)

Fetch the repo's CONTRIBUTING.md:

```bash
gh api repos/$REPO/contents/CONTRIBUTING.md --jq .content | base64 -d
```

If it exists, read through it and extract rules about:
- Issue linking requirements
- PR size guidelines
- Test requirements
- Documentation requirements
- Commit message format (conventional commits, sign-off, etc.)

Then check each external PR from the JSON against these rules. Use the PR's `categories`, `diff_stats`, and `areas_touched` fields to assess compliance. Include violations in the CONTRIBUTING.md COMPLIANCE section of the report.

If no CONTRIBUTING.md exists (404), say "no CONTRIBUTING.md found in repo" and skip.

## Step 2.6: Gaming signal analysis (done by you, not the script)

Analyse the `author_breakdown` and `prs` data from the JSON to identify:

**Self-filers:** authors who created issues then immediately opened PRs against them. Fine occasionally, suspicious if it's their only pattern. Look at each author's `self_filed` count relative to `has_issue` count.

**Spray patterns:** authors with many open PRs but few/no merged. Look at `prs` count in author_breakdown. Cross-reference with the merged PR data: if an author has 3+ open PRs and zero or near-zero merges, flag it.

**Volume without engagement:** PRs where `updated` is within ~30 minutes of `created` and the PR is 7+ days old. The author opened it and never came back.

**Potential AI slop:** PRs with generic conventional commit titles (short, formulaic) from authors with zero prior merges. Cross-reference title patterns with author merge history from author_breakdown.

These are signals, not accusations. Frame as patterns to investigate.

## Step 3: Apply labels (skip if --dry-run)

If the user passed `--dry-run`, skip to Step 4.

First, ensure all labels from `labels_needed` exist. Create any missing ones:

```bash
gh label create "triage/has-issue" --repo $REPO --description "PR links to an existing issue" --color "0e8a16" --force
gh label create "triage/needs-issue" --repo $REPO --description "PR needs a linked issue" --color "cfd3d7" --force
gh label create "triage/duplicate" --repo $REPO --description "Duplicate or competing PR" --color "e4e669" --force
gh label create "triage/superseded" --repo $REPO --description "Linked issue already resolved" --color "e4e669" --force
gh label create "triage/stale" --repo $REPO --description "No activity for 30+ days" --color "cfd3d7" --force
```

Then for each PR in `prs`:
- Add labels from `labels_to_add` (skip if empty)
- Remove labels from `labels_to_remove` (skip if empty)
- Batch: `gh pr edit $NUMBER --repo $REPO --add-label "a,b" --remove-label "c"`

Never post comments on PRs. Never close PRs. Label only.

## Step 4: Print the report

Format the JSON into this exact structure. **All PR and issue references must be clickable
markdown links** using `[#N](url)` format. The JSON provides `url`/`pr_url` for PRs and
issue URLs in `linked_issues[].url` and `superseded[].issue.url`. Use those directly.

```
PR TRIAGE REPORT: $repo
Date: $date
Mode: [live | dry-run]
Core team: @user1, @user2, ...

SUMMARY
  Total open PRs: N
  External PRs triaged: N
  Has maintainer issue: N
  Has external issue: N
  Self-filed issue: N
  No issue: N
  Duplicate: N
  Complementary: N
  Superseded: N
  Stale: N

ISSUE FOCUS (where external effort is concentrating)
  By area:
    | Area | PRs | % |
    |-|-|-|
    | area/security | 5 | 18% |

  By type:
    | Type | PRs | % |
    |-|-|-|
    | bug | 12 | 44% |

  Uncategorised: N issues have no area/type labels

CONTRIBUTING.md COMPLIANCE
  (output from Step 2.5)
  Rules found: [list of rules you extracted from CONTRIBUTING.md]

  Violations:
    [#N](url) by @author:
      - [rule violated]: [detail]

  (If no CONTRIBUTING.md exists, say "no CONTRIBUTING.md found in repo" and skip violations)

PR VALUE ASSESSMENT (sorted by priority score, descending)
  | PR | Author | Size | Lines | Areas Touched | Score |
  |-|-|-|-|-|-|
  | [#1066](https://github.com/OWNER/REPO/pull/1066) | @user | M | +45/-12 | broker, tests | 70 |

LABELS APPLIED
  (list each [#N](url) -> labels added/removed, or "dry-run, no changes" if --dry-run)

DUPLICATE / COMPETING GROUPS
  $key:
    - [#A](url) by @author (opened DATE)
    - [#B](url) by @author (opened DATE)
    Recommendation: $recommendation
    Reason: $recommendation_reason

COMPLEMENTARY (multiple PRs for one issue, different concerns)
  $key:
    - [#A](url) by @author (areas: X, Y)
    - [#B](url) by @author (areas: Z, W)
    Note: different files, likely complementary fixes

SUPERSEDED
  [#N](pr_url) by @author: issue [#M](issue_url) was closed

STALE
  [#N](pr_url) by @author: last activity DATE (N days ago)

PER-AUTHOR BREAKDOWN (external contributors only)
  | Author | PRs | Has Issue | Self-Filed | No Issue | Stale | First PR |
  |-|-|-|-|-|-|-|
  | @user | 5 | 1 | 3 | 1 | 2 | 2024-01-15 |

GAMING SIGNALS (internal only, never share publicly)
  (output from Step 2.6: your own analysis of author_breakdown and PR data)

  Self-filers:
    - @user: N of M PRs are self-filed

  Spray patterns:
    - @user: N open, M merged (N:M)

  Volume without engagement:
    - [#N](url) by @user (created DATE): never came back

  Potential AI slop:
    - [#N](url) by @user (M prior merges): generic CC title "..."

  (if no notable patterns in any category, say "no notable patterns")

RECOMMENDED ACTIONS
  | PR | Author | Size | Score | Action | Reason |
  |-|-|-|-|-|-|
  | [#N](url) | @user | M | 70 | review | has maintainer issue, recent |
  | [#N](url) | @user | S | 30 | close-as-duplicate | same issue as [#M](issue_url) |
  | [#N](url) | @user | L | 10 | close-as-superseded | issue [#M](issue_url) already fixed |
  | [#N](url) | @user | XS | 20 | request-issue-link | no linked issue |
  | [#N](url) | @user | M | 0 | ignore-for-now | stale, no issue, no engagement |
```

### Report rules

- **All PR/issue numbers must be clickable links** using `[#N](url)` markdown format
- Use markdown tables with minimal separators (`|-|-|`)
- Sort recommended actions by priority: review, close-as-duplicate, close-as-superseded, request-issue-link, ignore-for-now
- Be specific in reasons: cite PR and issue numbers as clickable links
- The gaming signals section is analysis, not accusation. Frame as patterns to investigate
- If a section has no entries, say "none" and move on
- If there are no gaming signals at all, say "no notable patterns"
