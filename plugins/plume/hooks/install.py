"""What to tell the user when plume is missing or too old. Standard library only, for Python 3.6."""

import os
import platform
import re
import shlex
import shutil
import subprocess
import time

NEEDED = (0, 2, 0)
DIRECTORY = "~/.local/bin"  # where plume goes, unless an old one can be replaced
MACHINES = ("x86_64", "aarch64")  # those that plume has a Linux binary for
ELSEWHERE = "https://github.com/jarmatage/plume#install"

UNCHECKED = "the Tcl that Claude edits isn't formatted or checked for new errors before Claude finishes"
NOTHING = "Claude isn't shown plume's findings and can't navigate Tcl, and " + UNCHECKED


def command(directory, machine):
    """The one line that installs plume. tests/test_readme.py holds the README to it."""
    archive = "plume-{}-unknown-linux-musl".format(machine)
    if directory != DIRECTORY:
        directory = shlex.quote(directory)
    return (
        "mkdir -p {0} && curl -fsSL https://github.com/jarmatage/plume/releases/latest/download/{1}.tar.gz "
        "| tar -xz -C {0} --strip-components 1 {1}/plume"
    ).format(directory, archive)


def answer_of(plume, deadline):
    """The first line that `plume --version` prints, or how it failed."""
    try:
        run = subprocess.run(
            [plume, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=max(0, deadline - time.monotonic()),
        )
    except OSError as error:
        return error.strerror or "an error"
    lines = run.stdout.decode("utf-8", "replace").strip().splitlines()
    return lines[0][:200] if lines else "nothing, with exit code {}".format(run.returncode)


def path_advice(old):
    """What the user must do to PATH for a plume in DIRECTORY to be found before the old one, if there is one."""
    directories = [os.path.realpath(name) for name in os.environ.get("PATH", "").split(os.pathsep) if name]
    own = os.path.realpath(os.path.expanduser(DIRECTORY))
    if own not in directories:
        advice = "{} is not on your PATH: add it".format(DIRECTORY)
        return advice + (", before {}.".format(old) if old else ".")
    if old and directories.index(own) > directories.index(os.path.realpath(old)):
        return "{} must come before {} on your PATH.".format(DIRECTORY, old)
    return None


def advice(deadline):
    """The message for the user, or None if plume is there and new enough."""
    plume = shutil.which("plume")
    directory, old, replaced = DIRECTORY, None, None
    if plume is None:
        problem = "The plume plugin found no `plume` on your PATH, so {}.".format(NOTHING)
    else:
        plume = os.path.abspath(plume)
        answer = answer_of(plume, deadline)
        version = re.match(r"plume (\d+)\.(\d+)\.(\d+)", answer)
        if version and tuple(map(int, version.groups())) >= NEEDED:
            return None
        problem = "The plume plugin needs plume {} or later, but `{} --version` answered: {}. So {}.".format(
            ".".join(map(str, NEEDED)), plume, answer, UNCHECKED if version else NOTHING
        )
        old = os.path.dirname(plume)
        if old == os.path.expanduser(DIRECTORY):
            old, replaced = None, plume
        elif version and os.access(old, os.W_OK | os.X_OK):  # else it may be another program of that name
            directory, old, replaced = old, None, plume
    last = "Then start a new Claude Code session."
    machine = platform.machine()
    if platform.system() != "Linux" or machine not in MACHINES:
        return "{}\nTo install plume, see {}\n{}".format(problem, ELSEWHERE, last)
    lines = [problem, "To install plume, run:", "", command(directory, machine), ""]
    if replaced:
        lines.append("It replaces {}.".format(replaced))
    if directory == DIRECTORY:
        lines.append(path_advice(old))
    return "\n".join(line for line in lines + [last] if line is not None)
