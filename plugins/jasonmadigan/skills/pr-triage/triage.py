#!/usr/bin/env python3
"""pr triage: classify open PRs by origin.

outputs structured JSON to stdout. uses gh CLI for all API calls.
requires: python 3.10+, gh CLI authenticated.
"""

import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone


# closing keywords, must precede issue ref
CLOSE_RE = re.compile(
    r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+"
    r"(?:(?P<owner>[a-zA-Z0-9._-]+)/(?P<repo>[a-zA-Z0-9._-]+))?"
    r"#(?P<num>\d+)",
    re.IGNORECASE,
)

# bare #N references anywhere in body text
ISSUE_REF_RE = re.compile(r"#(\d+)")

# full github issue URLs
ISSUE_URL_RE = re.compile(
    r"https?://github\.com/(?P<owner>[a-zA-Z0-9._-]+)/(?P<repo>[a-zA-Z0-9._-]+)"
    r"/issues/(?P<num>\d+)",
)

# conventional commit prefix to strip for title normalisation
CC_PREFIX_RE = re.compile(r"^[a-z]+(?:\([^)]*\))?:\s*", re.IGNORECASE)

BOT_SUFFIXES = ("[bot]",)

# thresholds
CORE_TEAM_THRESHOLD = 3
STALE_DAYS = 30
DUPLICATE_OVERLAP = 0.80
TRIAGE_LABELS = {
    "triage/has-issue", "triage/needs-issue", "triage/duplicate",
    "triage/superseded", "triage/stale",
}


def run_gh(*args: str) -> str:
    """run a gh CLI command, return stdout. raises on failure."""
    result = subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}...: {result.stderr.strip()}")
    return result.stdout.strip()


def gh_json(*args: str) -> list | dict:
    """run gh command expecting JSON output."""
    raw = run_gh(*args)
    if not raw:
        return []
    return json.loads(raw)


def detect_repo() -> str:
    data = gh_json("repo", "view", "--json", "nameWithOwner")
    return data["nameWithOwner"]


def fetch_open_prs(repo: str) -> list[dict]:
    return gh_json(
        "pr", "list", "--repo", repo, "--state", "open", "--limit", "300",
        "--json", "number,title,author,createdAt,body,labels,updatedAt,isDraft",
    )


def fetch_merged_prs(repo: str) -> list[dict]:
    raw = gh_json(
        "pr", "list", "--repo", repo, "--state", "closed", "--limit", "100",
        "--json", "number,title,author,mergedAt,state,body",
    )
    return [p for p in raw if p.get("mergedAt")]


def fetch_open_issues(repo: str) -> list[dict]:
    return gh_json(
        "issue", "list", "--repo", repo, "--state", "open", "--limit", "300",
        "--json", "number,author,createdAt,state,labels",
    )


def fetch_closed_issues(repo: str) -> list[dict]:
    return gh_json(
        "issue", "list", "--repo", repo, "--state", "closed", "--limit", "200",
        "--json", "number,author,createdAt,state,closedAt,labels",
    )


def fetch_labels(repo: str) -> list[str]:
    raw = gh_json("label", "list", "--repo", repo, "--json", "name", "--limit", "200")
    return [l["name"] for l in raw]


def get_author(item: dict) -> str:
    """extract login from author field, handling both dict and string forms."""
    a = item.get("author")
    if isinstance(a, dict):
        return a.get("login", "")
    if isinstance(a, str):
        return a
    return ""


def is_bot(login: str) -> bool:
    return any(login.endswith(s) for s in BOT_SUFFIXES)


def extract_label_names(item: dict) -> list[str]:
    return [l.get("name", "") for l in (item.get("labels") or [])]


def identify_core_team(merged_prs: list[dict]) -> set[str]:
    counts: dict[str, int] = {}
    for pr in merged_prs:
        author = get_author(pr)
        if author and not is_bot(author):
            counts[author] = counts.get(author, 0) + 1
    return {a for a, c in counts.items() if c >= CORE_TEAM_THRESHOLD}


def extract_closing_issues(body: str | None, repo: str) -> list[dict]:
    """extract issue numbers from closing keywords. returns list of
    {number, cross_repo} dicts."""
    if not body:
        return []
    results = []
    repo_owner, repo_name = repo.split("/", 1)
    for m in CLOSE_RE.finditer(body):
        owner = m.group("owner")
        r = m.group("repo")
        num = int(m.group("num"))
        if owner and r:
            # cross-repo ref
            if f"{owner}/{r}" != repo:
                results.append({"number": num, "cross_repo": f"{owner}/{r}"})
                continue
        results.append({"number": num, "cross_repo": None})
    return results


