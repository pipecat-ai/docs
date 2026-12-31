#!/usr/bin/env python3
"""Check every listed community integration against the latest Pipecat.

    python3 scripts/check-integrations.py check --out _integrations
    python3 scripts/check-integrations.py report --results _integrations/results.json

`check` reads the community pages, looks at each source repository, then
installs each package next to the latest pipecat-ai and runs the imports its
page documents. Installing and importing runs third-party code, so both happen
in a throwaway Docker container that gets no secrets and no mounts.

`report` adds what is already known (the "Pipecat docs listing" issues filed on
maintainers' repositories and their deadlines) and writes a Markdown report. It
only reads. The integration-followup skill acts on the report.

A pass means the package installs and imports, not that the service works.
"""

import argparse
import datetime
import importlib.util
import json
import re
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
CONFIG = SCRIPTS / "check-integrations.json"
IMAGE = "integration-check"
RESULT = "@@RESULT@@"
ISSUE_TITLE = "Pipecat docs listing"

_spec = importlib.util.spec_from_file_location("review_integration", SCRIPTS / "review-integration.py")
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)

COMMAND = re.compile(r"^\s*(?:\$ )?(?:uv add|uv pip install|pip install)\s+(.+)$", re.M)
INLINE = re.compile(r"`(?:uv add|pip install)\s+([^`]+)`")
FENCE = re.compile(r"^[ \t]*```(\w+)?[^\n]*\n(.*?)^[ \t]*```", re.M | re.S)
FROM_IMPORT = re.compile(r"^[ \t]*from ([\w.]+) import (\([^)]*\)|[^\n]+)", re.M)
SPEC = re.compile(
    r"^(git\+https://[\w./@#=-]+|[A-Za-z0-9][\w.-]*(\[[\w,.-]*\])?"
    r"([<>=~!]=?[\w.,<>=*]+)?( ?@ ?git\+https://[\w./@#=-]+)?)$"
)
GITHUB = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/|$)")


# Reading the pages


def package_name(spec):
    return spec if spec.startswith("git+") else re.split(r"[\[<>=~! @]", spec)[0]


def install_specs(page):
    """What a page tells the reader to install, other than pipecat-ai itself."""
    specs, seen = [], set()
    for line in COMMAND.findall(page) + INLINE.findall(page):
        if "git+" not in line:
            line = line.split("#")[0]
        for quoted, bare in re.findall(r"[\"']([^\"']+)[\"']|(\S+)", line.strip()):
            spec = quoted or bare
            if spec.startswith("-") or not SPEC.match(spec):
                break
            name = package_name(spec).lower()
            if name != "pipecat-ai" and name not in seen:
                seen.add(name)
                specs.append(spec)
    return specs


def documented_imports(page):
    """[module, names] for each third-party `from` import in the Python samples."""
    imports = []
    for language, code in FENCE.findall(page):
        if language not in ("python", "py"):
            continue
        for module, names in FROM_IMPORT.findall(code):
            top = module.split(".")[0]
            if top in sys.stdlib_module_names or top == "pipecat":
                continue
            names = re.sub(r"#[^\n]*", "", names).strip("()\n ").split(",")
            names = [n.split(" as ")[0].strip() for n in names]
            imports.append([module, [n for n in names if re.match(r"^\w+$", n)]])
    return imports


def is_community(path, page):
    if path.endswith(("community-integrations.mdx", "supported-services.mdx")):
        return False
    return review.BADGE in page or review.unbadged_repo(path, page) is not None


def integrations(root=ROOT):
    """One entry per distinct set of install commands."""
    found = {}
    for path in sorted([*root.glob("api-reference/**/*.mdx"), *root.glob("pipecat/**/*.mdx")]):
        rel = path.relative_to(root).as_posix()
        page = path.read_text()
        if not is_community(rel, page):
            continue
        specs = install_specs(page)
        match = re.search(r'repo="([^"]+)"', page)
        repo = match[1] if match else review.unbadged_repo(rel, page) or ""
        key = tuple(sorted(specs)) or (repo or rel,)
        entry = found.setdefault(key, {"id": rel, "specs": specs, "repo": repo, "pages": {}})
        entry["pages"][rel] = documented_imports(page)
    return list(found.values())


# Checking


def gh(path):
    """(data, status) from the GitHub API. Data is None unless status is 200."""
    run = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if run.returncode == 0:
        return json.loads(run.stdout), 200
    return None, 404 if "HTTP 404" in run.stderr else 0


