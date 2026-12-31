#!/usr/bin/env python3
"""Collect what's needed to review a community integration PR.

Given a docs PR number, this writes a directory holding the community pages it
adds, the PR description, a shallow copy of each integration's source, and
`facts.md` with the results of the checks that need no judgment. The reviewing
agent (see scripts/review-integration.md) reads that directory and nothing else.

With --check it also exits 1 when a new integration is missing one of the hard
requirements, which is what .github/workflows/check-integration.yml reports.

Everything collected comes from contributors, so nothing here is ever executed.

    python3 scripts/review-integration.py --pr 2139 --out _review
"""

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

MAX_INTEGRATIONS = 3
# Above this many new community pages the PR isn't a submission.
BULK_EDIT = 10
MAX_FILE_BYTES = 500_000

BADGE = "<CommunityMaintained"
REPO_URL = re.compile(r"^https://(github\.com|gitlab\.com)/[\w.-]+(/[\w.-]+)+?/?$")
VIDEO = re.compile(
    r"(\.mp4|\.mov|\.webm|youtu\.be|youtube\.com|loom\.com|vimeo\.com|"
    r"drive\.google\.com|github\.com/user-attachments)",
    re.I,
)
INSTALL = re.compile(r"(?:uv add|pip install)\s+([\"']?)([^\n`|]+)")
# A repository outside the pipecat-ai organization.
OUTSIDE = r"https://(?:github\.com|gitlab\.com)/(?!pipecat-ai/)[\w.-]+/"
GIT_INSTALL = re.compile(rf"git\+({OUTSIDE}[\w.-]+)", re.I)
PIPECAT_REPO = re.compile(rf"{OUTSIDE}[\w.-]*pipecat[\w.-]*", re.I)
# GitHub serves uploaded images and videos from the same URLs.
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>", re.I)
# Files that would be read as instructions by the reviewing agent.
AGENT_FILES = {"claude.md", "claude.local.md", "agents.md", ".claude", ".agents", ".codex", ".mcp.json"}


def version_tuple(text):
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def excludes(requirement, version):
    """Whether a `pipecat-ai` requirement rules out `version`."""
    spec = requirement.split(";")[0]
    spec = re.sub(r"^\s*pipecat-ai\s*(\[[^\]]*\])?", "", spec, flags=re.I)
    current = version_tuple(version)
    for op, bound in re.findall(r"(<=|>=|==|~=|!=|<|>)\s*([\w.*]+)", spec):
        parts = version_tuple(bound)
        width = max(len(parts), len(current))
        left = current + (0,) * (width - len(current))
        right = parts + (0,) * (width - len(parts))
        if op == "<" and not left < right:
            return True
        if op == "<=" and not left <= right:
            return True
        if op == ">" and not left > right:
            return True
        if op == ">=" and not left >= right:
            return True
        if op == "==" and current[: len(parts)] != parts:
            return True
        if op == "~=" and (left < right or current[: len(parts) - 1] != parts[:-1]):
            return True
    return False


def has_video(text):
    return bool(VIDEO.search(IMAGE.sub("", text)))


def video_links(text):
    """The demo video links in a description, to tell a new one from an old one."""
    words = re.split(r"[\s()\[\]<>\"']+", IMAGE.sub("", text))
    return {word.rstrip(".,;:!?") for word in words if VIDEO.search(word)}


def adds_video(old, new):
    return bool(video_links(new) - video_links(old))


def pypi_names(page):
    """Package names a page tells the reader to install from PyPI."""
    names = []
    for _, rest in INSTALL.findall(page):
        if "git+" in rest or "://" in rest:
            continue
        for token in rest.split():
            token = token.strip("\"'")
            match = re.match(r"^([A-Za-z0-9][\w.-]*)(\[[^\]]*\])?([<>=~!].*)?$", token)
            if not match:
                break
            name = match[1]
            if name.lower() not in {"pipecat-ai", *(n.lower() for n in names)}:
                names.append(name)
    return names


def unbadged_repo(path, page):
    """The repo of a server page that looks like a community integration.

    For pages with no badge to say so: they install a `pipecat-*` package that
    isn't Pipecat's own, or from someone else's repository. Returns None for
    other pages, and "" when the page doesn't say where the source is.
    """
    if not path.startswith("api-reference/server/"):
        return None
    git = GIT_INSTALL.search(page)
    packages = [
        name
        for name in pypi_names(page)
        if name.lower().startswith("pipecat-") and not name.lower().startswith("pipecat-ai")
    ]
    if not git and not packages:
        return None
    link = git[1] if git else next(iter(PIPECAT_REPO.findall(page)), "")
    return link.rstrip(".").removesuffix(".git")


def on_main(repo, path):
    args = ["gh", "api", f"repos/{repo}/contents/{path}?ref=main", "--silent"]
    return subprocess.run(args, capture_output=True).returncode == 0


