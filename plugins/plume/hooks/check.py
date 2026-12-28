"""Hook on three events: hold Claude's finish while a file it edited has an error it introduced.

PreToolUse records the errors a file has before the session's first edit of it,
PostToolUse confirms that the edit was made, and Stop looks for errors that were
not recorded. Only a Stop can block, and a check that fails never does. A hold
always ends: when the errors are gone, when Claude comes back with the files
unchanged, or after TRIES holds in one turn. PreToolUse also tells the user, once
per session, that plume is missing or too old. Standard library only, for Python 3.6.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from difflib import SequenceMatcher

from common import EXTENSIONS, TIMEOUT, uses_plume
from install import advice

SHOWN = 20  # findings listed in one message
ALIKE = 0.6  # how much of a line must be left for its error to be the old one; difflib's own measure
TRIES = 3  # holds in one turn
KEPT = 30 * 24 * 60 * 60  # seconds that an unused session's directory is kept
AGENTS = ("subagent", "workflow")  # background tasks that may be halfway through an edit

REASON = """\
plume found errors in Tcl files you edited, which were not there before your first edit in this session:
{}
Fix each one that your edits caused in the code. If you believe one is wrong, or it comes from someone \
else's change, leave the code as it is: don't silence it with a comment or in plume's configuration, and \
tell the user which one it is and why you left it."""

RELEASED = """\
plume still finds errors that were not there before Claude's first edit of these files. They won't hold \
Claude again in this session:
{}"""

TOO_SLOW = (
    "plume took over {} s to check Tcl, so for the rest of this session Claude's finish is not checked for new "
    "errors. A plume.toml beside the scripts, with `exclude` for large folders, makes plume read less."
).format(TIMEOUT)


def working_directory(path):
    """Where to run plume for the file.

    With a plume.toml, from / as format.py does. Without one, plume reads all the
    Tcl under its working directory, so as little as still covers the project.
    """
    if uses_plume(path):
        return "/"
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    if project and os.path.realpath(path).startswith(os.path.join(os.path.realpath(project), "")):
        return project
    return os.path.dirname(path)


def run_plume(directory, paths, deadline):
    """Return plume's exit code and the errors it found, warnings left out."""
    run = subprocess.run(
        ["plume", "check", "--format", "json", "--force-exclude"] + paths,
        cwd=directory,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=max(0, deadline - time.monotonic()),
    )
    try:
        findings = json.loads(run.stdout.decode("utf-8"))
    except ValueError:
        findings = []  # it printed none, as an older plume does
    return run.returncode, [finding for finding in findings if finding["severity"] == "error"]


def lines_of(path):
    """The file's lines as plume counts them: by \\n only, unlike splitlines.

    They are only compared, so bytes that aren't UTF-8, which plume accepts, may be replaced.
    """
    with open(path, "rb") as file:
        return file.read().decode("utf-8", "replace").split("\n")


def error_of(finding, lines):
    start = finding["range"]["start"]
    return {
        "rule": finding["rule"],
        "message": finding["message"],
        "text": " ".join(lines[start["line"] - 1].split()),
        "place": "{}:{}:{}".format(finding["path"], start["line"], start["column"]),
    }


def same(*keys):
    return lambda error, old: all(error[key] == old[key] for key in keys)


def alike(error, old):
    """The same rule on a line that was edited, as when the proc it calls is renamed."""
    return error["rule"] == old["rule"] and SequenceMatcher(None, error["text"], old["text"]).ratio() >= ALIKE


def new_errors(errors, recorded):
    """The errors left once each recorded one is paired with the one most like it."""
    recorded = list(recorded)
    for match in (same("rule", "text", "message"), same("rule", "text"), same("rule", "message"), alike):
        unpaired = []
        for error in errors:
            for old in recorded:
                if match(error, old):
                    recorded.remove(old)
                    break
            else:
                unpaired.append(error)
        errors = unpaired
    return errors


def listing(errors):
    lines = ["{place}: {rule}: {message}".format(**error) for error in errors[:SHOWN]]
    if len(errors) > SHOWN:
        lines.append("and {} more".format(len(errors) - SHOWN))
    return "\n".join(lines)


def say(message):
    """Tell the user, not Claude."""
    print(json.dumps({"systemMessage": message}))


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as file:
        json.dump(value, file)