def extract_body_issue_refs(body: str | None, repo: str) -> list[dict]:
    """extract issue numbers referenced in body text via #N or full URLs.
    returns list of {number, cross_repo} dicts. does not deduplicate
    against closing refs (caller handles that)."""
    if not body:
        return []
    results = []
    seen: set[tuple[int, str | None]] = set()
    repo_owner, repo_name = repo.split("/", 1)

    # full URLs first
    for m in ISSUE_URL_RE.finditer(body):
        owner = m.group("owner")
        r = m.group("repo")
        num = int(m.group("num"))
        cross = None if f"{owner}/{r}" == repo else f"{owner}/{r}"
        key = (num, cross)
        if key not in seen:
            seen.add(key)
            results.append({"number": num, "cross_repo": cross})

    # bare #N refs
    for m in ISSUE_REF_RE.finditer(body):
        num = int(m.group(1))
        key = (num, None)
        if key not in seen:
            seen.add(key)
            results.append({"number": num, "cross_repo": None})

    return results


def normalise_title(title: str) -> set[str]:
    """strip CC prefix, lowercase, split into word set."""
    t = CC_PREFIX_RE.sub("", title).lower().strip()
    words = set(re.findall(r"[a-z0-9]+", t))
    return words


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def parse_date(s: str | None) -> datetime | None:
    if not s:
        return None
    # gh outputs ISO 8601
    s = s.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None


def days_ago(dt: datetime | None, now: datetime) -> int | None:
    if not dt:
        return None
    return (now - dt).days


TYPE_LABELS = {"bug", "enhancement", "kind/bug", "kind/feature", "kind/enhancement"}


def fetch_pr_details(repo: str, pr_number: int) -> dict:
    """fetch diff stats and changed file paths for a single PR."""
    stats_raw = run_gh("api", f"repos/{repo}/pulls/{pr_number}",
                       "--jq", "{additions,deletions,changed_files}")
    stats = json.loads(stats_raw)

    files_raw = run_gh("api", f"repos/{repo}/pulls/{pr_number}/files",
                       "--jq", ".[].filename")
    file_paths = files_raw.strip().split("\n") if files_raw.strip() else []

    return {
        "additions": stats.get("additions", 0),
        "deletions": stats.get("deletions", 0),
        "changed_files": stats.get("changed_files", 0),
        "file_paths": file_paths,
    }


def fetch_all_pr_details(repo: str, pr_numbers: list[int]) -> dict[int, dict]:
    """fetch diff stats for all PRs in parallel."""
    results = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(fetch_pr_details, repo, n): n for n in pr_numbers}
        for future in as_completed(futures):
            num = futures[future]
            try:
                results[num] = future.result()
            except Exception:
                results[num] = {"additions": 0, "deletions": 0, "changed_files": 0, "file_paths": []}
    return results


def fetch_pr_comments(repo: str, pr_number: int) -> list[str]:
    """fetch comment bodies for a PR via the issues endpoint."""
    try:
        raw = run_gh("api", f"repos/{repo}/issues/{pr_number}/comments",
                     "--jq", "[.[].body]")
        if not raw:
            return []
        return json.loads(raw)
    except Exception:
        return []


def fetch_duplicate_group_comments(
    repo: str, groups: list[dict],
) -> dict[int, list[str]]:
    """fetch comments for all PRs in duplicate groups, in parallel."""
    pr_numbers = set()
    for g in groups:
        for p in g["prs"]:
            pr_numbers.add(p["number"])
    if not pr_numbers:
        return {}
    results: dict[int, list[str]] = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(fetch_pr_comments, repo, n): n for n in pr_numbers}
        for future in as_completed(futures):
            num = futures[future]
            try:
                results[num] = future.result()
            except Exception:
                results[num] = []
    return results


# signals that one PR supersedes another
SUPERSEDES_RE = re.compile(
    r"(?:supersedes?|replaces?|builds?\s+on|improves?\s+on)\s+#(\d+)",
    re.IGNORECASE,
)

# signals that a PR has known gaps from review
GAP_PHRASES = [
    "left unprotected", "not addressed", "still missing",
    "incomplete", "bypasses",
]


