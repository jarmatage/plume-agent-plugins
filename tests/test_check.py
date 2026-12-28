"""Tests for the finish check: sequences of hook events on throwaway projects, with the real plume."""

import json
import os
import platform
import shutil
import sys
import time
import unittest
from unittest import mock

from hook_case import PLUGIN, HookCase

sys.path.insert(0, str(PLUGIN / "hooks"))
import install  # noqa: E402

LIB = "proc add {a b} {\n    return [expr {$a + $b}]\n}\n"
GOOD = "source lib.tcl\nputs [add 1 2]\n"
WRONG = "puts [add 1 2 3]\n"
BAD = GOOD + WRONG
WARNING = "set x 1\nset y [expr $x + 1]\n"


class CheckCase(HookCase):
    def setUp(self):
        super().setUp()
        self.write("plume.toml", "")
        self.write("lib.tcl", LIB)
        self.session = "session-1"

    def event(self, event, cwd=None, **fields):
        """Run the check's hook for an event and return what it answered, or None."""
        fields = dict(fields, hook_event_name=event, session_id=self.session)
        output = self.run_hook(event, "check.py", json.dumps(fields).encode(), cwd)
        return json.loads(output) if output else None

    def before(self, path, tool="Edit"):
        return self.event("PreToolUse", tool_name=tool, tool_input={"file_path": str(path)})

    def after(self, path, tool="Edit"):
        return self.event("PostToolUse", tool_name=tool, tool_input={"file_path": str(path)})

    def edit(self, name, text, tool="Edit"):
        """One edit by Claude, with the hooks around it."""
        path = self.project / name
        self.assertIsNone(self.before(path, tool))
        self.write(name, text)
        self.assertIsNone(self.after(path, tool))
        return path

    def stop(self, again=False, **fields):
        return self.event("Stop", stop_hook_active=again, **fields)

    def assert_held(self, *places, **stop):
        """The finish is held for errors at exactly these `<path>:<line>` places."""
        output = self.stop(**stop)
        self.assertIsNotNone(output, "not held")
        self.assertEqual(output["decision"], "block")
        self.assertEqual(self.listed(output["reason"]), sorted(places))
        return output["reason"]

    def listed(self, text):
        root = str(self.scratch) + "/"
        lines = [line for line in text.splitlines() if line.startswith(root)]
        return sorted(":".join(line[len(str(self.project)) + 1 :].split(":")[:2]) for line in lines)

    def assert_free(self, **stop):
        self.assertIsNone(self.stop(**stop))


