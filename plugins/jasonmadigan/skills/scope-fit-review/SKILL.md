---
name: scope-fit-review
description: Evaluate whether a GitHub/GitLab issue or pull request fits the scope, goals, and direction of a project, producing an evidence-backed fit assessment for a maintainer. Use this skill whenever the user asks if a PR or issue "fits", "belongs", "is in scope", "aligns with the roadmap", "should be accepted", "feels off", or asks to triage incoming contributions against the project's purpose. Also use it when a maintainer expresses doubt about a contribution's direction even if they don't use the word "scope".
---

# Scope Fit Review

Help a maintainer judge whether an issue or PR fits the project's purpose and direction. The output is a recommendation with cited evidence, not a verdict. The maintainer decides; never close, comment on, or label anything unless explicitly asked to.

Bias to remember: a wrong "out of scope" call discourages a legitimate contributor and is worse than a wrong "in scope" call, which merely costs review time. When evidence is thin, say so and lower confidence rather than manufacturing certainty.

## Phase 1: Build the project's scope model

Before looking at the contribution in detail, work out what the project *is*. Gather from whichever sources exist (skip missing ones silently):

1. **Stated purpose**: README (especially the opening paragraphs, "goals", "non-goals", "what this is not" sections), the repo description and topics, the docs site landing page.
2. **Direction**: ROADMAP files, GitHub milestones and project boards, `docs/proposals/`, ADRs, RFCs, enhancement proposals (e.g. `enhancements/`, `rfcs/`, `design/` directories), governance docs.
3. **Contribution policy**: CONTRIBUTING.md, PR/issue templates, CODEOWNERS, any triage or acceptance criteria docs.
4. **Precedent** (often the most valuable signal): search closed issues and PRs for prior scope decisions. With `gh`:
   - `gh issue list --state closed --label wontfix --limit 20` (also try labels like `out-of-scope`, `not-planned`, `declined`, `wont-do`)
   - `gh pr list --state closed --search "is:unmerged"` and look for maintainer comments explaining rejections
   - `gh search issues --repo OWNER/REPO "out of scope" --state closed`
5. **Architecture boundaries**: skim the top-level layout and any architecture docs to learn what belongs in-tree versus in a plugin, extension, operator, or sibling repo. Many "doesn't fit" cases are really "belongs one layer up or down".

Summarise the scope model in a few sentences before proceeding: core purpose, explicit non-goals, current direction, and any relevant precedent found. If the repo has no written non-goals and no rejection precedent, note that the model is inference-heavy and cap confidence at Medium.

If `gh` is unavailable, fall back to reading the repo locally (git clone or existing checkout) and fetching the PR diff via the `.patch`/`.diff` URL.

## Phase 2: Understand the contribution

For a PR:
- `gh pr view <n> --json title,body,files,additions,deletions,labels,author,comments` (or read the diff directly)
- Read the linked issue(s) if any; the motivating problem matters more than the diff
- Note the author's history with the project (`gh pr list --author <user> --state all --limit 10`). A first-time drive-by large feature reads differently from a regular contributor extending prior work. Use this as context only, never as the deciding factor.

For an issue: read the body, linked discussions, and any duplicates.

Identify: what problem does this solve, for whom, and what does the solution commit the project to (new API surface, new dependencies, new supported platforms, ongoing maintenance)?

## Phase 3: Evaluate fit

Assess each dimension explicitly. For every claim, cite the evidence (file path, doc section, issue/PR number, or quote from a maintainer comment).

1. **Problem alignment**: Is the problem one the project exists to solve, per the stated purpose? Or a real problem that belongs elsewhere?
2. **Direction alignment**: Does it move toward or against the roadmap/current proposals? Does it duplicate or conflict with in-flight work? (Check open PRs and proposals touching the same area.)
3. **Layering**: Does this belong in-tree, or in a plugin/extension/downstream integration the project already supports? Suggest the better home if one exists.
4. **Precedent**: Has something similar been accepted or declined before? Quote the maintainer reasoning if found.
5. **Commitment cost**: New public API, config surface, dependencies, or platform support that the maintainers must carry indefinitely. A small diff can be a large commitment.
6. **User match**: Does it serve the project's target users, or a niche the project has chosen not to serve?

A contribution can be well-implemented and still not fit; keep code quality out of the fit judgement except where implementation choices reveal a direction mismatch (e.g. bypassing the project's extension mechanism).

## Phase 4: Report

ALWAYS use this structure:

```
# Scope fit: <repo>#<number> (<title>)

## Verdict
<Fits | Likely fits | Unclear | Likely out of scope | Out of scope> (confidence: High/Medium/Low)

## One-line summary
<what it does and the single biggest reason for the verdict>

## Evidence
- <dimension>: <finding> (source: <file/issue/quote>)
- ...

## Precedent
<prior decisions found, or "none found">

## Questions worth asking the contributor
- <questions that would resolve the uncertainty, if any>

## Suggested next step
<e.g. "request a proposal/RFC first", "redirect to project X", "ask about Y before reviewing code", "proceed to normal code review">

## Draft response (optional)
<a short, kind, specific comment the maintainer could adapt: thank the contributor, state the scope reasoning with links, and offer the alternative home if one exists>
```

Rules for the report:
- Every evidence bullet must have a source. No source, no bullet.
- "Unclear" is a legitimate verdict; prefer it over a confident guess.
- The draft response must never sound dismissive: name what is good about the contribution, explain the scope reasoning with links to the project's own docs/precedent, and where possible point to where the work *would* fit.
- If the project's own scope documentation is the real problem (no non-goals written down, contradictory docs), say so as a finding. The fix may be a docs PR, not a rejection.

## Example

Input: "Does PR 1423 fit? It adds a built-in Redis rate limiter to our gateway project."

Output (abridged):

```
# Scope fit: acme/gateway#1423 (Add built-in Redis rate limiter)

## Verdict
Likely out of scope (confidence: High)

## Evidence
- Problem alignment: rate limiting is in scope (README "Features" lists rate limiting)
- Layering: project delegates rate-limit backends to plugins (docs/architecture.md: "backends are provided via the plugin API, the core ships none")
- Precedent: #987 (Memcached backend) was declined with "backends live in gateway-plugins" (maintainer comment, 2025-03-12)
- Commitment cost: adds redis client as a core dependency; core currently has zero storage dependencies (go.mod)

## Suggested next step
Redirect to acme/gateway-plugins; the feature itself is wanted there (#1102 is an open request for a Redis backend).
```
