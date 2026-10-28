---
name: cvss-calibrator
description: Use when scoring a vulnerability for a bug bounty report, filling in a HackerOne severity or CVSS vector string, choosing base metric values (Attack Vector, Attack Complexity, Privileges Required, Scope, C/I/A), or when a submission has been downgraded, disputed, or rejected over severity. Covers HackerOne custom CVSS 3.0, standard CVSS 3.1, and CVSS 4.0.
---

# CVSS Calibrator

## Overview

The arithmetic is never the problem. Any calculator computes a vector correctly. Reports get downgraded because the metric VALUES are indefensible, not because the maths is wrong.

This skill is an interrogator, not a calculator. Its job is to push back on the metric values researchers habitually inflate, and to force every value down to what a working PoC actually proved. **If you finish a scoring pass without having challenged at least one proposed metric, you are not using this skill.**

Core rule: **score the reasonable worst case backed by a working PoC, never the theoretical ceiling.** Every value must survive a sceptical triager who will read the PoC and lower anything you cannot back.

## When to use

- Building a CVSS vector for a new finding
- Filling the severity field on a HackerOne submission
- A submission was downgraded, disputed, or rejected on severity
- Deciding between two metric values you are unsure about

Not for: the final arithmetic (use the linked calculators), or programme-eligibility questions.

## Step 0: establish scoring context (ask before scoring)

Never score before you know the target's system. Ask the researcher:

1. Which system does the programme use: HackerOne custom CVSS 3.0, standard CVSS 3.1, or CVSS 4.0? The default varies by programme, so check the report form.
2. Does the affected asset carry a maximum-severity cap? A cap overrides the computed vector regardless of metrics.
3. Does the programme policy page document deviations from HackerOne platform standards? For example, treating default-insecure configurations as out of scope, or a fixed severity for a bug class.

These change which rules apply and can cap the outcome before a single metric is set.

## The interrogation

Walk the metrics in order. The researcher proposes, you challenge, the PoC decides. Do not accept the first answer on AV, AC, PR, UI, Scope, or Impact without running the matching challenge.

### Attack Vector (AV)

| Value | Defensible when |
|-|-|
| Network | The vulnerable component itself receives the attacker's data over a network (e.g. an internet-facing API endpoint) |
| Adjacent | Needs the same physical or logical network, a MITM position, or link-local access |
| Local | Needs local access, OR the victim must open attacker-supplied content in a separate component |
| Physical | Needs physical interaction with the device |

Challenges:
- "Network" claimed: is the vulnerable component receiving the data over the network, or is a separate component (browser, mail client, file viewer) receiving it and passing it on? The latter is not Network.
- CVSS 4.0 hard rule: a bug that needs the victim to open malicious content (file, document, page) is Local, not Network, even when the file arrived via a link. Researchers pick Network because "the link travelled over the internet". Wrong. The vulnerable parser never received network data.
- If the attack path depends on a non-default deployment, expect the triager to move AV to Adjacent. Pre-empt it by proving the finding in a realistic default configuration.

### Attack Complexity (AC), plus Attack Requirements (AT) in 4.0

Challenge every AC:Low.

- AC:High is correct when success needs conditions outside the attacker's control: a race window, a MITM position, a non-default configuration, or guessing a high-entropy value.
- IDOR and object-reference bugs: UUIDs or other high-entropy identifiers push AC to High, because you cannot enumerate them. Only sequential or otherwise predictable IDs justify AC:Low. HackerOne also requires a demonstrated enumeration technique for UUID-based findings, so with no such technique the finding may be ineligible, not merely high-complexity.
- CVSS 3.1 nuance: assume a reasonable vulnerable configuration. Configuration difficulty alone does not raise AC. A genuinely unusual, attacker-uncontrolled precondition does.
- CVSS 4.0 split: AC now covers only evasion of defences (ASLR, WAF, sandbox). Preconditions moved to AT. Set AT:Present when the attack needs a specific target-side state (a race, a particular sequence, a deployment condition). Do not stack the same precondition into both AC and AT.

### Privileges Required (PR)

Challenge every PR:None.

- PR is the privilege level the attacker must already hold to reach the vulnerable function, before exploitation.
- Truly no account needed: PR:None.
- Any authenticated session needed: PR:Low. A privileged or admin role needed: PR:High.
- Pin the exact role tied to the vulnerable function, not the lowest role on the platform. Self-registration anyone can complete still counts as PR:Low if a session is required to reach the bug.