def repo_facts(url):
    match = GITHUB.match(url)
    if not match:
        return {"state": "not checked"}
    data, status = gh(f"repos/{match[1]}/{match[2]}")
    if data is None:
        return {"state": "gone" if status == 404 else "not checked"}
    name = data["full_name"]
    files, _ = gh(f"repos/{name}/contents")
    names = [f["name"].lower() for f in files or []]
    # In a repository of several packages, the license sits with the Pipecat one.
    for folder in files or []:
        if folder["type"] == "dir" and "pipecat" in folder["name"].lower():
            inside, _ = gh(f"repos/{name}/contents/{folder['name']}")
            names += [f["name"].lower() for f in inside or []]
    return {
        "state": "ok",
        "name": name,
        "moved": name.lower() != f"{match[1]}/{match[2]}".lower(),
        "archived": data["archived"],
        "license": None if files is None else any(n.startswith(("license", "copying")) for n in names)
        or bool(data.get("license")),
        "readme": None if files is None else any(n.startswith("readme") for n in names),
    }


# Runs inside the container, on the other side of the trust boundary.
PROBE = r"""
import json, os, subprocess
job = json.loads(os.environ["JOB"])
PY = "/home/runner/venv/bin/python"

def run(args, timeout):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"

def install(specs):
    run(["uv", "venv", "--clear", "-q", "/home/runner/venv"], 120)
    code, out, err = run(["uv", "pip", "install", "-p", PY, *specs], 700)
    return code, "" if code == 0 else (out + err)[-1500:]

result = {}
code, log = install([job["pipecat"], *job["specs"]])
result["pinned"] = [code, log]
if code != 0:
    code, log = install(job["specs"])
    result["unpinned"] = [code, log]

CHECK = '''
import importlib, importlib.metadata as md, json, re, sys
job = json.loads(sys.argv[1])
norm = lambda s: s.lower().replace("_", "-").replace(".", "-")
def err(e): return f"{type(e).__name__}: {e}"[:300]
names = {norm(re.split(r"[\\[<>=~! @]", s)[0]) for s in job["specs"] if not s.startswith("git+")}
for d in md.distributions():
    url = d.read_text("direct_url.json")
    if url and "vcs_info" in url: names.add(norm(d.metadata["Name"]))
own = {m for m, ds in md.packages_distributions().items()
       if m.isidentifier() and m not in ("tests", "examples", "pipecat")
       and any(norm(d) in names for d in ds)}
# Imports of other libraries in a sample aren't the integration's to satisfy.
def judged(module):
    top = module.split(".")[0]
    return top in own or norm(top) in names or top.startswith("pipecat_")
wanted = [[m, []] for m in sorted(own)]
for imports in job["pages"].values():
    wanted += [i for i in imports if judged(i[0])]
errors = []
for module, attrs in wanted:
    try:
        loaded = importlib.import_module(module)
        for name in attrs:
            if not hasattr(loaded, name):
                try: importlib.import_module(f"{module}.{name}")
                except ModuleNotFoundError: errors.append(f"{module} has no {name}")
    except BaseException as e:
        errors.append(f"{module}: {err(e)}")
try: pipecat = md.version("pipecat-ai")
except Exception: pipecat = None
print("@@RESULT@@" + json.dumps({"errors": sorted(set(errors)), "pipecat": pipecat, "checked": len(wanted)}))
'''

if code == 0:
    code, out, err = run([PY, "-c", CHECK, json.dumps(job)], 300)
    lines = [l for l in out.splitlines() if l.startswith("@@RESULT@@")]
    if lines:
        result["imports"] = json.loads(lines[-1][10:])
    else:
        result["probe_error"] = (out + err)[-800:]
print("@@RESULT@@" + json.dumps(result))
"""


def probe(entry, pipecat):
    name = f"{IMAGE}-{uuid.uuid4().hex[:8]}"
    # vLLM is a server-side dependency too large to install here.
    specs = [s for s in entry["specs"] if "vllm" not in package_name(s).split("/")[-1][:12]]
    job = {"specs": specs, "pages": entry["pages"], "pipecat": f"pipecat-ai=={pipecat}"}
    command = ["docker", "run", "--rm", "-i", "--name", name, "--cap-drop", "ALL"]
    command += ["--security-opt", "no-new-privileges", "--memory", "3g", "--pids-limit", "512"]
    command += ["-e", "JOB=" + json.dumps(job), IMAGE, "python3", "-"]
    try:
        run = subprocess.run(command, input=PROBE, capture_output=True, text=True, timeout=1500)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", name], capture_output=True)
        return {"probe_error": "timed out"}
    lines = [line for line in run.stdout.splitlines() if line.startswith(RESULT)]
    if not lines:
        return {"probe_error": (run.stdout + run.stderr)[-800:]}
    return json.loads(lines[-1][len(RESULT) :])