def analyse_duplicate_comments(
    group: dict,
    pr_comments: dict[int, list[str]],
    pr_bodies: dict[int, str],
    repo: str,
) -> tuple[str | None, str | None]:
    """analyse comments and PR bodies in a duplicate group for supersedes
    signals. returns (recommendation, reason) or (None, None) if no signal."""
    pr_nums = [p["number"] for p in group["prs"]]

    # check for explicit supersedes references in PR bodies first, then comments
    for num in pr_nums:
        texts = []
        if num in pr_bodies and pr_bodies[num]:
            texts.append(pr_bodies[num])
        texts.extend(pr_comments.get(num, []))
        for text in texts:
            m = SUPERSEDES_RE.search(text)
            if m:
                target = int(m.group(1))
                if target in pr_nums:
                    others = [p for p in pr_nums if p != target]
                    keep = others[0] if others else num
                    close_list = ", ".join(f"#{p}" for p in pr_nums if p != keep)
                    source = "body" if text == pr_bodies.get(num) else "comment"
                    return (
                        f"Keep #{keep}, close {close_list}",
                        f"#{keep} {source} states it supersedes #{target}",
                    )

    # check for gap signals in review comments
    gap_counts: dict[int, int] = {n: 0 for n in pr_nums}
    for num in pr_nums:
        for comment in pr_comments.get(num, []):
            lower = comment.lower()
            if any(phrase in lower for phrase in GAP_PHRASES):
                gap_counts[num] += 1

    # if one PR has significantly more gap signals, recommend the other
    if len(pr_nums) == 2:
        a, b = pr_nums
        if gap_counts[a] > 0 and gap_counts[b] == 0:
            return (
                f"Keep #{b}, close #{a}",
                f"#{a} has review comments flagging gaps ({gap_counts[a]} signals)",
            )
        if gap_counts[b] > 0 and gap_counts[a] == 0:
            return (
                f"Keep #{a}, close #{b}",
                f"#{b} has review comments flagging gaps ({gap_counts[b]} signals)",
            )

    return (None, None)


def extract_issue_area(labels: list[str]) -> list[str]:
    return [l for l in labels if l.startswith("area/")]


def extract_issue_type(labels: list[str]) -> list[str]:
    return [l for l in labels if l in TYPE_LABELS]


def classify_size(additions: int, deletions: int, changed_files: int) -> str:
    total = additions + deletions
    if changed_files <= 2 and total <= 10:
        return "XS"
    if changed_files <= 5 and total <= 50:
        return "S"
    if changed_files <= 15 and total <= 200:
        return "M"
    if changed_files <= 30 and total <= 500:
        return "L"
    return "XL"


def classify_areas_touched(file_paths: list[str]) -> list[str]:
    """infer areas from directory structure. uses first two path segments,
    or just the first for shallow paths."""
    areas = set()
    for p in file_paths:
        parts = p.split("/")
        if len(parts) >= 2:
            areas.add(f"{parts[0]}/{parts[1]}")
        else:
            areas.add(parts[0])
    return sorted(areas)


def detect_core_areas(merged_prs: list[dict], pr_details: dict[int, dict]) -> set[str]:
    """detect core areas dynamically from where merged PRs concentrate."""
    area_counts: dict[str, int] = {}
    for pr in merged_prs:
        details = pr_details.get(pr["number"], {})
        for area in classify_areas_touched(details.get("file_paths", [])):
            area_counts[area] = area_counts.get(area, 0) + 1
    if not area_counts:
        return set()
    # areas touched by >= 20% of merged PRs are "core"
    threshold = max(1, len(merged_prs) * 0.2)
    return {a for a, c in area_counts.items() if c >= threshold}



def calculate_priority(
    categories: list[str],
    areas_touched: list[str],
    is_draft: bool,
    author_merged_count: int,
    days_since_created: int | None,
    core_areas: set[str],
) -> int:
    score = 0

    # base by issue quality
    if "has-issue-maintainer" in categories:
        score += 40
    elif "has-issue-external" in categories:
        score += 30
    elif "self-filed" in categories:
        score += 10

    # recency
    if days_since_created is not None and days_since_created <= 7:
        score += 20

    if not is_draft:
        score += 10

    if author_merged_count > 0:
        score += 10

    if any(a in core_areas for a in areas_touched):
        score += 10

    # penalties
    if "stale" in categories:
        score -= 20
    if "superseded" in categories:
        score -= 10
    if "duplicate" in categories:
        score -= 10

    return max(0, min(100, score))


# -- issue context --

@dataclass
class IssueContext:
    authors: dict[int, str] = field(default_factory=dict)
    labels: dict[int, list[str]] = field(default_factory=dict)
    open_nums: set[int] = field(default_factory=set)
    closed_nums: set[int] = field(default_factory=set)


