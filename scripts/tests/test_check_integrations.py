import datetime
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "check-integrations.py"
spec = importlib.util.spec_from_file_location("check_integrations", SCRIPT)
check = importlib.util.module_from_spec(spec)
sys.modules["check_integrations"] = check
spec.loader.exec_module(check)

BADGE = '<CommunityMaintained repo="https://github.com/a/pipecat-x" />\n'
PAGE = BADGE + """
```bash
uv add "pipecat-x[fast]" pipecat-ai  # the service
```

Or run `pip install pipecat-x-extra`.

```python
import os
from dataclasses import dataclass
from pipecat.frames.frames import Frame
from pipecat_x import (
    XService,  # main
    XSettings as S,
)
from fastapi import FastAPI
```
"""

ENTRY = {"id": "p.mdx", "specs": ["pipecat-x"], "repo": "https://github.com/a/pipecat-x", "pages": {"p.mdx": []}}
REPO = {"state": "ok", "name": "a/pipecat-x", "archived": False, "license": True, "readme": True}
TODAY = datetime.date(2027, 2, 1)


def judge(entry=ENTRY, repo=REPO, **result):
    return check.judge(entry, {"repo": repo, **result}, "1.19.0")


def imports(*errors, pipecat="1.19.0"):
    return {"errors": list(errors), "pipecat": pipecat, "checked": 1}


class Reading(unittest.TestCase):
    def test_install_specs_drop_pipecat_and_comments(self):
        self.assertEqual(check.install_specs(PAGE), ["pipecat-x[fast]", "pipecat-x-extra"])

    def test_git_specs_keep_the_url(self):
        page = "```bash\nuv add git+https://github.com/a/b.git@v1\n```\n"
        self.assertEqual(check.install_specs(page), ["git+https://github.com/a/b.git@v1"])

    def test_imports_skip_stdlib_and_pipecat(self):
        self.assertEqual(
            check.documented_imports(PAGE),
            [["pipecat_x", ["XService", "XSettings"]], ["fastapi", ["FastAPI"]]],
        )

    def test_pages_sharing_an_install_are_one_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            services = root / "api-reference/server/services"
            services.mkdir(parents=True)
            (services / "a.mdx").write_text(PAGE)
            (services / "b.mdx").write_text(PAGE)
            (services / "core.mdx").write_text("uv add 'pipecat-ai[openai]'")
            found = check.integrations(root)
        self.assertEqual(len(found), 1)
        self.assertEqual(len(found[0]["pages"]), 2)


class Judging(unittest.TestCase):
    def test_passes(self):
        self.assertEqual(judge(pinned=[0, ""], imports=imports()), ("ok", []))

    def test_import_error_is_broken(self):
        status, reasons = judge(pinned=[0, ""], imports=imports("pipecat_x: ImportError: _NotGiven"))
        self.assertEqual(status, "broken")
        self.assertIn("_NotGiven", reasons[0])

    def test_old_pin(self):
        status, reasons = judge(pinned=[1, "conflict"], unpinned=[0, ""], imports=imports(pipecat="1.12.0"))
        self.assertEqual(status, "old-pin")
        self.assertIn("1.12.0", reasons[0])

    def test_resolving_to_a_release_that_cant_import_is_broken(self):
        status, _ = judge(pinned=[1, "conflict"], unpinned=[0, ""], imports=imports("pipecat_x has no X"))
        self.assertEqual(status, "broken")

    def test_failed_install_is_broken(self):
        log = "Updated repo\nerror: does not appear to be a Python project"
        status, reasons = judge(pinned=[1, log], unpinned=[1, log])
        self.assertEqual(status, "broken")
        self.assertIn("does not appear", reasons[0])

    def test_gone_repository_is_broken(self):
        self.assertEqual(judge(repo={"state": "gone"})[0], "broken")

    def test_archived_and_unlicensed(self):
        repo = {**REPO, "archived": True, "license": False}
        status, reasons = judge(repo=repo, pinned=[0, ""], imports=imports())
        self.assertEqual(status, "repo")
        self.assertEqual(len(reasons), 2)

    def test_timeout_is_not_a_failure(self):
        self.assertEqual(judge(probe_error="timed out")[0], "unchecked")

    def test_third_party_text_is_inert(self):
        self.assertEqual(check.clean("a`b|c\n@x"), "a'b/c @x")


class Deadlines(unittest.TestCase):
    def test_reads_the_date_in_a_notice(self):
        body = "If we haven't heard by January 26, 2027, we'll remove the listing."
        self.assertEqual(check.deadline_in(body), datetime.date(2027, 1, 26))
        self.assertIsNone(check.deadline_in("Could you support current Pipecat?"))

    def test_sections(self):
        past = {"url": "u", "deadline": datetime.date(2027, 1, 26)}
        future = {"url": "u", "deadline": datetime.date(2027, 3, 1)}
        self.assertEqual(check.section("broken", None, TODAY), "new")
        self.assertEqual(check.section("broken", past, TODAY), "overdue")
        self.assertEqual(check.section("broken", future, TODAY), "waiting")
        self.assertEqual(check.section("broken", {"url": "u", "deadline": None}, TODAY), "waiting")
        self.assertEqual(check.section("ok", past, TODAY), "fixed")
        self.assertIsNone(check.section("ok", None, TODAY))
        self.assertEqual(check.section("unchecked", past, TODAY), "unchecked")

    def test_finds_a_filed_notice(self):
        issue = {
            "title": "Pipecat docs listing: doesn't work",
            "html_url": "https://github.com/a/pipecat-x/issues/1",
            "body": "by January 26, 2027",
        }
        with mock.patch.object(check, "gh", return_value=([issue], 200)):
            found = check.known_issue(ENTRY, "a/pipecat-x", {"filers": ["someone"]})
        self.assertEqual(found["deadline"], datetime.date(2027, 1, 26))

    def test_a_notice_assigned_elsewhere_is_not_reused(self):
        url = "https://github.com/a/pipecat-x/issues/1"
        issue = {"title": "Pipecat docs listing: gone", "html_url": url, "body": ""}
        config = {"filers": ["someone"], "issues": {"other.mdx": url}}
        with mock.patch.object(check, "gh", return_value=([issue], 200)):
            self.assertIsNone(check.known_issue(ENTRY, "a/pipecat-x", config))


if __name__ == "__main__":
    unittest.main()
