"""Tests for `just validate`: it passes this repository and fails broken copies of it."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MANIFEST = "plugins/plume/.claude-plugin/plugin.json"


class ValidateTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "repo"
        shutil.copytree(str(REPO), str(self.root), ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def validate(self):
        # `validate`, never `check`: that would run these tests again.
        run = subprocess.run(
            ["just", "validate"], cwd=str(self.root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        return run.returncode, run.stdout.decode()

    def assert_fails(self, message):
        code, output = self.validate()
        self.assertNotEqual(code, 0, output)
        self.assertIn(message, output)

    def test_passes_untouched(self):
        code, output = self.validate()
        self.assertEqual(code, 0, output)

    def test_unknown_key_in_lsp_servers(self):
        path = self.root / MANIFEST
        manifest = json.loads(path.read_text())
        manifest["lspServers"]["plume"]["colour"] = "blue"
        path.write_text(json.dumps(manifest))
        self.assert_fails("colour")

    def test_unknown_key_in_marketplace(self):
        path = self.root / ".claude-plugin/marketplace.json"
        marketplace = json.loads(path.read_text())
        marketplace["colour"] = "blue"
        path.write_text(json.dumps(marketplace))
        self.assert_fails("colour")

    def test_missing_source_directory(self):
        # Beside the real plugin, so that only the layout check can notice.
        path = self.root / ".claude-plugin/marketplace.json"
        marketplace = json.loads(path.read_text())
        marketplace["plugins"].append({"name": "ghost", "source": "./plugins/ghost", "description": "Not there"})
        path.write_text(json.dumps(marketplace))
        self.assert_fails("source ./plugins/ghost has no .claude-plugin/plugin.json")

    def test_lsp_json(self):
        (self.root / "plugins/plume/.lsp.json").write_text("{}")
        self.assert_fails(".lsp.json is never validated")

    def test_top_level_bin(self):
        (self.root / "plugins/plume/bin").mkdir()
        self.assert_fails("top-level bin/")


if __name__ == "__main__":
    unittest.main()