def build_issue_lookup(open_issues: list[dict], closed_issues: list[dict]) -> IssueContext:
    ctx = IssueContext()
    for iss in open_issues:
        n = iss["number"]
        ctx.authors[n] = get_author(iss)
        ctx.labels[n] = extract_label_names(iss)
        ctx.open_nums.add(n)
    for iss in closed_issues:
        n = iss["number"]
        ctx.authors[n] = get_author(iss)
        ctx.labels[n] = extract_label_names(iss)
        ctx.closed_nums.add(n)
    return ctx


# -- pr-issue mapping --

def build_pr_issue_maps(
    external_prs: list[dict], repo: str,
) -> tuple[dict[int, list[int]], dict[int, list[dict]], dict[int, set[str]], dict[int, list[dict]]]:
    """returns (issue_to_prs, pr_issues, pr_titles, pr_body_refs)."""
    issue_to_prs: dict[int, list[int]] = {}
    pr_issues: dict[int, list[dict]] = {}
    pr_body_refs: dict[int, list[dict]] = {}
    pr_titles: dict[int, set[str]] = {}

    for pr in external_prs:
        num = pr["number"]
        body = pr.get("body")
        closing = extract_closing_issues(body, repo)
        pr_issues[num] = closing
        pr_titles[num] = normalise_title(pr.get("title", ""))
        for iss_ref in closing:
            if not iss_ref["cross_repo"]:
                issue_to_prs.setdefault(iss_ref["number"], []).append(num)

        # body refs fallback: only when no closing refs found
        if not closing:
            body_refs = extract_body_issue_refs(body, repo)
            if body_refs:
                pr_body_refs[num] = body_refs

    return issue_to_prs, pr_issues, pr_titles, pr_body_refs


# -- single-pr classification --