def added_pages(files, base, exists_on_main):
    """The pages this PR lists for the first time.

    Changes to existing pages aren't submissions. Neither is a page a holding
    branch is only picking up from main.
    """
    return [
        item["filename"]
        for item in files
        if item["status"] == "added"
        and item["filename"].endswith(".mdx")
        and not (base != "main" and exists_on_main(item["filename"]))
    ]


def gh_json(path, paginate=False):
    args = ["gh", "api", path]
    if paginate:
        args += ["--paginate", "--slurp"]
    out = subprocess.run(args, capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    return [item for page in data for item in page] if paginate else data


def pypi(name):
    """The PyPI record, False if there is none, or None if it couldn't be read."""
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as error:
        return False if error.code == 404 else None
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None


def clone(url, dest):
    """Shallow-clone a repository as plain files, with no symlinks or history."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    args = ["git", "-c", "core.symlinks=false", "clone", "--depth", "1", "--quiet"]
    try:
        subprocess.run(
            [*args, "--", url, str(dest)],
            env=env,
            check=True,
            capture_output=True,
            timeout=120,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False
    shutil.rmtree(dest / ".git", ignore_errors=True)
    for root, dirs, files in os.walk(dest, topdown=True):
        for name in list(dirs):
            if name.lower() in AGENT_FILES:
                shutil.rmtree(Path(root) / name)
                dirs.remove(name)
        for name in files:
            path = Path(root) / name
            if name.lower() in AGENT_FILES:
                path.unlink()
            elif path.stat().st_size > MAX_FILE_BYTES:
                # Keep the name, or the reviewer reports the file as missing.
                path.write_text("This file exists but is too large to include here.\n")
    return True


def repo_checks(root, latest):
    """(label, ok, fix) per check. Only those with a fix can fail the CI check."""
    files = [p.relative_to(root).as_posix().lower() for p in root.rglob("*") if p.is_file()]

    def has(pattern):
        return any(re.search(pattern, f) for f in files)

    # The last two go by filename, too rough to fail anyone on.
    results = [
        (
            "License file",
            has(r"(^|/)(license|copying)"),
            "Add a LICENSE file to your repository.",
        ),
        ("README", has(r"^readme"), "Add a README to the root of your repository."),
        ("Example script", has(r"(example|demo|(^|/)(bot|foundational)\.py).*\.py$|^bot\.py$"), None),
        ("Changelog", has(r"(^|/)(changelog|changes|history)"), None),
    ]
    readme = next((p for p in root.iterdir() if p.name.lower().startswith("readme")), None)
    text = readme.read_text(errors="replace") if readme and readme.is_file() else ""
    tested = bool(re.search(r"(?i)pipecat.{0,40}?\d+\.\d+", text))
    results.append(("README names a tested Pipecat version", tested, None))
    for project in sorted(root.rglob("pyproject.toml"))[:5]:
        try:
            deps = tomllib.loads(project.read_text()).get("project", {}).get("dependencies", [])
        except (tomllib.TOMLDecodeError, UnicodeDecodeError):
            continue
        for dep in deps:
            if re.match(r"(?i)pipecat-ai\b", dep) and latest:
                where = project.relative_to(root).as_posix()
                # A nested pyproject.toml may only belong to an example.
                fix = f"Allow Pipecat {latest} in {where}." if where == "pyproject.toml" else None
                results.append(
                    (f"`{dep}` in {where} allows Pipecat {latest}", not excludes(dep, latest), fix)
                )
    return results


def package_checks(page, latest):
    results = []
    for name in pypi_names(page):
        record = pypi(name)
        if record is None:
            results.append((f"Could check `{name}` on PyPI", False, None))
            continue
        fix = f"Publish `{name}` to PyPI, or change the install command on the page."
        results.append((f"`{name}` is on PyPI", bool(record), fix))
        if record and latest:
            for dep in record["info"]["requires_dist"] or []:
                if re.match(r"(?i)pipecat-ai\b", dep) and "extra ==" not in dep:
                    fix = f"Release a version of `{name}` that allows Pipecat {latest}."
                    results.append(
                        (
                            f"Published `{name}` (`{dep}`) allows Pipecat {latest}",
                            not excludes(dep, latest),
                            fix,
                        )
                    )
    return results


def one_line(text):
    """Contributor text with no line breaks, so it can't pose as more output."""
    return " ".join(text.split())


def collect(pr_number, repo, out):
    pr = gh_json(f"repos/{repo}/pulls/{pr_number}")
    files = gh_json(f"repos/{repo}/pulls/{pr_number}/files?per_page=100", paginate=True)
    head_repo = (pr["head"]["repo"] or pr["base"]["repo"])["full_name"]
    head = pr["head"]["sha"]

    pages = {}
    for path in added_pages(files, pr["base"]["ref"], lambda path: on_main(repo, path)):
        blob = gh_json(f"repos/{head_repo}/contents/{path}?ref={head}")
        text = base64.b64decode(blob["content"]).decode(errors="replace")
        if BADGE in text or unbadged_repo(path, text) is not None:
            pages[path] = text

    if not pages or len(pages) > BULK_EDIT:
        return 0, []

    groups = {}
    for path, text in pages.items():
        match = re.search(r'repo="([^"]+)"', text)
        url = match[1] if match else unbadged_repo(path, text) or ""
        groups.setdefault(url, []).append(path)

    out.mkdir(parents=True, exist_ok=True)
    comments = gh_json(f"repos/{repo}/issues/{pr_number}/comments?per_page=100", paginate=True)
    said = [pr["body"] or ""] + [
        c["body"] or "" for c in comments if c["user"]["login"] == pr["user"]["login"]
    ]
    (out / "pr.md").write_text(
        f"# {pr['title']}\n\n" + "\n\n## Comment from the author\n\n".join(said) + "\n"
    )

    # The table rows and navigation entry, which aren't among the page files.
    (out / "changes.diff").write_text(
        "\n".join(
            f"--- {f['filename']}\n{f.get('patch', '')}"
            for f in files
            if not f["filename"].startswith("llms") and f["filename"] not in pages
        )
    )

    latest_record = pypi("pipecat-ai")
    latest = latest_record["info"]["version"] if latest_record else None

    facts = [f"# Scripted checks for PR #{pr_number}", ""]
    facts.append(f"Latest pipecat-ai on PyPI: {latest or 'unknown'}")
    demo = any(has_video(text) for text in said)
    facts.append(f"Demo video link from the author: {'found' if demo else 'MISSING'}")
    failures = []
    docs_json = next((f for f in files if f["filename"] == "docs.json"), {})
    if re.search(r'(?m)^\+\s*"source":', docs_json.get("patch", "")):
        facts.append("docs.json adds a redirect. A new page doesn't need one.")

    for index, (url, paths) in enumerate(sorted(groups.items())):
        if index == MAX_INTEGRATIONS:
            facts.append(f"\n{len(groups) - index} more integration(s) were not reviewed.")
            break
        name = f"integration-{index + 1}"
        facts += ["", f"## {name}", f"Repository: {url or 'none given on the page'}"]
        for path in paths:
            dest = out / name / "pages" / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(pages[path])
            facts.append(f"Page: {name}/pages/{path}")

        fix = "Add a link to a demo video to the PR description."
        results = [("Demo video link", demo, fix)]
        badged = all(BADGE in pages[p] for p in paths)
        fix = "Add the `<CommunityMaintained />` badge to the page, as other community pages do."
        results.append(("Community maintained badge", badged, fix))
        if REPO_URL.match(url) and clone(url, out / name / "source"):
            facts.append(f"Source: {name}/source/")
            results += repo_checks(out / name / "source", latest)
        else:
            fix = (
                "Set `repo` on the page to your public GitHub or GitLab repository. "
                "If it's already right, ask a maintainer to rerun this check."
            )
            results.append(("Repository can be cloned from GitHub or GitLab", False, fix))
        results += package_checks("\n".join(pages[p] for p in paths), latest)
        for label, ok, fix in results:
            required = fix is not None
            status = "pass" if ok else "FAIL (required)" if required else "FAIL"
            facts.append(f"- {status}: {one_line(label)}")
            if required and not ok:
                failures.append((one_line(label), one_line(fix)))

    (out / "facts.md").write_text("\n".join(facts) + "\n")
    return min(len(groups), MAX_INTEGRATIONS), failures


def report(failures):
    """Say what's missing in the log, as annotations, and in the run summary."""
    for label, fix in failures:
        print(f"::error title=Community integration::{fix} (failed: {label})")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        lines = ["## Missing requirements", ""]
        lines += [f"- **{fix}** Failed: {label}" for label, fix in failures]
        lines += [
            "",
            "Editing the PR description or pushing to the PR reruns this check. After a "
            "fix made only in your own repository, ask a maintainer to rerun it.",
        ]
        with open(summary, "a") as handle:
            handle.write("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--pr", type=int)
    task.add_argument(
        "--new-video",
        action="store_true",
        help="say whether NEW_BODY has a video link that OLD_BODY doesn't",
    )
    parser.add_argument("--repo", default="pipecat-ai/docs")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--check", action="store_true", help="exit 1 on a missing requirement")
    args = parser.parse_args()

    if args.new_video:
        added = adds_video(os.environ.get("OLD_BODY", ""), os.environ.get("NEW_BODY", ""))
        print(f"run={str(added).lower()}")
        return
    if not args.out:
        parser.error("--pr needs --out")

    if args.out.exists() and any(args.out.iterdir()):
        sys.exit(f"{args.out} is not empty")
    count, failures = collect(args.pr, args.repo, args.out)
    print(f"{count} community integration(s) to review")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as handle:
            handle.write(f"count={count}\n")
    if args.check and failures:
        report(failures)
        sys.exit(1)


if __name__ == "__main__":
    main()