class HoldTest(CheckCase):
    def test_new_error_holds_and_its_fix_releases(self):
        self.write("main.tcl", GOOD)
        self.edit("main.tcl", BAD)
        reason = self.assert_held("main.tcl:3")
        self.assertIn(': command-args: wrong # args: should be "add a b"', reason)
        self.edit("main.tcl", GOOD)
        self.assert_free(again=True)

    def test_error_in_a_new_file(self):
        self.edit("main.tcl", BAD, tool="Write")
        self.assert_held("main.tcl:3")

    def test_warning(self):
        self.edit("main.tcl", WARNING)
        self.assert_free()

    def test_old_error(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", BAD + "puts done\n")
        self.assert_free()

    def test_old_error_that_moved(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", "puts start\n\n" + BAD)
        self.assert_free()

    def test_old_error_that_was_formatted(self):
        self.write("main.tcl", GOOD + "if {1} {\nputs   [add 1 2 3]\n}\n")
        self.edit("main.tcl", GOOD + "if {1} {\n    puts [add 1 2 3]\n}\n")
        self.assert_free()

    def test_old_error_with_another_message(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", BAD + "puts done\n")
        self.edit("lib.tcl", LIB.replace("a b", "a {b 0}"))
        self.assert_free()

    def test_old_error_on_a_changed_line(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", GOOD + "puts stderr [add 1 2 3]\n")
        self.assert_free()

    def test_copy_of_an_old_error(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", BAD + "puts done\n" + WRONG)
        self.assert_held("main.tcl:5")

    def test_second_error_on_an_old_errors_line(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", BAD.replace("[add 1 2 3]", "[add 1 2 3][string length a b]"))
        self.assertIn("string length", self.assert_held("main.tcl:3"))

    def test_second_error_before_an_old_one_on_its_line(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", BAD.replace("[add 1 2 3]", "[string length a b][add 1 2 3]"))
        self.assertIn("string length", self.assert_held("main.tcl:3"))

    def test_old_error_whose_proc_is_renamed(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", BAD.replace("add", "sum"))
        self.edit("lib.tcl", LIB.replace("add", "sum"))
        self.assert_free()

    def test_new_error_in_place_of_an_unlike_old_one(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", GOOD + "set total_length [string length first second]\n")
        self.assert_held("main.tcl:3")

    def test_edited_caller_broken_from_another_file(self):
        self.write("main.tcl", GOOD)
        self.edit("main.tcl", GOOD + "puts done\n")
        self.edit("lib.tcl", LIB.replace("a b", "a b c"))
        self.assert_held("main.tcl:2")

    def test_old_syntax_error_that_is_closed(self):
        broken = "source lib.tcl\nproc p {} {\n" + WRONG + "set\n"
        self.write("main.tcl", broken)
        self.edit("main.tcl", broken + "}\n")
        self.assert_free()

    def test_new_syntax_error(self):
        self.write("main.tcl", GOOD)
        self.edit("main.tcl", GOOD + "puts {\n")
        self.assertIn("syntax-error", self.assert_held("main.tcl:3"))

    def test_lines_are_counted_as_plume_does(self):
        self.write("main.tcl", "# a\fb\n" + BAD)
        self.edit("main.tcl", "# a\fb\n" + BAD.replace("3]", "4]") + WRONG)
        self.assert_held("main.tcl:4")

    def test_refused_edit_then_the_users_own_error(self):
        path = self.write("main.tcl", GOOD)
        self.before(path)  # no PostToolUse: the edit was refused
        self.write("main.tcl", BAD)
        self.assert_free()
        self.edit("main.tcl", BAD + "puts done\n")
        self.assert_free()

    def test_not_utf8(self):
        # plume reads it all the same.
        text = b'# caf\xe9\nputs "\xe9" extra more [string length a b]\n'
        path = self.write("main.tcl", "")
        path.write_bytes(text)
        self.before(path)
        path.write_bytes(text + b"puts [string length a b c]\n")
        self.after(path)
        self.assert_held("main.tcl:3")

    def test_one_file_under_two_names(self):
        self.write("main.tcl", GOOD)
        (self.project / "alias.tcl").symlink_to("main.tcl")
        self.edit("main.tcl", BAD)
        self.edit("alias.tcl", BAD + "puts done\n")
        self.assert_held("main.tcl:3")

    def test_many_errors(self):
        self.edit("main.tcl", GOOD + WRONG * 23)
        self.assertIn("\nand 3 more\n", self.assert_held(*("main.tcl:{}".format(n) for n in range(3, 23))))

    def test_several_projects(self):
        for name in ("one", "two"):
            self.write(name + "/plume.toml", "")
        self.write("one/lib.tcl", LIB)
        self.write("two/lib.tcl", LIB.replace("a b", "a b c"))
        self.edit("one/main.tcl", BAD)
        self.edit("two/main.tcl", BAD)
        self.assert_held("one/main.tcl:3", "two/main.tcl:2")

    def test_sessions_are_separate(self):
        self.edit("main.tcl", BAD)
        self.session = "session-2"
        self.assert_free()


class ReleaseTest(CheckCase):
    def assert_released(self, *places, **stop):
        """The finish isn't held, and the user is told of errors at exactly these places."""
        output = self.stop(**stop)
        self.assertIsNotNone(output, "the user was told nothing")
        self.assertEqual(list(output), ["systemMessage"])
        self.assertEqual(self.listed(output["systemMessage"]), sorted(places))

    def hold_three_times(self):
        for count in range(3):
            self.edit("main.tcl", GOOD + "puts {}\n".format(count) + WRONG)
            self.assert_held("main.tcl:4", again=count > 0)

    def test_after_three_tries(self):
        self.hold_three_times()
        self.edit("main.tcl", BAD)
        self.assert_released("main.tcl:3", again=True)

    def test_unchanged_files(self):
        self.edit("main.tcl", BAD)
        self.assert_held("main.tcl:3")
        self.assert_released("main.tcl:3", again=True)

    def test_an_edit_of_another_file_is_a_try(self):
        self.edit("main.tcl", BAD)
        self.assert_held("main.tcl:3")
        self.edit("lib.tcl", LIB + "\n")
        self.assert_held("main.tcl:3", again=True)

    def test_released_errors_stay_released(self):
        self.edit("main.tcl", BAD)
        self.assert_held("main.tcl:3")
        self.assert_released("main.tcl:3", again=True)
        self.edit("main.tcl", BAD + "puts done\n")
        self.assert_free()
        self.edit("main.tcl", BAD + "puts done\n" + WRONG)
        self.assert_held("main.tcl:5")

    def test_old_errors_stay_old_after_a_release(self):
        self.write("main.tcl", BAD)
        self.edit("main.tcl", BAD + "string length a b\n")
        self.assert_held("main.tcl:4")
        self.assert_released("main.tcl:4", again=True)
        self.assert_free()

    def test_a_new_turn_starts_again(self):
        self.hold_three_times()
        self.hold_three_times()

    def test_unchanged_files_in_a_new_turn(self):
        self.edit("main.tcl", BAD)
        self.assert_held("main.tcl:3")
        self.assert_held("main.tcl:3")  # the user interrupted, then said something else

    def test_a_fix_starts_again(self):
        self.hold_three_times()
        self.edit("main.tcl", GOOD)
        self.assert_free(again=True)  # but another plugin's hook holds
        self.edit("main.tcl", BAD)
        self.assert_held("main.tcl:3", again=True)

    def test_tries_of_an_earlier_turn_are_forgotten(self):
        self.hold_three_times()
        self.edit("main.tcl", GOOD)
        self.assert_free()  # a new turn, but another plugin's hook holds it
        self.edit("main.tcl", BAD)
        self.assert_held("main.tcl:3", again=True)

    def test_background_agents(self):
        self.edit("main.tcl", BAD)
        for kind in ("subagent", "workflow"):
            self.assert_free(background_tasks=[{"type": "shell"}, {"type": kind}])
        self.assert_held("main.tcl:3", background_tasks=[{"type": "shell"}])


class TimeoutTest(CheckCase):
    def setUp(self):
        super().setUp()
        plugin = self.scratch / "plugin"
        shutil.copytree(str(PLUGIN), str(plugin), ignore=shutil.ignore_patterns("__pycache__"))
        common = plugin / "hooks" / "common.py"
        text = common.read_text()
        self.assertIn("TIMEOUT = 20 ", text)
        common.write_text(text.replace("TIMEOUT = 20 ", "TIMEOUT = 1 "))
        self.env["CLAUDE_PLUGIN_ROOT"] = str(plugin)

    def slow_plume(self, seconds, version="echo plume 0.2.0; exit"):
        directory = self.scratch / "slow"
        directory.mkdir()
        plume = directory / "plume"
        script = '#!/bin/sh\n[ "$1" = --version ] && {{ {}; }}\nsleep {}\necho "[]"\n'
        plume.write_text(script.format(version, seconds))
        plume.chmod(0o755)
        self.env["PATH"] = str(directory) + os.pathsep + self.env["PATH"]
        return directory

    def assert_off(self, output, directory):
        self.assertEqual(list(output or {}), ["systemMessage"])
        self.assertIn("over 1 s", output["systemMessage"])
        shutil.rmtree(str(directory))  # the real plume again: the check must stay off
        self.edit("other.tcl", BAD)
        self.assert_free()

    def test_before_an_edit(self):
        path = self.write("main.tcl", GOOD)
        directory = self.slow_plume(3)
        self.assert_off(self.before(path), directory)

    def test_asking_for_the_version(self):
        path = self.write("main.tcl", GOOD)
        directory = self.slow_plume(3, version=":")
        self.assert_off(self.before(path), directory)

    def test_at_the_finish(self):
        self.edit("main.tcl", BAD)
        directory = self.slow_plume(3)
        self.assert_off(self.stop(), directory)

    def test_runs_share_the_time(self):
        for name in ("one", "two", "three"):
            (self.scratch / name).mkdir()
            self.edit(str(self.scratch / name / "main.tcl"), GOOD)
        directory = self.slow_plume(0.6)  # one run for each directory without a plume.toml
        self.assert_off(self.stop(), directory)


class OldSessionsTest(CheckCase):
    def test_only_old_ones_go(self):
        now = time.time()
        for name, days in (("old", 31), ("recent", 29)):
            directory = self.data / "sessions" / name
            directory.mkdir(parents=True)
            (directory / "off").write_text("")
            os.utime(str(directory), (now - days * 86400,) * 2)
        self.edit("main.tcl", GOOD)
        self.assertEqual({path.name for path in (self.data / "sessions").iterdir()}, {"recent", self.session})


class NoPlumeTomlTest(CheckCase):
    def setUp(self):
        super().setUp()
        (self.project / "plume.toml").unlink()

    def test_in_claudes_project(self):
        # plume finds lib.tcl from the project's root, not from flow/.
        self.edit("flow/main.tcl", BAD)
        self.assert_held("flow/main.tcl:3")

    def test_outside_claudes_project(self):
        self.env["CLAUDE_PROJECT_DIR"] = str(self.scratch / "config")
        self.write("main.tcl", GOOD)
        self.edit("main.tcl", BAD)
        self.assert_held("main.tcl:3")


class AdviceTest(CheckCase):
    def setUp(self):
        super().setUp()
        self.home = self.scratch / "home"
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)
        self.env["HOME"] = str(self.home)
        self.path = self.only_on_path("python3")

    def old_plume(self, directory, script="echo plume 0.1.0"):
        directory.mkdir(exist_ok=True)
        plume = directory / "plume"
        plume.write_text("#!/bin/sh\n" + script + "\n")
        plume.chmod(0o755)
        return plume

    def put_on_path(self, *directories):
        self.env["PATH"] = os.pathsep.join(map(str, directories))

    def assert_advised(self, directory="~/.local/bin"):
        """The first edit brings advice to install into the directory, and nothing speaks after it."""
        path = self.write("main.tcl", GOOD)
        output = self.before(path)
        self.assertEqual(list(output or {}), ["systemMessage"])
        message = output["systemMessage"]
        self.assertIn("\n" + install.command(directory, platform.machine()) + "\n", message)
        self.assertNotIn("gh ", message)
        self.assertIn("new Claude Code session", message)
        self.write("main.tcl", BAD)
        self.assertIsNone(self.after(path))
        self.edit("main.tcl", BAD + "puts done\n")
        self.edit("new.tcl", BAD)
        self.assert_free()
        return message

    def test_missing(self):
        message = self.assert_advised()
        self.assertIn("no `plume` on your PATH", message)
        self.assertIn("~/.local/bin is not on your PATH: add it.", message)

    def test_missing_with_local_bin_on_path(self):
        self.put_on_path(self.path, self.bin)
        self.assertNotIn("add it", self.assert_advised())

    def test_a_new_session_is_told_again(self):
        self.assert_advised()
        self.session = "session-2"
        self.assert_advised()

    def test_too_old(self):
        plume = self.old_plume(self.path)
        message = self.assert_advised(str(self.path))
        self.assertIn("`{} --version` answered: plume 0.1.0.".format(plume), message)
        self.assertIn("It replaces {}.".format(plume), message)
        self.assertNotIn("~/.local/bin", message)

    def test_just_too_old(self):
        self.old_plume(self.path, "echo plume 0.1.99")
        self.assert_advised(str(self.path))

    def test_too_old_in_local_bin(self):
        plume = self.old_plume(self.bin)
        self.put_on_path(self.path, self.bin)
        message = self.assert_advised()
        self.assertNotIn("must come before", message)
        self.assertIn("It replaces {}.".format(plume), message)

    def test_another_program_of_that_name(self):
        # Its directory is writable, but it isn't the plugin's to replace.
        self.old_plume(self.path, "echo Plume theme builder 3.1")
        message = self.assert_advised()
        self.assertIn("answered: Plume theme builder 3.1.", message)
        self.assertIn("add it, before {}.".format(self.path), message)
        self.assertNotIn("It replaces", message)

    def test_too_old_in_a_directory_to_quote(self):
        directory = self.scratch / "my tools"
        self.old_plume(directory)
        self.put_on_path(self.path, directory)
        self.assertIn("-C '{}' ".format(directory), self.assert_advised(str(directory)))

    @unittest.skipIf(os.geteuid() == 0, "root can write everywhere")
    def test_too_old_in_a_read_only_directory(self):
        directory = self.scratch / "system"
        self.old_plume(directory)
        directory.chmod(0o555)
        self.addCleanup(directory.chmod, 0o755)
        self.put_on_path(self.path, directory)
        self.assertIn("not on your PATH: add it, before {}.".format(directory), self.assert_advised())
        self.session = "session-2"
        self.put_on_path(self.path, directory, self.bin)
        self.assertIn("~/.local/bin must come before {} on".format(directory), self.assert_advised())

    def test_fails_to_run(self):
        for script, answer in (("exit 3", "nothing, with exit code 3"), ("echo no >&2; exit 1", "no")):
            with self.subTest(script):
                self.session = answer.replace(" ", "-")
                self.old_plume(self.path, script)
                self.assertIn("answered: {}. So Claude isn't shown".format(answer), self.assert_advised())

    def test_not_a_program(self):
        self.old_plume(self.path).write_bytes(b"\x7fELF")
        self.assertIn("answered: Exec format error", self.assert_advised())

    def test_other_extension(self):
        self.edit("main.txt", BAD)

    def test_new_enough(self):
        for version in ("0.2.0", "0.10.0", "1.0.0"):
            with self.subTest(version):
                self.session = version
                self.old_plume(self.path, "echo plume " + version)
                self.assertIsNone(self.before(self.write("main.tcl", GOOD)))

    def test_no_binary_for_the_machine(self):
        for system, machine in (("Linux", "riscv64"), ("Darwin", "x86_64")):
            with mock.patch("platform.system", return_value=system), mock.patch(
                "platform.machine", return_value=machine
            ), mock.patch.dict(os.environ, self.env):
                message = install.advice(time.monotonic() + 10)
            self.assertIn("https://github.com/jarmatage/plume#install", message)
            self.assertNotIn("curl", message)


class SilentTest(CheckCase):
    def test_excluded(self):
        self.write("plume.toml", 'exclude = ["vendor"]\n')
        self.edit("vendor/main.tcl", "puts [string length a b]\n")
        self.assert_free()

    def test_deleted(self):
        self.edit("main.tcl", BAD).unlink()
        self.assert_free()

    def test_other_extension(self):
        self.edit("main.txt", BAD)
        self.assert_free()

    def test_excluded_by_an_outer_project(self):
        self.write("plume.toml", 'exclude = ["vendor"]\n')
        inner = self.write("vendor/lib/plume.toml", "").parent
        self.env["CLAUDE_PROJECT_DIR"] = str(inner)
        self.edit("vendor/lib/main.tcl", "puts [string length a b]\n")
        self.assert_free(cwd=inner)

    def test_config_repaired_after_the_edit(self):
        self.write("main.tcl", BAD)
        self.write("plume.toml", "colour = 1\n")
        self.edit("main.tcl", BAD + "puts done\n")
        self.write("plume.toml", "")
        self.assert_free()  # its old errors are unknown

    def test_broken_config(self):
        self.write("main.tcl", GOOD)
        self.write("plume.toml", "colour = 1\n")
        self.edit("main.tcl", BAD)
        self.edit("new.tcl", BAD)
        self.assert_free()

    def test_config_broken_after_the_edit(self):
        self.write("other/plume.toml", "")
        self.edit("other/main.tcl", BAD)
        self.edit("main.tcl", BAD)
        self.write("other/plume.toml", "colour = 1\n")
        self.assert_held("main.tcl:3")

    def test_no_python(self):
        self.only_on_path("plume")
        self.edit("main.tcl", BAD)
        self.assert_free()

    def test_unexpected_input(self):
        for event in ("PreToolUse", "PostToolUse", "Stop"):
            for stdin in (b"", b"{", b"[]", b"{}", b"\xff", b'{"session_id": "../x", "hook_event_name": "Stop"}'):
                with self.subTest(event=event, stdin=stdin):
                    self.assertEqual(self.run_hook(event, "check.py", stdin), "")


if __name__ == "__main__":
    unittest.main()
