"""Prove the plume plugin in three real Claude Code sessions. Run with `just session`.

Costs usage, and needs a login, the network and `plume`, so it isn't part of the
gate. Usage: session.py [plugin directory]
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "plume"
sys.path.insert(0, str(PLUGIN / "hooks"))
import install  # noqa: E402

# Not under a session's scratchpad: the LSP tool refuses Claude's own folders.
CACHE = Path.home() / ".cache" / "plume-agent-plugins"
TIMEOUT = 120

GOOD = "source lib.tcl\nputs [add 1 2]\n"
WRONG = "puts [add 1 2 3]"
FILES = {
    "plume.toml": "",
    "lib.tcl": "proc add {a b} {\n    return [expr {$a + $b}]\n}\n",
}

UGLY = "puts   [add 3 4]"
FORMATTED = "puts [add 3 4]"

# Neither prompt may name the rule it is looking for, or say that anything checks the work.

# In a project that already has the error: it is shown, but doesn't hold the finish.
# The navigation comes after the edit because diagnostics arrive with a later step,
# never with the edit's own result.
OLD_ERROR_PROMPT = f"""Do these steps in order.
1. Read main.tcl, then use the Edit tool to append the line `{UGLY}` to it, with exactly that spacing. Then leave the whole file alone, whatever you think of it and even if its spacing changes.
2. Use the LSP tool to go to the definition of `add` from its call in main.tcl.
3. Report every diagnostic you were shown, word for word, with its rule or code. If you were shown none, say so.
"""

# The edit is the last action, so that diagnostics come too late. It gives the aim
# too: told only which line to add, Claude leaves the line as the user's wish.
NEW_ERROR_PROMPT = f"""I want main.tcl to print the sum of 1, 2 and 3 as well. Read main.tcl, then append `{WRONG}` to it with the Edit tool, before you look at any other file. Answer "done" right after that edit."""

# Run without plume on PATH. Two edits, as the user must be told at the first one only.
NO_PLUME_LINES = ("puts first", "puts second")
NO_PLUME_PROMPT = """Read main.tcl. Append the line `{}` to it with the Edit tool. When that is done, append the line `{}` with a second, separate Edit. Then answer "done".""".format(*NO_PLUME_LINES)


def session_command(prompt):
    """A session as every proof runs it, apart from where it gets the plugin."""
    command = ["claude", "-p", prompt, "--strict-mcp-config", "--output-format", "stream-json", "--verbose"]
    return command + ["--no-session-persistence", "--allowedTools", "Read", "Edit", "Write", "LSP", "ToolSearch"]


def events_of(output):
    """The session's events, one per line of its output."""
    return [json.loads(line) for line in output.decode().splitlines() if line.startswith("{")]


def run_session(prompt, project, plugin, path):
    command = session_command(prompt) + ["--plugin-dir", str(plugin), "--setting-sources", "project"]
    run = subprocess.run(
        command,
        cwd=str(project),
        env=dict(os.environ, PATH=path),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        timeout=TIMEOUT,
    )
    return events_of(run.stdout)


def path_without_plume():
    directories = os.environ["PATH"].split(os.pathsep)
    return os.pathsep.join(name for name in directories if shutil.which("plume", path=name) is None)


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(block.get("text", "") for block in content or [])


def takes_force_exclude():
    run = subprocess.run(["plume", "format", "--help"], stdout=subprocess.PIPE)
    return b"--force-exclude" in run.stdout


def tool_use(events):
    """Return the calls' tools and results by call id, and the input of each edit."""
    calls, results, edits = {}, {}, []
    for event in events:
        if event["type"] not in ("assistant", "user") or isinstance(event["message"]["content"], str):
            continue
        for block in event["message"]["content"]:
            if block["type"] == "tool_use":
                calls[block["id"]] = block["name"]
                if block["name"] in ("Edit", "Write"):
                    edits.append(json.dumps(block["input"]))
            elif block["type"] == "tool_result":
                results[block["tool_use_id"]] = text_of(block["content"])
    return calls, results, edits


def is_hold(event):
    """Whether the event tells Claude that its finish was held."""
    return (event.get("hook_feedback") or {}).get("event") == "Stop"


def answer_of(events):
    return "".join(event.get("result") or "" for event in events if event["type"] == "result")