def classify_single_pr(
    pr: dict,
    ctx: IssueContext,
    issue_to_prs: dict[int, list[int]],
    pr_titles: dict[int, set[str]],
    pr_details: dict[int, dict],
    core_areas: set[str],
    core_team: set[str],
    author_merged: dict[str, int],
    pr_issues: dict[int, list[dict]],
    pr_body_refs: dict[int, list[dict]],
    repo: str,
    now: datetime,
) -> dict:
    num = pr["number"]
    author = get_author(pr)
    created = parse_date(pr.get("createdAt"))
    updated = parse_date(pr.get("updatedAt"))
    closing = pr_issues.get(num, [])
    labels = extract_label_names(pr)

    categories = []
    labels_to_add = []
    labels_to_remove = []
    issue_link_type = "closing-ref"

    # find first same-repo issue
    local_issues = [c for c in closing if not c["cross_repo"]]
    cross_issues = [c for c in closing if c["cross_repo"]]

    # fallback: body-referenced issues when no closing refs
    body_refs = pr_body_refs.get(num, [])
    body_ref_locals = [r for r in body_refs if not r["cross_repo"]]
    # filter body refs to only known issues (not PR numbers)
    known_issues = ctx.open_nums | ctx.closed_nums
    body_ref_locals = [r for r in body_ref_locals if r["number"] in known_issues]

    if not local_issues and body_ref_locals:
        issue_link_type = "body-reference"
        local_issues = body_ref_locals
        # also pick up cross-repo body refs
        cross_issues = [r for r in body_refs if r["cross_repo"]]

    issue_num = local_issues[0]["number"] if local_issues else None
    issue_author = ctx.authors.get(issue_num, "") if issue_num else ""

    # classify by issue link
    if not local_issues:
        categories.append("no-issue")
        labels_to_add.append("triage/needs-issue")
    elif issue_link_type == "body-reference":
        # body refs always classify as external regardless of who filed
        categories.append("has-issue-external")
        labels_to_add.append("triage/has-issue")
    elif issue_author == author:
        categories.append("self-filed")
        labels_to_add.append("triage/needs-issue")
    elif issue_author in core_team:
        categories.append("has-issue-maintainer")
        labels_to_add.append("triage/has-issue")
    else:
        categories.append("has-issue-external")
        labels_to_add.append("triage/has-issue")

    # duplicate: same issue targeted by multiple PRs, but only if files overlap.
    # complementary PRs (different files) are not duplicates.
    if issue_num and len(issue_to_prs.get(issue_num, [])) > 1:
        competing = issue_to_prs[issue_num]
        my_files = pr_details.get(num, {}).get("file_paths", [])
        is_competing = False
        for other_num in competing:
            if other_num == num:
                continue
            other_files = pr_details.get(other_num, {}).get("file_paths", [])
            if _file_overlap(my_files, other_files) >= FILE_OVERLAP_THRESHOLD:
                is_competing = True
                break
        if is_competing:
            categories.append("duplicate")
            labels_to_add.append("triage/duplicate")
        else:
            categories.append("complementary")

    # duplicate: title overlap
    if "duplicate" not in categories:
        for other_num, other_words in pr_titles.items():
            if other_num == num:
                continue
            if jaccard(pr_titles[num], other_words) >= DUPLICATE_OVERLAP:
                categories.append("duplicate")
                labels_to_add.append("triage/duplicate")
                break

    # superseded: linked issue already closed
    if issue_num and issue_num in ctx.closed_nums:
        categories.append("superseded")
        labels_to_add.append("triage/superseded")

    # stale
    stale_d = days_ago(updated, now)
    if stale_d is not None and stale_d > STALE_DAYS:
        categories.append("stale")
        labels_to_add.append("triage/stale")

    # deduplicate labels to add
    labels_to_add = list(dict.fromkeys(labels_to_add))

    # remove stale triage labels that no longer apply
    for existing in labels:
        if existing in TRIAGE_LABELS and existing not in labels_to_add:
            labels_to_remove.append(existing)

    # don't re-add labels already present
    labels_to_add = [l for l in labels_to_add if l not in labels]

    # diff stats and derived classifications
    details = pr_details.get(num, {})
    additions = details.get("additions", 0)
    deletions = details.get("deletions", 0)
    changed_files = details.get("changed_files", 0)
    file_paths = details.get("file_paths", [])

    size = classify_size(additions, deletions, changed_files)
    areas_touched = classify_areas_touched(file_paths)

    # issue categorisation from linked issues
    pr_issue_areas = []
    pr_issue_types = []
    for iss_ref in local_issues:
        i_labels = ctx.labels.get(iss_ref["number"], [])
        pr_issue_areas.extend(extract_issue_area(i_labels))
        pr_issue_types.extend(extract_issue_type(i_labels))
    pr_issue_areas = list(dict.fromkeys(pr_issue_areas))
    pr_issue_types = list(dict.fromkeys(pr_issue_types))

    created_days = days_ago(created, now)
    priority = calculate_priority(
        categories, areas_touched, pr.get("isDraft", False),
        author_merged.get(author, 0), created_days, core_areas,
    )

    # determine action
    action, action_reason = determine_action(
        num, author, categories, issue_num, issue_to_prs, stale_d,
        issue_link_type,
    )

    return {
        "number": num,
        "url": f"https://github.com/{repo}/pull/{num}",
        "title": pr.get("title", ""),
        "author": author,
        "created": created.strftime("%Y-%m-%d") if created else "",
        "updated": updated.strftime("%Y-%m-%d") if updated else "",
        "linked_issues": [
            {"number": c["number"], "url": f"https://github.com/{repo}/issues/{c['number']}"}
            for c in local_issues
        ],
        "cross_repo_issues": [
            {"number": c["number"], "repo": c["cross_repo"],
             "url": f"https://github.com/{c['cross_repo']}/issues/{c['number']}"}
            for c in cross_issues
        ],
        "issue_author": issue_author,
        "issue_link_type": issue_link_type,
        "categories": categories,
        "labels_to_add": labels_to_add,
        "labels_to_remove": labels_to_remove,
        "current_labels": labels,
        "action": action,
        "action_reason": action_reason,
        "is_draft": pr.get("isDraft", False),
        "size": size,
        "diff_stats": {"additions": additions, "deletions": deletions, "changed_files": changed_files},
        "areas_touched": areas_touched,
        "priority_score": priority,
        "issue_areas": pr_issue_areas,
        "issue_types": pr_issue_types,
    }


# -- post-classification aggregation --