def check(args):
    record = review.pypi("pipecat-ai")
    if not record:
        sys.exit("Could not read the latest pipecat-ai version from PyPI")
    pipecat = record["info"]["version"]
    dockerfile = SCRIPTS / "check-integrations.Dockerfile"
    subprocess.run(
        ["docker", "build", "-q", "-t", IMAGE, "-"], input=dockerfile.read_text(), text=True, check=True
    )
    entries = [e for e in integrations() if not args.only or args.only in e["id"]]

    def one(entry):
        result = {"repo": repo_facts(entry["repo"])}
        if entry["specs"]:
            result.update(probe(entry, pipecat))
        print(f"checked {entry['id']}", flush=True)
        return entry["id"], result

    with ThreadPoolExecutor(args.workers) as pool:
        results = dict(pool.map(one, entries))
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / "results.json"
    out.write_text(json.dumps({"pipecat": pipecat, "results": results}, indent=1))
    print(f"Wrote {out}")


# Judging


def clean(text, limit=220):
    """Third-party text as one inert line: it can't mention, link or break out."""
    text = " ".join(str(text).split()).replace("`", "'").replace("|", "/")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def last_line(log):
    """The part of an installer log that says what went wrong."""
    text = " ".join(str(log).split())
    for marker in ("No solution found when resolving dependencies", "error:"):
        if marker in text:
            return text[text.index(marker) :]
    return text[-220:]


def judge(entry, result, pipecat):
    """(status, reasons). Status is broken, old-pin, repo, unchecked or ok."""
    repo = result.get("repo", {})
    if repo.get("state") == "gone":
        return "broken", ["The source repository is gone or private."]
    problems = []
    if repo.get("archived"):
        problems.append("The repository is archived.")
    if repo.get("license") is False:
        problems.append("The repository has no license file.")
    if repo.get("readme") is False:
        problems.append("The repository has no README.")

    if not entry["specs"]:
        return ("repo", problems) if problems else ("unchecked", ["The page has no install command."])
    if "probe_error" in result or "pinned" not in result:
        return "unchecked", [f"The check didn't finish: {last_line(result.get('probe_error', ''))}"]

    imports = result.get("imports", {})
    if result["pinned"][0] != 0:
        unpinned = result.get("unpinned", [1, ""])
        if unpinned[0] != 0:
            return "broken", [f"The install fails: {last_line(unpinned[1])}", *problems]
        if not imports.get("errors"):
            old = imports.get("pipecat") or "an older version"
            reason = f"Can't be installed with Pipecat {pipecat}; it resolves to {old}."
            return "old-pin", [reason, *problems]
    if "imports" not in result:
        return "unchecked", [f"The import check failed: {last_line(result.get('probe_error', ''))}"]
    if imports["errors"]:
        return "broken", [*imports["errors"][:3], *problems]
    return ("repo" if problems else "ok"), problems


def exception_for(entry, exceptions):
    keys = [package_name(s) for s in entry["specs"]] + list(entry["pages"])
    return next((exceptions[k] for k in keys if k in exceptions), None)


def deadline_in(body):
    match = re.search(r"\bby ([A-Z][a-z]+ \d{1,2}, \d{4})", body or "")
    if not match:
        return None
    try:
        return datetime.datetime.strptime(match[1], "%B %d, %Y").date()
    except ValueError:
        return None


def known_issue(entry, repo_name, config):
    """The open notice for an integration, or None."""
    for page, url in config.get("issues", {}).items():
        if page in entry["pages"]:
            match = re.match(r"https://github\.com/([^/]+/[^/]+)/issues/(\d+)", url)
            data, _ = gh(f"repos/{match[1]}/issues/{match[2]}")
            if data and data["state"] == "open":
                return {"url": url, "deadline": deadline_in(data["body"])}
    if not repo_name:
        return None
    # A notice the config assigns to other pages isn't about this one.
    taken = set(config.get("issues", {}).values())
    for filer in config["filers"]:
        data, _ = gh(f"repos/{repo_name}/issues?state=open&creator={filer}&per_page=50")
        for issue in data or []:
            if issue["html_url"] in taken or "pull_request" in issue:
                continue
            if issue["title"].startswith(ISSUE_TITLE):
                return {"url": issue["html_url"], "deadline": deadline_in(issue["body"])}
    return None