def read_json(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


class Session:
    """What is remembered about one session: a record for each file Claude edited in it."""

    def __init__(self, session_id):
        if session_id != os.path.basename(session_id) or session_id.startswith("."):
            raise ValueError("not a session id: " + session_id)
        self.directory = os.path.join(os.environ["CLAUDE_PLUGIN_DATA"], "sessions", session_id)
        self.off = os.path.join(self.directory, "off")  # there once a check took too long
        self.asked = os.path.join(self.directory, "asked")  # there once plume was looked for
        self.held = os.path.join(self.directory, "held.json")  # about the last hold, if it was one

    def create(self):
        """Make the directory, and drop those of sessions long gone."""
        if os.path.isdir(self.directory):
            return
        os.makedirs(self.directory, exist_ok=True)  # another hook may be making it too
        sessions = os.path.dirname(self.directory)
        for name in os.listdir(sessions):
            path = os.path.join(sessions, name)
            try:
                if os.path.getmtime(path) < time.time() - KEPT:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                pass  # another session dropped it first

    def record(self, path):
        # One record for a file edited under two names: plume reports only one of them.
        name = hashlib.sha256(os.path.realpath(path).encode("utf-8")).hexdigest()
        return os.path.join(self.directory, name + ".json")

    def records(self):
        """Every record, by its own file's name."""
        found = {}
        names = os.listdir(self.directory) if os.path.isdir(self.directory) else []
        for name in names:
            path = os.path.join(self.directory, name)
            if name.endswith(".json") and path != self.held:
                found[path] = read_json(path)
        return found


def advise(session, deadline):
    """Before the session's first edit of Tcl, tell the user if plume is missing or too old. Return whether it did."""
    session.create()
    try:
        # First of all, so that whatever fails later it is never said twice.
        open(session.asked, "x").close()
    except FileExistsError:
        return False
    message = advice(deadline)
    if message:
        say(message)
    return message is not None


def pending(record):
    """Where a record waits until the edit it was made for has gone through."""
    return record[: -len(".json")] + ".pending"


def before_edit(session, path, deadline):
    record = session.record(path)
    if os.path.exists(record):
        return
    if os.path.exists(pending(record)):
        os.remove(pending(record))  # from an edit that was refused; the file may have changed since
    errors = []
    if os.path.exists(path):
        lines = lines_of(path)
        code, findings = run_plume(working_directory(path), [path], deadline)
        if code not in (0, 1):
            return  # its old errors are unknown, so no later one can be called new
        errors = [error_of(finding, lines) for finding in findings]
    write_json(pending(record), {"path": path, "errors": errors})


def after_edit(session, path):
    # Don't read the file here: format.py runs at the same time and may be rewriting it.
    record = session.record(path)
    if os.path.exists(pending(record)):
        os.replace(pending(record), record)


def errors_to_fix(records, deadline):
    """The new errors in each record's file, by record."""
    by_path = {value["path"]: record for record, value in records.items() if os.path.isfile(value["path"])}
    by_directory = {}
    for path in sorted(by_path):
        by_directory.setdefault(working_directory(path), []).append(path)
    found = {}
    for directory, paths in by_directory.items():
        _, findings = run_plume(directory, paths, deadline)
        for path in paths:
            own = [finding for finding in findings if finding["path"] == path]
            if own:
                lines = lines_of(path)
                errors = [error_of(finding, lines) for finding in own]
                errors = new_errors(errors, records[by_path[path]]["errors"])
                if errors:
                    found[by_path[path]] = errors
    return found


def digest_of(records):
    """Changes when any of the recorded files does, or when there is another one."""
    digest = hashlib.sha256()
    for path in sorted(value["path"] for value in records.values()):
        content = b"gone"
        if os.path.isfile(path):
            with open(path, "rb") as file:
                content = hashlib.sha256(file.read()).digest()
        digest.update(hashlib.sha256(path.encode("utf-8")).digest() + content)
    return digest.hexdigest()


def stop(session, event, deadline):
    if not event.get("stop_hook_active") and os.path.exists(session.held):
        os.remove(session.held)  # from an earlier turn
    if any(task.get("type") in AGENTS for task in event.get("background_tasks") or []):
        return  # another Stop follows when it reports
    held = read_json(session.held) if os.path.exists(session.held) else None
    records = session.records()
    found = errors_to_fix(records, deadline)
    if not found:
        if held:
            os.remove(session.held)
        return
    errors = [error for errors in found.values() for error in errors]
    tries = held["tries"] if held else 0
    digest = digest_of(records)
    if tries >= TRIES or (held and held["digest"] == digest):
        for record, left in found.items():
            write_json(record, dict(records[record], errors=records[record]["errors"] + left))
        os.remove(session.held)
        say(RELEASED.format(listing(errors)))
        return
    write_json(session.held, {"tries": tries + 1, "digest": digest})
    print(json.dumps({"decision": "block", "reason": REASON.format(listing(errors))}))


def main():
    deadline = time.monotonic() + TIMEOUT
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    session = Session(event["session_id"])
    if os.path.exists(session.off):
        return
    try:
        if event["hook_event_name"] == "Stop":
            stop(session, event, deadline)
            return
        path = event["tool_input"]["file_path"]
        if os.path.isabs(path) and path.endswith(EXTENSIONS):
            if event["hook_event_name"] == "PreToolUse":
                # A hook may print only one answer, and without a good plume there is nothing to record.
                if not advise(session, deadline):
                    before_edit(session, path, deadline)
            else:
                after_edit(session, path)
    except subprocess.TimeoutExpired:
        session.create()
        write_json(session.off, True)
        say(TOO_SLOW)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # no plume, input of another shape, a full disk: never Claude's problem
