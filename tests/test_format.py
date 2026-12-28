"""Tests for the format hook: the command in hooks.json, run on throwaway projects with the real plume."""

import json
import subprocess
import unittest

from hook_case import HookCase, hook_command

UGLY = "if {1} {\nputs   hi\n}\n"


class FormatTest(HookCase):
    def write(self, name, text=UGLY):
        return super().write(name, text)

    def edited(self, path, cwd=None):
        event = {"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(path)}}
        return self.run_hook("PostToolUse", "format.py", json.dumps(event).encode(), cwd)

    def assert_formatted(self, path):
        self.assertEqual(self.edited(path), "")
        self.assertNotEqual(path.read_text(encoding="utf-8"), UGLY)
        check = ["plume", "format", "--check", str(path)]
        run = subprocess.run(check, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(run.returncode, 0, run.stdout.decode())

    def assert_untouched(self, path, cwd=None):
        before = path.read_bytes()
        self.assertEqual(self.edited(path, cwd), "")
        self.assertEqual(path.read_bytes(), before)

    def test_formats_each_extension(self):
        self.write("plume.toml", "")
        for extension in ("tcl", "tm", "sdc", "upf"):
            with self.subTest(extension):
                self.assert_formatted(self.write("a." + extension))

    def test_plume_toml_two_directories_up(self):
        self.write("plume.toml", "")
        self.assert_formatted(self.write("flow/place/a.tcl"))

    def test_no_plume_toml(self):
        self.assert_untouched(self.write("a.tcl"))

    def test_directory_named_plume_toml(self):
        (self.project / "plume.toml").mkdir()
        self.assert_untouched(self.write("a.tcl"))

    def test_excluded(self):
        self.write("plume.toml", 'exclude = ["vendor"]\n')
        self.assert_untouched(self.write("vendor/a.tcl"))

    def test_excluded_by_an_outer_project(self):
        self.write("plume.toml", 'exclude = ["vendor"]\n')
        inner = self.write("vendor/lib/plume.toml", "").parent
        self.assert_untouched(self.write("vendor/lib/a.tcl"), cwd=inner)

    def test_other_extension(self):
        self.write("plume.toml", "")
        self.assert_untouched(self.write("a.md"))

    def test_syntax_error(self):
        self.write("plume.toml", "")
        self.assert_untouched(self.write("a.tcl", UGLY + "puts {\n"))

    def test_not_utf8(self):
        self.write("plume.toml", "")
        path = self.write("a.tcl")
        path.write_bytes(b'puts   "\xe9"\n')
        self.assert_untouched(path)

    def test_no_plume(self):
        self.write("plume.toml", "")
        self.only_on_path("python3")
        self.assert_untouched(self.write("a.tcl"))

    def test_no_python(self):
        self.write("plume.toml", "")
        self.only_on_path("plume")
        self.assert_untouched(self.write("a.tcl"))

    def test_plume_too_old(self):
        self.write("plume.toml", "")
        old = self.only_on_path("python3") / "plume"
        old.write_text("#!/bin/sh\necho \"error: unexpected argument '--force-exclude' found\" >&2\nexit 2\n")
        old.chmod(0o755)
        self.assert_untouched(self.write("a.tcl"))

    def test_unexpected_input(self):
        for stdin in (b"", b"{", b"[]", b"{}", b'{"tool_input": {"file_path": 1}}', b"\xff"):
            with self.subTest(stdin):
                self.assertEqual(self.run_hook("PostToolUse", "format.py", stdin), "")

    def test_missing_script(self):
        # python3 exits 2 for a missing script, which would show Claude an error.
        command = hook_command("PostToolUse", "format.py")
        run = subprocess.run(
            ["/bin/sh", "-c", command],
            env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(self.scratch)),
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.assertEqual(run.returncode, 0)

    def assert_reports(self, path, *expected):
        before = path.read_bytes()
        output = json.loads(self.edited(path))["hookSpecificOutput"]
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(output["hookEventName"], "PostToolUse")
        for text in expected:
            self.assertIn(text, output["additionalContext"])

    def test_broken_config(self):
        config = self.write("plume.toml", "colour = 1\n")
        self.assert_reports(self.write("a.tcl"), "{}:1: ".format(config), "colour")

    def test_missing_signature_file(self):
        for name in ("gone.toml", "gone.sig"):
            with self.subTest(name):
                self.write("plume.toml", '[project]\nsignatures = ["{}"]\n'.format(name))
                self.assert_reports(self.write("a.tcl"), name + ": ")


if __name__ == "__main__":
    unittest.main()
