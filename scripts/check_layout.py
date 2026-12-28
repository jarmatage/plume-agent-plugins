"""Check what `claude plugin validate` lets through. Usage: check_layout.py [root]"""

import json
import sys
from pathlib import Path


def problems(root):
    marketplace = json.loads((root / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    plugins = {path.resolve() for path in root.glob("plugins/*") if path.is_dir()}
    for entry in marketplace["plugins"]:
        source = entry["source"]
        if not isinstance(source, str):
            continue  # fetched from elsewhere, nothing to check here
        plugin = (root / source).resolve()
        if (plugin / ".claude-plugin" / "plugin.json").is_file():
            plugins.add(plugin)
        else:
            yield "{}: source {} has no .claude-plugin/plugin.json".format(entry["name"], source)
    for plugin in sorted(plugins):
        if (plugin / ".lsp.json").exists():
            yield "{}: .lsp.json is never validated; use lspServers in plugin.json".format(plugin.name)
        if (plugin / "bin").exists():
            yield "{}: claude.ai won't install a plugin with a top-level bin/".format(plugin.name)


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    found = list(problems(root))
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
