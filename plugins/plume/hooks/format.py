"""PostToolUse hook: format the Tcl file Claude just edited, if its project uses plume.

Never blocks an edit: it always exits 0, and it speaks only when a config file is
broken. Standard library only, for Python 3.6.
"""

import json
import os
import subprocess
import sys

from common import EXTENSIONS, TIMEOUT, uses_plume

ERROR = "plume: error: "  # an older plume rejects the flag with a bare "error: "


def config_errors(path):
    """Format the file. Return plume's errors about config files, not about the file itself."""
    # Run from /, as plume also reads the config above its working directory, and
    # Claude's moves: an outer project's `exclude` would count only sometimes.
    run = subprocess.run(
        ["plume", "format", "--force-exclude", path],
        cwd="/",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=TIMEOUT,
    )
    about_file = "{}{}:".format(ERROR, path)
    lines = run.stderr.decode("utf-8", "replace").splitlines()
    return [line for line in lines if line.startswith(ERROR) and not line.startswith(about_file)]


def main():
    path = json.loads(sys.stdin.buffer.read().decode("utf-8"))["tool_input"]["file_path"]
    if not (os.path.isabs(path) and path.endswith(EXTENSIONS) and uses_plume(path)):
        return
    errors = config_errors(path)
    if errors:
        context = (
            "plume could not format {} because its configuration is broken. Until this is fixed, "
            "plume's findings on Tcl files may be missing too:\n{}"
        ).format(path, "\n".join(errors))
        output = {"hookEventName": "PostToolUse", "additionalContext": context}
        print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # no plume, one that hangs, input of another shape: never Claude's problem