### User Interaction (UI)

Challenge every UI:None.

- UI:None only when no victim action is required at all.
- Must the victim click a link, open a file, or perform any non-trivial step? Then it is UI:Required (3.1) or UI:Passive/Active (4.0).
- CVSS 4.0: Passive means the victim performs routine activity that unknowingly triggers it. Active means the victim performs a specific deliberate interaction. A reflected XSS via a crafted link is UI:Active.

### Scope (3.x only): the most abused metric

S:Changed applies ONLY when the impact crosses a security-authority boundary. A security authority is the container that grants and manages privileges: an OS, a database, a sandbox, a VM, a browser origin.

| Verdict | Examples |
|-|-|
| S:Changed | Path traversal escaping the webroot to the host filesystem; a VM escaping to its host; XSS in a web app executing in the victim's browser (app authority to browser authority); a token or SSO service compromise that mints credentials honoured by separate downstream systems |
| S:Unchanged | An admin triggering something inside the same application; SQL injection using the app's own DB credentials (shared authority); a reverse proxy or gateway reaching unintended paths on a backend it is already authorised to call; a crash whose only effect is on that component's own users |

Force this distinction out loud. S:Changed typically adds 1 to 3 points and is the single most common reason a triager lowers a score. If you cannot name the two distinct authorities and the boundary crossed, it is S:Unchanged. CVSS 4.0 has no Scope; the same idea lives in Subsequent System impact below.

Reverse-proxy, gateway, and base-path-bypass bugs (proxy path traversal, SSRF to a host the proxy already calls) default to S:Unchanged. The proxy is already authorised to talk to that backend, so reaching more paths on the same host abuses an existing authorised channel rather than crossing a new authority the proxy was enforcing. The control that failed is the backend's own, not a boundary the vulnerable component owned. Claim S:Changed ONLY if you can both name the backend as a genuinely distinct security authority AND your PoC disclosed real content from it (secrets, internal data), not mere reachability of a path. S:Changed on reachability alone is the classic over-selection: the triager resets it to Unchanged and drops the score a band.

### Impact: the "what did you actually demonstrate" gate

Score only what the PoC proved, not what it could lead to. For every dimension, ask: what did I actually demonstrate.

CVSS 3.x (C / I / A):
- Confidentiality: High means total or large disclosure of sensitive data proven. Low means limited or non-sensitive data. None means nothing read.
- Integrity: score only modification you demonstrated.
- Availability: score only disruption you demonstrated.
- Worked example: remote disclosure of a plaintext admin password proves C:High only. It is not C:H/I:H/A:H unless you also prove the credential is live and grants command execution. "Could log in as admin" with no login shown is C:High, I:None, A:None.

CVSS 4.0 (Vulnerable System VC/VI/VA, plus Subsequent System SC/SI/SA):
- Vulnerable System: impact to the component that contains the bug.
- Subsequent System: impact to a separate security domain reached through the bug. VM to host is both. Web app XSS hitting the user's browser is Subsequent. A PDF reader corrupting files on the same OS is not Subsequent (same domain). SQLi via shared credentials is not Subsequent. A reverse proxy reaching more paths on a backend it already calls is not Subsequent (same domain, authorised channel).
- Do not populate Subsequent System to raise the score. Name the second domain or leave it None.

Down-score to proven reality: self-XSS with no delivery path, non-sensitive data reads, and unproven "could lead to" chains get scored to what was actually shown. A chain you did not execute is not impact.

## Scoring-system divergence

### HackerOne custom CVSS 3.0

- H1 folds BOTH the base and the environmental score into one displayed number, whereas first.org keeps base, temporal, and environmental separate. The H1 number can legitimately differ from a first.org base score for the identical vector.
- The environmental Security Requirements (CR / IR / AR) act as multipliers on each impact dimension: High is 1.5x, Medium is 1.0x (the default), Low is 0.5x. Setting CR:High is the mechanism that makes an H1 confidentiality-driven score exceed the equivalent first.org base. Only claim a requirement of High when the asset genuinely warrants it; a triager resets an unjustified requirement to Medium.
- Internal constants differ from a naive reading (exploitability 8.22, scope 1.08, impact bound 0.915). Do not try to reconcile the H1 number to a first.org calculator by hand.
- An asset maximum-severity cap overrides everything. The calculator clamps the final score to the cap regardless of the vector.