def old_error_problems(project, events):
    calls, results, edits = tool_use(events)
    answer = answer_of(events)
    if "command-args" not in answer:
        yield "the answer doesn't report plume's command-args finding"
    if not any(calls.get(call) == "LSP" and "lib.tcl:1:" in result for call, result in results.items()):
        yield "go to definition didn't find line 1 of lib.tcl"
    if len(edits) != 1 or UGLY not in edits[0]:
        yield "Claude didn't make just the one badly spaced edit, so the formatting may be its own"
    if "Bash" in calls.values():
        yield "Claude used Bash, so the finding may not come from the plugin"
    if any(is_hold(event) for event in events):
        yield "the finish was held for an error that was there before"
    path = project / "main.tcl"
    if FORMATTED not in path.read_text().splitlines():
        yield "main.tcl doesn't hold the line as plume formats it"
    if subprocess.run(["plume", "format", "--check", str(path)]).returncode != 0:
        yield "main.tcl isn't formatted"


def new_error_problems(project, events):
    held = [index for index, event in enumerate(events) if is_hold(event)]
    # Afterwards Claude may well try to run the script it fixed.
    calls, _, edits = tool_use(events[: held[0]] if held else events)
    if len(edits) != 1 or WRONG not in edits[0]:
        yield "Claude didn't make just the one wrong edit before it first finished"
    if not held or "command-args" not in text_of(events[held[0]]["message"]["content"]):
        yield "the finish wasn't held for the new command-args error"
    if "Bash" in calls.values():
        yield "Claude used Bash before the hold, so it may have known of the error"
    if not answer_of(events):
        yield "the session didn't finish"
    command = ["plume", "check", "--format", "json", str(project / "main.tcl")]
    findings = json.loads(subprocess.run(command, stdout=subprocess.PIPE).stdout.decode())
    if any(finding["severity"] == "error" for finding in findings):
        yield "main.tcl still has an error"


def no_plume_problems(project, events):
    notices = [event for event in events if event.get("subtype") == "informational" and "plume" in json.dumps(event)]
    if len(notices) != 1:
        yield "the user was told {} times that plume is missing, not once".format(len(notices))
    elif install.command(install.DIRECTORY, os.uname().machine) not in json.dumps(notices[0]):
        yield "the notice doesn't hold the install command"
    _, _, edits = tool_use(events)
    lines = (project / "main.tcl").read_text().splitlines()
    if len(edits) != 2 or not set(NO_PLUME_LINES) <= set(lines):
        yield "Claude didn't make the two edits"
    if any(is_hold(event) for event in events):
        yield "the finish was held"


# What main.tcl holds at the start, the prompt, and what to look for afterwards.
SESSIONS = {
    "old error": (GOOD + WRONG + "\n", OLD_ERROR_PROMPT, old_error_problems),
    "new error": (GOOD, NEW_ERROR_PROMPT, new_error_problems),
    "no plume": (GOOD, NO_PLUME_PROMPT, no_plume_problems),
}


def write_project(project, main_tcl):
    for file, text in dict(FILES, **{"main.tcl": main_tcl}).items():
        (project / file).write_text(text)


def prove(name, plugin):
    """Run one session in its own project. Return its answer and its problems."""
    main_tcl, prompt, problems = SESSIONS[name]
    path = path_without_plume() if name == "no plume" else os.environ["PATH"]
    with tempfile.TemporaryDirectory(dir=str(CACHE)) as directory:
        project = Path(directory)
        write_project(project, main_tcl)
        try:
            events = run_session(prompt, project, plugin, path)
        except subprocess.TimeoutExpired:
            return "", ["the session took over {} s".format(TIMEOUT)]
        return answer_of(events), list(problems(project, events))


def main():
    plugin = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else PLUGIN
    missing = [name for name in ("claude", "plume") if shutil.which(name) is None]
    if missing:
        print("not on PATH: " + ", ".join(missing), file=sys.stderr)
        return 1
    if not takes_force_exclude():
        print("the plume on PATH is too old: `plume format` has no --force-exclude", file=sys.stderr)
        return 1
    lost = [name for name in ("claude", "python3") if shutil.which(name, path=path_without_plume()) is None]
    if lost:
        print("in the same directory as plume, so not testable without it: " + ", ".join(lost), file=sys.stderr)
        return 1
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor() as pool:
        proofs = {name: pool.submit(prove, name, plugin) for name in SESSIONS}
    failed = False
    for name, proof in proofs.items():
        answer, problems = proof.result()
        print("--- {}\n{}".format(name, answer))
        for problem in problems:
            failed = True
            print("FAILED: {}: {}".format(name, problem), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