def build_author_stats(
    results: list[dict], author_merged: dict[str, int],
) -> tuple[list[dict], dict[str, dict]]:
    """build author breakdown. returns (formatted list, raw stats dict)."""
    raw: dict[str, dict] = {}
    for e in results:
        author = e["author"]
        created = parse_date(e["created"] + "T00:00:00+00:00") if e["created"] else None
        cats = e["categories"]
        if author not in raw:
            raw[author] = {
                "author": author,
                "prs": 0, "has_issue": 0, "self_filed": 0,
                "no_issue": 0, "stale": 0, "first_pr": created,
                "merged": author_merged.get(author, 0),
            }
        s = raw[author]
        s["prs"] += 1
        if "has-issue-maintainer" in cats or "has-issue-external" in cats:
            s["has_issue"] += 1
        if "self-filed" in cats:
            s["self_filed"] += 1
        if "no-issue" in cats:
            s["no_issue"] += 1
        if "stale" in cats:
            s["stale"] += 1
        if created and (s["first_pr"] is None or created < s["first_pr"]):
            s["first_pr"] = created

    formatted = []
    for s in sorted(raw.values(), key=lambda x: x["prs"], reverse=True):
        formatted.append({
            "author": s["author"],
            "prs": s["prs"],
            "has_issue": s["has_issue"],
            "self_filed": s["self_filed"],
            "no_issue": s["no_issue"],
            "stale": s["stale"],
            "first_pr": s["first_pr"].strftime("%Y-%m-%d") if s["first_pr"] else "",
        })
    return formatted, raw


def build_summary(results: list[dict], total_open: int) -> dict:
    return {
        "total_open": total_open,
        "external_triaged": len(results),
        "has_maintainer_issue": sum(1 for e in results if "has-issue-maintainer" in e["categories"]),
        "has_external_issue": sum(1 for e in results if "has-issue-external" in e["categories"]),
        "self_filed": sum(1 for e in results if "self-filed" in e["categories"]),
        "no_issue": sum(1 for e in results if "no-issue" in e["categories"]),
        "duplicate": sum(1 for e in results if "duplicate" in e["categories"]),
        "complementary": sum(1 for e in results if "complementary" in e["categories"]),
        "superseded": sum(1 for e in results if "superseded" in e["categories"]),
        "stale": sum(1 for e in results if "stale" in e["categories"]),
    }


def aggregate_issue_categories(results: list[dict]) -> dict:
    area_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    uncategorised = 0
    for e in results:
        if e["issue_areas"]:
            for a in e["issue_areas"]:
                area_counts[a] = area_counts.get(a, 0) + 1
        if e["issue_types"]:
            for t in e["issue_types"]:
                type_counts[t] = type_counts.get(t, 0) + 1
        if not e["issue_areas"] and not e["issue_types"] and e["linked_issues"]:
            uncategorised += 1
    return {
        "by_area": area_counts,
        "by_type": type_counts,
        "uncategorised": uncategorised,
    }


def build_superseded_list(results: list[dict], repo: str) -> list[dict]:
    out = []
    for e in results:
        if "superseded" not in e["categories"]:
            continue
        linked = e["linked_issues"][0] if e["linked_issues"] else None
        out.append({
            "pr": e["number"],
            "pr_url": f"https://github.com/{repo}/pull/{e['number']}",
            "author": e["author"],
            "issue": linked,
            "reason": "issue already closed",
        })
    return out


def build_stale_list(results: list[dict], now: datetime, repo: str) -> list[dict]:
    out = []
    for e in results:
        if "stale" in e["categories"]:
            d = days_ago(parse_date(e["updated"] + "T00:00:00+00:00"), now) if e["updated"] else None
            out.append({
                "pr": e["number"],
                "pr_url": f"https://github.com/{repo}/pull/{e['number']}",
                "author": e["author"],
                "last_activity": e["updated"], "days_ago": d,
            })
    return out


# -- duplicate groups --

def _format_keep_close(sorted_prs: list[int]) -> str:
    return f"Keep #{sorted_prs[0]}, close " + ", ".join(f"#{p}" for p in sorted_prs[1:])


