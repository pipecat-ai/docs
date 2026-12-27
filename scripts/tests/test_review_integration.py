import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "review-integration.py"
spec = importlib.util.spec_from_file_location("review_integration", SCRIPT)
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


class VersionCap(unittest.TestCase):
    def test_upper_bound_below_latest_excludes_it(self):
        self.assertTrue(review.excludes("pipecat-ai<1.19,>=1.4.0", "1.19.0"))

    def test_extras_and_markers_are_ignored(self):
        requirement = 'pipecat-ai[runner,webrtc]>=1.4; python_version >= "3.11"'
        self.assertFalse(review.excludes(requirement, "1.19.0"))

    def test_next_major_cap_allows_latest(self):
        self.assertFalse(review.excludes("pipecat-ai>=1.19,<2", "1.19.0"))

    def test_exact_and_compatible_pins(self):
        self.assertTrue(review.excludes("pipecat-ai==1.18.0", "1.19.0"))
        self.assertTrue(review.excludes("pipecat-ai~=1.18.0", "1.19.0"))
        self.assertFalse(review.excludes("pipecat-ai~=1.18", "1.19.0"))


class DemoVideo(unittest.TestCase):
    def test_uploads_and_video_links_count(self):
        self.assertTrue(review.has_video("https://github.com/user-attachments/assets/abc"))
        self.assertTrue(review.has_video("[demo](https://youtu.be/abc)"))

    def test_uploaded_images_do_not_count(self):
        url = "https://github.com/user-attachments/assets/abc"
        self.assertFalse(review.has_video(f'<img width="10" src="{url}" />'))
        self.assertFalse(review.has_video(f"![screenshot]({url})"))


class Requirements(unittest.TestCase):
    def fixes(self, files):
        with tempfile.TemporaryDirectory() as directory:
            for name, text in files.items():
                path = Path(directory) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            results = review.repo_checks(Path(directory), "1.19.0")
        return [label for label, ok, fix in results if fix and not ok]

    def test_license_and_readme_are_required(self):
        self.assertEqual(self.fixes({}), ["License file", "README"])

    def test_guesses_from_filenames_are_not(self):
        self.assertEqual(self.fixes({"LICENSE": "", "README.md": ""}), [])

    def test_only_the_root_project_can_fail_on_its_pipecat_cap(self):
        project = '[project]\ndependencies = ["pipecat-ai<1.19"]\n'
        files = {"LICENSE": "", "README.md": "", "examples/pyproject.toml": project}
        self.assertEqual(self.fixes(files), [])
        self.assertEqual(len(self.fixes({**files, "pyproject.toml": project})), 1)


class InstallCommands(unittest.TestCase):
    def test_plain_and_extra_names(self):
        page = '```bash\nuv add pipecat-foo\n```\n`uv add "floe-guard[pipecat]"`'
        self.assertEqual(review.pypi_names(page), ["pipecat-foo", "floe-guard"])

    def test_pipecat_itself_and_git_installs_are_skipped(self):
        page = (
            'uv add "pipecat-ai[daily,openai]" pipecat-foo\n'
            "uv add git+https://github.com/a/b.git\n"
            'uv add "pipecat-bar @ git+https://github.com/a/bar"\n'
        )
        self.assertEqual(review.pypi_names(page), ["pipecat-foo"])

    def test_prose_after_the_command_is_not_a_package(self):
        self.assertEqual(review.pypi_names("Run `uv add pipecat-foo` first."), ["pipecat-foo"])


if __name__ == "__main__":
    unittest.main()
