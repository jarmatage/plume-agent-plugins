"""Prove the README's install commands in a clean AlmaLinux 8 container. Run with `just install`.

Costs usage, and needs Docker, the network, `plume` and CLAUDE_CODE_OAUTH_TOKEN,
so it isn't part of the gate. Usage: install.py [--local]

With --local the plugin comes from this checkout's current commit instead of
GitHub; everything else is the same.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from session import (
    CACHE,
    GOOD,
    OLD_ERROR_PROMPT,
    TIMEOUT,
    WRONG,
    answer_of,
    events_of,
    old_error_problems,
    session_command,
    write_project,
)
from test_readme import REPO, install_commands

IMAGE = "plume-agent-plugins-install"
DOCKERFILE = "FROM almalinux:8\nRUN dnf install -y -q git-core python3 && dnf clean all\n"
HOME = "/home/user"  # the container's
TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
INSTALL_TIMEOUT = 180

# Only where git finds the marketplace changes. Both spellings of its URL, as git swaps a prefix.
GITCONFIG = """\
[safe]
	directory = *
[url "file:///repo"]
	insteadOf = https://github.com/jarmatage/plume-agent-plugins.git
	insteadOf = https://github.com/jarmatage/plume-agent-plugins
"""

CLEAN = "if command -v plume; then echo 'plume is there before the install' >&2; exit 1; fi\n"


def missing():
    for name in ("claude", "docker", "plume"):
        if shutil.which(name) is None:
            yield name + " on PATH"
    if shutil.which("docker") and subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL).returncode != 0:
        yield "a running Docker"
    if not os.environ.get(TOKEN):
        yield TOKEN + ": make it with `claude setup-token`"


def prepare_home(home, local):
    """Give the container's home a project with an old error, and nothing of the host's own."""
    # Docker would make a missing mount point as root.
    (home / ".local" / "bin").mkdir(parents=True)
    (home / ".local" / "bin" / "claude").touch()
    if local:
        (home / ".gitconfig").write_text(GITCONFIG)
    project = home / "project"
    project.mkdir()
    write_project(project, GOOD + WRONG + "\n")
    return project


def run_in_container(command, home, local, seconds, **options):
    docker = ["docker", "run", "--rm", "--init", "--user", "{}:{}".format(os.getuid(), os.getgid())]
    docker += ["--volume", "{}:{}".format(home, HOME), "--workdir", HOME + "/project"]
    claude = os.path.realpath(shutil.which("claude"))
    docker += ["--volume", "{}:{}/.local/bin/claude:ro".format(claude, HOME)]
    if local:
        docker += ["--volume", "{}:/repo:ro".format(REPO)]
    docker += ["--env", "HOME=" + HOME, "--env", "DISABLE_AUTOUPDATER=1"]
    docker += ["--env", "PATH={}/.local/bin:/usr/local/bin:/usr/bin:/bin".format(HOME)]
    docker += ["--env", TOKEN]  # by name, so that the token is never on a command line
    # A timeout of subprocess would stop the client and leave the container running.
    docker += [IMAGE, "timeout", str(seconds)] + command
    return subprocess.run(docker, stdin=subprocess.DEVNULL, **options)


def main():
    if sys.argv[1:] not in ([], ["--local"]):
        print("usage: install.py [--local]", file=sys.stderr)
        return 2
    local = bool(sys.argv[1:])
    lacking = list(missing())
    if lacking:
        print("missing: " + "\nmissing: ".join(lacking), file=sys.stderr)
        return 1
    subprocess.run(["docker", "build", "--quiet", "--tag", IMAGE, "-"], input=DOCKERFILE.encode(), check=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(CACHE)) as directory:
        home = Path(directory)
        project = prepare_home(home, local)
        script = ["sh", "-e", "-x", "-c", CLEAN + install_commands()]
        if run_in_container(script, home, local, INSTALL_TIMEOUT).returncode != 0:
            print("FAILED: the README's install commands", file=sys.stderr)
            return 1
        # Neither --plugin-dir nor --setting-sources: either would bypass the installed plugin.
        run = run_in_container(
            session_command(OLD_ERROR_PROMPT), home, local, TIMEOUT, stdout=subprocess.PIPE
        )
        events = events_of(run.stdout)
        problems = list(old_error_problems(project, events))
    if run.returncode == 124:
        problems.insert(0, "the session took over {} s".format(TIMEOUT))
    print("--- installed\n" + answer_of(events))
    for problem in problems:
        print("FAILED: " + problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
