"""What the hook tests share: the command in hooks.json, run on throwaway projects with the real plume."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "plume"
MATCHERS = {"PreToolUse": {"Edit", "Write"}, "PostToolUse": {"Edit", "Write"}, "Stop": {""}}


def require_plume():
    if shutil.which("plume") is None:
        raise RuntimeError("these tests need plume 0.2.0 or later on PATH")
    help_text = subprocess.run(["plume", "format", "--help"], stdout=subprocess.PIPE, check=True).stdout
    if b"--force-exclude" not in help_text:
        raise RuntimeError("the plume on PATH is too old: `plume format` has no --force-exclude")


def hook_command(event, script):
    """The command that Claude Code runs on `event` for `script`, whichever tool made the edit."""
    config = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    (found,) = [
        (entry.get("matcher", ""), handler["command"])
        for entry in config["hooks"][event]
        for handler in entry["hooks"]
        if "/{}\"".format(script) in handler["command"]
    ]
    matcher, command = found
    if set(matcher.split("|")) != MATCHERS[event]:
        raise AssertionError("unexpected matcher: " + matcher)
    return command


class HookCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        require_plume()

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name).resolve()
        self.project = self.scratch / "project"
        self.data = self.scratch / "data"
        for directory in (self.project, self.data, self.scratch / "config"):
            directory.mkdir()
        self.env = dict(
            os.environ,
            CLAUDE_PLUGIN_ROOT=str(PLUGIN),
            CLAUDE_PLUGIN_DATA=str(self.data),
            CLAUDE_PROJECT_DIR=str(self.project),
            XDG_CONFIG_HOME=str(self.scratch / "config"),
        )

    def write(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def only_on_path(self, *programs):
        """Leave nothing on the hook's PATH but these."""
        path = self.scratch / "path"
        path.mkdir()
        for program in programs:
            (path / program).symlink_to(shutil.which(program))
        self.env["PATH"] = str(path)
        return path

    def run_hook(self, event, script, stdin, cwd=None):
        """Run the hook, which must always exit 0 without a complaint, and return what it printed."""
        run = subprocess.run(
            ["/bin/sh", "-c", hook_command(event, script)],
            input=stdin,
            cwd=str(cwd or self.scratch),
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual((run.returncode, run.stderr), (0, b""))
        return run.stdout.decode()
