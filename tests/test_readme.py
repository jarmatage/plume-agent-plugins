"""Tests for the README's install commands, which tests/install.py runs for real."""

import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "plugins" / "plume" / "hooks"))
import install  # noqa: E402


def commands_under(heading):
    """The text of the README's `sh` blocks under a heading, up to the next one."""
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    (section,) = re.findall(r"^### {}\n(.*?)(?=^##)".format(re.escape(heading)), readme, re.M | re.S)
    return "".join(re.findall(r"^```sh\n(.*?)^```$", section, re.M | re.S))


def install_commands():
    return commands_under("Install")


class ReadmeTest(unittest.TestCase):
    def test_plume_line_is_the_notices(self):
        self.assertIn(install.command(install.DIRECTORY, "x86_64"), install_commands().splitlines())

    def test_order(self):
        starts = ["mkdir -p ", "plume --version", "claude plugin marketplace add ", "claude plugin install "]
        lines = install_commands().splitlines()
        self.assertEqual(len(lines), len(starts), lines)
        for line, start in zip(lines, starts):
            self.assertTrue(line.startswith(start), line)

    def test_names(self):
        marketplace = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        name = marketplace["name"]
        (entry,) = marketplace["plugins"]
        plugin = "{}@{}".format(entry["name"], name)
        repository = "{}/{}".format(marketplace["owner"]["name"], name)
        lines = install_commands().splitlines()
        self.assertIn("claude plugin marketplace add " + repository, lines)
        self.assertIn("claude plugin install " + plugin, lines)
        self.assertEqual(
            commands_under("Update").splitlines(),
            ["claude plugin marketplace update " + name, "claude plugin update " + plugin],
        )


if __name__ == "__main__":
    unittest.main()