def _file_overlap(files_a: list[str], files_b: list[str]) -> float:
    """fraction of files shared between two PRs. 0.0 = no overlap, 1.0 = identical."""
    set_a, set_b = set(files_a), set(files_b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


# minimum file overlap to consider PRs as competing rather than complementary
FILE_OVERLAP_THRESHOLD = 0.15


def build_duplicate_groups(
    issue_to_prs: dict[int, list[int]],
    pr_titles: dict[int, set[str]],
    external_prs: list[dict],
    repo: str,
    pr_details: dict[int, dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """returns (duplicate_groups, complementary_groups).
    PRs sharing an issue are only duplicates when their files overlap.
    non-overlapping PRs are complementary: different concerns for the same issue."""
    if pr_details is None:
        pr_details = {}

    duplicates = []
    complementary = []
    seen_issues: set[int] = set()

    # groups by issue: check file overlap to distinguish duplicate vs complementary
    for issue_num, prs in issue_to_prs.items():
        if len(prs) < 2 or issue_num in seen_issues:
            continue
        seen_issues.add(issue_num)
        sorted_prs = sorted(prs)

        # check pairwise file overlap
        has_overlap = False
        for i, a in enumerate(sorted_prs):
            for b in sorted_prs[i + 1:]:
                files_a = pr_details.get(a, {}).get("file_paths", [])
                files_b = pr_details.get(b, {}).get("file_paths", [])
                if _file_overlap(files_a, files_b) >= FILE_OVERLAP_THRESHOLD:
                    has_overlap = True
                    break
            if has_overlap:
                break

        entry = {
            "key": f"issue #{issue_num}",
            "issue_url": f"https://github.com/{repo}/issues/{issue_num}",
            "prs": [{"number": p, "url": f"https://github.com/{repo}/pull/{p}"} for p in sorted_prs],
        }

        if has_overlap:
            entry["recommendation"] = _format_keep_close(sorted_prs)
            duplicates.append(entry)
        else:
            # different files, likely complementary fixes for different aspects
            areas_by_pr = {}
            for p in sorted_prs:
                areas_by_pr[p] = classify_areas_touched(
                    pr_details.get(p, {}).get("file_paths", [])
                )
            entry["areas_by_pr"] = areas_by_pr
            entry["recommendation"] = "review all: different files, likely complementary"
            complementary.append(entry)

    # groups by title similarity (only for PRs not already grouped)
    grouped_pr_nums = set()
    for g in duplicates + complementary:
        for p in g["prs"]:
            grouped_pr_nums.add(p["number"])
    ungrouped = [pr["number"] for pr in external_prs if pr["number"] not in grouped_pr_nums]

    title_groups: list[list[int]] = []
    used: set[int] = set()

    for i, a in enumerate(ungrouped):
        if a in used:
            continue
        group = [a]
        for b in ungrouped[i + 1:]:
            if b in used:
                continue
            if jaccard(pr_titles.get(a, set()), pr_titles.get(b, set())) >= DUPLICATE_OVERLAP:
                group.append(b)
                used.add(b)
        if len(group) > 1:
            used.add(a)
            title_groups.append(group)

    for grp in title_groups:
        sorted_prs = sorted(grp)
        duplicates.append({
            "key": "similar title",
            "prs": [{"number": p, "url": f"https://github.com/{repo}/pull/{p}"} for p in sorted_prs],
            "recommendation": _format_keep_close(sorted_prs),
        })

    return duplicates, complementary



# -- orchestrator --

def classify_prs(
    open_prs: list[dict],
    merged_prs: list[dict],
    open_issues: list[dict],
    closed_issues: list[dict],
    core_team: set[str],
    repo: str,
    now: datetime,
    pr_details: dict[int, dict] | None = None,
) -> dict:
    if pr_details is None:
        pr_details = {}

    ctx = build_issue_lookup(open_issues, closed_issues)
    core_areas = detect_core_areas(merged_prs, pr_details)

    author_merged: dict[str, int] = {}
    for pr in merged_prs:
        a = get_author(pr)
        if a:
            author_merged[a] = author_merged.get(a, 0) + 1

    external_prs = [pr for pr in open_prs
                    if not is_bot(get_author(pr)) and get_author(pr) not in core_team]
    issue_to_prs, pr_issues, pr_titles, pr_body_refs = build_pr_issue_maps(external_prs, repo)

    results = [
        classify_single_pr(pr, ctx, issue_to_prs, pr_titles, pr_details,
                           core_areas, core_team, author_merged, pr_issues,
                           pr_body_refs, repo, now)
        for pr in external_prs
    ]

    author_breakdown, raw_author_stats = build_author_stats(results, author_merged)

    dup_groups, comp_groups = build_duplicate_groups(
        issue_to_prs, pr_titles, external_prs, repo, pr_details,
    )

    return {
        "summary": build_summary(results, len(open_prs)),
        "prs": results,
        "duplicate_groups": dup_groups,
        "complementary_groups": comp_groups,
        "superseded": build_superseded_list(results, repo),
        "stale": build_stale_list(results, now, repo),
        "author_breakdown": author_breakdown,
        "issue_categories": aggregate_issue_categories(results),
    }


def determine_action(
    pr_num: int, author: str, categories: list[str],
    issue_num: int | None, issue_to_prs: dict[int, list[int]],
    stale_d: int | None,
    issue_link_type: str = "closing-ref",
) -> tuple[str, str]:
    """pick a recommended action for the PR."""
    ref_note = " (body reference)" if issue_link_type == "body-reference" else ""

    if "superseded" in categories:
        return "close-as-superseded", f"issue #{issue_num} already fixed"

    if "duplicate" in categories and issue_num:
        competing = issue_to_prs.get(issue_num, [])
        others = [p for p in competing if p != pr_num]
        if others:
            return "close-as-duplicate", f"same issue as #{others[0]}"

    if "complementary" in categories and issue_num:
        return "review", f"closes #{issue_num} (complementary, different files)"

    if "has-issue-maintainer" in categories:
        return "review", f"closes #{issue_num} (maintainer issue)"

    if "has-issue-external" in categories:
        return "review", f"references #{issue_num}{ref_note}"

    if "stale" in categories and "no-issue" in categories:
        return "ignore-for-now", f"stale ({stale_d}d), no issue, no engagement"

    if "no-issue" in categories:
        return "request-issue-link", "no linked issue"

    if "self-filed" in categories:
        return "review", f"self-filed issue #{issue_num}"

    return "review", ""


def main() -> int:
    try:
        repo = detect_repo()
    except Exception as e:
        print(f"error: failed to detect repo: {e}", file=sys.stderr)
        return 1

    # parallel data fetch
    fetchers = {
        "open_prs": lambda: fetch_open_prs(repo),
        "merged_prs": lambda: fetch_merged_prs(repo),
        "open_issues": lambda: fetch_open_issues(repo),
        "closed_issues": lambda: fetch_closed_issues(repo),
        "labels": lambda: fetch_labels(repo),
    }

    data: dict = {}
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(fn): name for name, fn in fetchers.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                data[name] = future.result()
            except Exception as e:
                errors.append(f"{name}: {e}")
                data[name] = []

    if errors:
        for err in errors:
            print(f"warning: {err}", file=sys.stderr)

    # fatal if we couldn't get open PRs
    if not data.get("open_prs") and "open_prs" in [e.split(":")[0] for e in errors]:
        print("error: could not fetch open PRs", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc)
    core_team = identify_core_team(data["merged_prs"])

    # fetch diff stats for external PRs only
    external_pr_numbers = [
        pr["number"] for pr in data["open_prs"]
        if get_author(pr) not in core_team and not is_bot(get_author(pr))
    ]

    pr_details: dict[int, dict] = {}
    if external_pr_numbers:
        try:
            pr_details = fetch_all_pr_details(repo, external_pr_numbers)
        except Exception as e:
            print(f"warning: diff stats fetch failed: {e}", file=sys.stderr)

    result = classify_prs(
        data["open_prs"], data["merged_prs"],
        data["open_issues"], data["closed_issues"],
        core_team, repo, now, pr_details,
    )

    # enrich duplicate groups with comment analysis
    if result["duplicate_groups"]:
        try:
            pr_comments = fetch_duplicate_group_comments(repo, result["duplicate_groups"])
        except Exception as e:
            print(f"warning: comment fetch failed: {e}", file=sys.stderr)
            pr_comments = {}

        # build PR body lookup from already-fetched data
        pr_bodies: dict[int, str] = {}
        for pr in data["open_prs"]:
            pr_bodies[pr["number"]] = pr.get("body") or ""

        for group in result["duplicate_groups"]:
            rec, reason = analyse_duplicate_comments(group, pr_comments, pr_bodies, repo)
            if rec is not None:
                group["recommendation"] = rec
                group["recommendation_reason"] = reason
            else:
                group["recommendation_reason"] = "oldest PR (no comment signal)"

    # needed labels
    labels_needed = [
        "triage/has-issue", "triage/needs-issue",
        "triage/duplicate", "triage/superseded", "triage/stale",
    ]

    output = {
        "repo": repo,
        "date": now.strftime("%Y-%m-%d"),
        "core_team": sorted(core_team),
        "existing_labels": data["labels"],
        "summary": result["summary"],
        "prs": result["prs"],
        "duplicate_groups": result["duplicate_groups"],
        "complementary_groups": result["complementary_groups"],
        "superseded": result["superseded"],
        "stale": result["stale"],
        "author_breakdown": result["author_breakdown"],
        "issue_categories": result["issue_categories"],
        "labels_needed": labels_needed,
    }

    json.dump(output, sys.stdout, indent=2)
    print()  # trailing newline
    return 0


if __name__ == "__main__":
    sys.exit(main())
