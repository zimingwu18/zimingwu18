"""Refresh only the public upstream contributions block in the profile README.

Uses public GitHub search without credentials; never reads private repositories.
Edit SUMMARIES for concise, reviewed descriptions of specific PRs.
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

OWNER = "zimingwu18"
README = Path(__file__).resolve().parents[1] / "README.md"
START = "<!-- OSS:START -->"
END = "<!-- OSS:END -->"
SUMMARIES = {
    "pypa/pipenv#7094": "Fixed unrequested extras leaking into default Pylock dependency selection; added regression tests.",
    "kirodotdev/KiroCrew#61029": "Fixed system proxy bypass handling on Windows and macOS without blocking the async event loop; added regression tests.",
    "EvolvingLMMs-Lab/lmms-eval#2069": "Removed broken MMMU-Pro composite task definitions, unused helpers and stale references.",
    "vllm-project/vllm#78494": "Preserve RoPE cache precision across queries and device transfers.",
    "BerriAI/litellm#61962": "Release MCPServer copies retained by open requests and subscription listeners.",
    "lightgbm-org/LightGBM#7629": "Fix CUDA exclusive prefix-sum out-of-bounds reads and block reduction.",
    "pypa/pipenv#7096": "Record PEP 740 attestation identities in pylock.toml.",
    "pypa/pipenv#7092": "Support locking and installing project optional dependencies in pylock.toml."
}
PRIORITY = ["vllm-project/vllm","BerriAI/litellm","pypa/pipenv","lightgbm-org/LightGBM","kirodotdev/KiroCrew","EvolvingLMMs-Lab/lmms-eval"]


def get_prs(status):
    result = []
    expected = None
    for page in range(1, 11):
        query = urlencode({
            "q": f"author:{OWNER} is:pr is:public is:{status}",
            "sort": "created", "order": "desc", "per_page": 100, "page": page,
        })
        req = Request("https://api.github.com/search/issues?" + query, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": OWNER + "-profile-updater",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        with urlopen(req, timeout=30) as response:
            data = json.load(response)
        if data.get("incomplete_results") or data["total_count"] > 1000:
            raise RuntimeError("Incomplete GitHub search; keeping existing README")
        if expected is None:
            expected = data["total_count"]
        elif expected != data["total_count"]:
            raise RuntimeError("PR search changed during pagination; retry later")
        result.extend(data["items"])
        if len(result) >= expected:
            break
    if len(result) != expected or len({x["id"] for x in result}) != expected:
        raise RuntimeError("Incomplete or duplicate PR results; keeping existing README")
    return result


def clean(text):
    # Treat externally sourced PR titles as text, not HTML or Markdown.
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("|", "&#124;").replace("[", "&#91;").replace("]", "&#93;")
            .replace(chr(96), "&#96;").replace("*", "&#42;").replace("_", "&#95;")
            .replace("\r", " ").replace("\n", " "))


def normalize(items):
    rows = []
    for item in items:
        match = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/(\d+)",
                             item["html_url"])
        if not match:
            raise ValueError("Unexpected PR URL")
        repo, number = match.groups()
        if repo.split("/")[0].casefold() == OWNER.casefold():
            continue
        key = f"{repo}#{number}"
        summary = SUMMARIES.get(key, clean(item["title"]))
        rows.append((repo, number, summary, item["html_url"], item["created_at"]))
    rows.sort(key=lambda r: r[4], reverse=True)
    rows.sort(key=lambda r: PRIORITY.index(r[0]) if r[0] in PRIORITY else len(PRIORITY))
    return rows


def row(pr):
    repo, number, summary, url, _ = pr
    return (f"| **[{repo}](https://github.com/{repo})**<br>"
            f"[![Stars](https://img.shields.io/github/stars/{repo}?style=flat-square&label=&color=555555&logo=github)]"
            f"(https://github.com/{repo}/stargazers) | {summary} | [#{number}]({url}) |")


def render(merged, pending):
    grouped = defaultdict(list)
    for pr in merged:
        grouped[pr[0]].append(pr)
    n, m = len(merged), len(grouped)
    lines = [START, "", f"Contributed **{n} merged PR{'s' if n != 1 else ''} across "
             f"{m} upstream open-source project{'s' if m != 1 else ''}.**", ""]
    if merged:
        lines += ["| Project | Contribution | PR |", "| :--- | :--- | :--- |"]
        # Feature at most one recent PR per repository, up to five repositories.
        lines += [row(prs[0]) for prs in list(grouped.values())[:5]]
        lines += ["", "<details>", f"<summary>All merged contributions ({n} PR{'s' if n != 1 else ''} · {m} project{'s' if m != 1 else ''})</summary>", "", ""]
        for repo, prs in grouped.items():
            lines.append(f"- **[{repo}](https://github.com/{repo})**")
            for _, number, summary, url, _ in prs:
                lines.append(f"  - [#{number}]({url}) — {summary}")
        lines += ["", "</details>", ""]
    if pending:
        n = len(pending)
        lines += ["<details>", f"<summary>Work in Progress ({n} open upstream PR{'s' if n != 1 else ''})</summary>", "",
                  "| Project | Contribution | PR |", "| :--- | :--- | :--- |"]
        lines += [row(pr) for pr in pending]
        lines += ["", "</details>", ""]
    return "\n".join(lines + [END])


def replace_block(original, block):
    if original.count(START) != 1 or original.count(END) != 1:
        raise ValueError("Expected exactly one pair of OSS markers")
    before, rest = original.split(START, 1)
    if END not in rest:
        raise ValueError("OSS markers out of order")
    _, after = rest.split(END, 1)
    return before + block + after


def main():
    merged = normalize(get_prs("merged"))
    pending = normalize(get_prs("open"))
    if {r[3] for r in merged} & {r[3] for r in pending}:
        raise RuntimeError("PR status changed during search; retry later")
    original = README.read_text(encoding="utf-8")
    updated = replace_block(original, render(merged, pending))
    if updated != original:
        README.write_text(updated, encoding="utf-8")
        print("Updated upstream contribution block.")
    else:
        print("No changes.")


def self_test():
    sample = {"html_url": "https://github.com/other/repo/pull/1",
              "title": "Fix <script> | [x]", "created_at": "2026-01-01"}
    own = dict(sample, html_url=f"https://github.com/{OWNER}/test/pull/2")
    prs = normalize([sample, own])
    assert len(prs) == 1
    block = render(prs, [])
    assert "1 merged PR across 1 upstream open-source project" in block
    assert "&lt;script&gt; &#124; &#91;x&#93;" in block
    assert "Work in Progress" not in block
    original = "unchanged header\n" + START + "\nold\n" + END + "\nunchanged footer"
    updated = replace_block(original, block)
    assert updated == "unchanged header\n" + block + "\nunchanged footer"
    assert replace_block(updated, block) == updated
    print("Self-test passed.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("Usage: update_oss.py [--self-test]")