### Standard CVSS 3.1

- Report the base score in most cases. Keep temporal and environmental out unless the programme asks for them.
- Scope is present and decisive (see above).
- Use the first.org 3.1 calculator for the arithmetic. Your job is the values.

### CVSS 4.0

- No Scope. Impact splits into Vulnerable System (VC/VI/VA) and Subsequent System (SC/SI/SA).
- New Attack Requirements (AT) metric separates preconditions from AC.
- The Temporal group is replaced by a Threat group. Exploit Maturity (E) defaults to the worst case (scored as if actively attacked) when left unset. For a fresh finding with only a PoC, set E:P (Proof-of-Concept) to be defensible; with no public exploit, set E:U (Unreported). Leaving E unset silently inflates the score.
- Quote the nomenclature so the reader knows what the number includes: CVSS-B (base only), CVSS-BT (base plus threat), CVSS-BTE (base plus threat plus environmental).

## Output format

Produce all three, in this order:

1. Vector string, correct for the target's version (e.g. `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N` or `CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:N/VA:N/SC:N/SI:N/SA:N`).
2. Numeric score and severity band, naming the system used and any asset cap applied.
3. Per-metric justification narrative, paste-ready, one line per non-default metric, each stating the demonstrated fact that backs the value. State every demonstrated-impact assumption explicitly, for example: "C:H assumes the disclosed token is live; the PoC shows retrieval, not use."

Then add a triager-delta note: for any metric where a triager could reasonably choose a different value, state the likely alternative, the reason they would pick it, and the lower resulting score. This lets the researcher pre-empt the downgrade in the report body.

Severity bands (identical for 3.x and 4.0): None 0.0, Low 0.1 to 3.9, Medium 4.0 to 6.9, High 7.0 to 8.9, Critical 9.0 to 10.0.

## Common inflation patterns

Challenge these on sight.

| Researcher's claim | Defensible reality |
|-|-|
| "AV:Network, the link went over the internet" | If the victim must open content in a separate component, it is Local (4.0) and at least UI:Required (3.x) |
| "AC:Low" on a UUID IDOR | High-entropy IDs are AC:High and need a demonstrated enumeration technique to be eligible at all |
| "PR:None" | Does reaching the function need any session? Then PR:Low at minimum |
| "UI:None" | Did the victim have to click or open something? Then UI is Required or Active |
| "S:Changed" for an admin action inside the app | Same security authority, so S:Unchanged |
| "C:H/I:H/A:H" from one disclosure PoC | Score only the dimension you proved; the rest are None until demonstrated |
| "Critical, it could lead to RCE" | Unexecuted chains are not impact. Score what ran |
| 4.0 with E unset | Defaults to worst case. Set E:P for a PoC-only finding |

## References

Fetch these while scoring. They are the source of truth over generic recall.

CVSS master landing (all versions, plus the free self-paced training course):
- https://www.first.org/cvss/

CVSS v4.0 (current standard):
- Specification: https://www.first.org/cvss/v4.0/specification-document
- User Guide (rubrics): https://www.first.org/cvss/v4.0/user-guide
- Examples (scored CVEs): https://www.first.org/cvss/v4.0/examples
- Consumer Implementation Guide: https://www.first.org/cvss/v4.0/implementation-guide
- Calculator: https://www.first.org/cvss/calculator/4.0

CVSS v3.1 (still the most common on HackerOne):
- Landing (all v3.1 docs): https://www.first.org/cvss/v3-1/
- Specification: https://www.first.org/cvss/v3-1/specification-document
- User Guide (rubrics): https://www.first.org/cvss/v3.1/user-guide
- Examples (scored CVEs): https://www.first.org/cvss/v3.1/examples
- Calculator: https://www.first.org/cvss/calculator/3-1

HackerOne platform specifics:
- Custom CVSS 3.0: https://docs.hackerone.com/en/articles/8658659-cvss-3-0
- CVSS 3.1: https://docs.hackerone.com/en/articles/8658906-cvss-3-1
- CVSS 4.0: https://docs.hackerone.com/en/articles/10502498-cvss-4-0
- Severity overview: https://docs.hackerone.com/en/articles/8495674-severity
- Platform Standards: https://docs.hackerone.com/en/articles/8369826-detailed-platform-standards

Practical worked walkthrough (report writing plus metric selection):
- https://www.hacker101.com/resources/articles/writing_a_report_and_cvss.html