SECTIONS = [
    ("overdue", "Past the deadline", "Still failing after the date in the notice."),
    ("new", "Needs a notice", "Failing, with no open notice to the maintainer."),
    ("fixed", "Looks fixed", "Passing, with a notice still open."),
    ("waiting", "Waiting on the maintainer", "Failing, and already told."),
    ("unchecked", "Couldn't check", "Look at these by hand if they keep appearing."),
]


def section(status, issue, today):
    if status == "unchecked":
        return "unchecked"
    if status == "ok":
        return "fixed" if issue else None
    if not issue:
        return "new"
    return "overdue" if issue["deadline"] and issue["deadline"] < today else "waiting"


def render(rows, counts, pipecat, today):
    lines = [
        f"Checked {counts['total']} community integrations against `pipecat-ai` {clean(pipecat)} "
        f"on {today:%B %-d, %Y}: **{counts['ok']} pass**, {counts['total'] - counts['ok']} don't.",
        "",
        "A pass means the package installs and imports, not that the service works.",
        "To act on this report, run the `integration-followup` skill in Claude Code or Codex from this repository.",
    ]
    for key, title, about in SECTIONS:
        found = [r for r in rows if r["section"] == key]
        if not found:
            continue
        lines += ["", f"## {title} ({len(found)})", "", about, ""]
        lines += ["| Page | Kind | What happened | Notice |", "| --- | --- | --- | --- |"]
        for row in found:
            page = f"`{row['page'].removesuffix('.mdx').removeprefix('api-reference/server/')}`"
            repo = f" ([source]({row['repo']}))" if review.REPO_URL.match(row["repo"]) else ""
            what = "<br>".join(f"`{clean(r)}`" for r in row["reasons"]) or "Passes"
            notice = ""
            if row["issue"]:
                date = row["issue"]["deadline"]
                notice = f"[open]({row['issue']['url']})" + (f", due {date}" if date else "")
            lines.append(f"| {page}{repo} | {row['status']} | {what} | {notice} |")
    moved = [r for r in rows if r.get("moved")]
    if moved:
        lines += ["", f"## Repositories that moved ({len(moved)})", "", "Update `repo` on the page.", ""]
        lines += [f"- `{r['page']}` is now at `{clean(r['moved'])}`" for r in moved]
    skipped = [r for r in rows if r["section"] == "exception"]
    if skipped:
        lines += ["", f"<details><summary>Known exceptions ({len(skipped)})</summary>", ""]
        lines += [f"- `{r['page']}`: {r['reasons'][0]}" for r in skipped]
        lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


def report(args):
    data = json.loads(args.results.read_text())
    config = json.loads(CONFIG.read_text())
    today = args.today or datetime.date.today()
    entries = integrations()
    rows, counts = [], {"total": 0, "ok": 0}
    for entry in entries:
        result = data["results"].get(entry["id"])
        if result is None:
            continue
        counts["total"] += 1
        status, reasons = judge(entry, result, data["pipecat"])
        row = {"page": entry["id"], "repo": entry["repo"], "status": status, "reasons": reasons}
        skip = exception_for(entry, config.get("exceptions", {}))
        if skip and status != "ok":
            row.update(section="exception", reasons=[skip], issue=None)
        else:
            repo_name = result["repo"].get("name")
            row["issue"] = known_issue(entry, repo_name, config)
            row["section"] = section(status, row["issue"], today)
        if result["repo"].get("moved"):
            row["moved"] = result["repo"]["name"]
        counts["ok"] += status == "ok"
        rows.append(row)
    text = render(rows, counts, data["pipecat"], today)
    if args.out:
        args.out.write_text(text)
    else:
        print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(required=True)
    run = commands.add_parser("check")
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--only", help="only pages whose path contains this")
    run.add_argument("--workers", type=int, default=4)
    run.set_defaults(func=check)
    write = commands.add_parser("report")
    write.add_argument("--results", type=Path, required=True)
    write.add_argument("--out", type=Path)
    write.add_argument("--today", type=datetime.date.fromisoformat, help="for testing deadlines")
    write.set_defaults(func=report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
