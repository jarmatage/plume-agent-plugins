# plume-agent-plugins

Plugins that give coding agents [plume](https://github.com/jarmatage/plume), the
Tcl linter, formatter and language server. So far there is one, for Claude Code.

## The plume plugin for Claude Code

It runs `plume server` as Claude's language server for Tcl. While Claude edits
your scripts it is shown plume's findings, such as a call with the wrong number of
arguments, and it can go to definitions and find references across files. In
projects that use plume, it also formats the Tcl that Claude edits. And when
Claude is about to finish with an error it introduced, it is sent back to fix it.

It covers `.tcl`, `.tm`, `.sdc` and `.upf` files. Other extensions set in a
`plume.toml` are not picked up.

### Install

You need Linux on `x86_64` or `aarch64`, [Claude Code](https://code.claude.com/docs/en/setup),
`git`, `curl` and `python3` (`python3 --version` must answer).

Install plume 0.2.0 or later. This puts it in `~/.local/bin`; on `aarch64`, write
`aarch64` for `x86_64` both times:

```sh
mkdir -p ~/.local/bin && curl -fsSL https://github.com/jarmatage/plume/releases/latest/download/plume-x86_64-unknown-linux-musl.tar.gz | tar -xz -C ~/.local/bin --strip-components 1 plume-x86_64-unknown-linux-musl/plume
```

Check that your shell finds it. If it doesn't, or answers with an older version, put
`~/.local/bin` first on your `PATH`:

```sh
plume --version
```

Install the plugin, for all your projects:

```sh
claude plugin marketplace add jarmatage/plume-agent-plugins
claude plugin install plume@plume-agent-plugins
```

Then start a new Claude Code session.

### Try it

In an empty folder, make a file `try.tcl` with a call that has one argument too many:

```tcl
proc add {a b} { return [expr {$a + $b}] }
puts [add 1 2 3]
```

Start `claude` there and ask:

> Add the line `puts done` to the end of try.tcl with the Edit tool and change nothing
> else. Then read the file again, and tell me every diagnostic you were shown.

Claude should report `wrong # args: should be "add a b"`, from plume's rule
`command-args`.

### Update

```sh
claude plugin marketplace update plume-agent-plugins
claude plugin update plume@plume-agent-plugins
```

Then start a new session. Claude Code doesn't update this plugin by itself, unless you
turn on auto-update for the marketplace in `/plugin`. To update plume, run its install
line again.

### If something is missing

- Without `plume`, or with one older than 0.2.0, you are told so just before Claude's first edit of a Tcl file, with the command that fixes it. That comes once per session, and never in a session that only reads Tcl. With an older plume, findings and navigation still work, but not formatting or the check before finishing.
- Without `python3` you are told nothing. Files are left as Claude wrote them and nothing holds a finish, but findings and navigation still work.
- If the plugin seems to do nothing, look in the Errors tab of `/plugin`.

### Formatting

After each of Claude's edits, the plugin runs `plume format` on the file if there
is a `plume.toml` in its directory or above it. An empty one is enough.

- plume formats the whole file, so Claude's first edit of a file that was never formatted rewrites all of it. Format the project first if you want that in a commit of its own.
- Files covered by `exclude` in `plume.toml`, or by a `.gitignore`, are left alone.
- A file with a syntax error is left alone until the error is fixed.
- Only Claude's edit tools count, not changes it makes through shell commands.

### Checking before Claude finishes

When Claude is about to finish, the plugin runs `plume check` on the files it edited.
If one has an error that wasn't there before Claude's first edit of it in the
session, Claude is shown the error and sent back. This needs no `plume.toml`.

- Warnings, and errors that were there before, never hold a finish.
- A hold ends when the errors are gone, when Claude comes back without having changed the files, for instance because it believes plume is wrong or the error is yours, or after three tries. You are then told what is left, and those errors don't hold a finish again in that session.
- Only files that Claude changed with its edit tools are checked. If it changes a proc's parameters, a call that this breaks in a file it hasn't edited is not caught, nor is one in a file it edits only after changing the proc: by then the error is already there. Errors made through shell commands are not caught either, unless Claude also edited the file with its tools before.
- An error that you add yourself to a file Claude has already edited looks like Claude's, and can hold it once. So can an old wrong call, if Claude renames the proc before it edits the call's file.
- Files covered by `exclude` in `plume.toml`, or by a `.gitignore`, are not checked.
- plume runs once before Claude's first edit of each file and once at each finish. That takes well under a second in most projects, and a few seconds in very large ones. Without a `plume.toml`, plume reads all the Tcl under the folder you started Claude in. If a check takes over 20 seconds, checking stops for the rest of the session and you are told; a `plume.toml` beside your scripts, with `exclude` for large folders, makes it faster.

### What to expect

- Claude is shown a finding with a later step, not in the edit's own result. Findings on the last edit before it answers come too late; the check before finishing catches the new errors among them, not the warnings.
- After the plugin formats a file, findings can have the line numbers from before it, and go to definition can miss, until Claude's next edit of that file.
- Claude is shown findings only on files it has edited or navigated.
- Warnings, and errors that were already in the file, are shown too, but only new errors hold a finish.
- A mistake in `plume.toml`, or in a signature file it names, stops findings, navigation across files, formatting and the check before finishing. Claude is told plume's error after its next Tcl edit, if it has plume 0.2.0 and `python3`. To see the error yourself, run `plume check`.
- If Claude's Bash tool is disabled, Claude Code shows it no findings while it works. Navigation and the check before finishing still work.

## Working on this repository

`just check` is the gate. See [CLAUDE.md](CLAUDE.md). To try a clone without installing
it, start Claude Code in a Tcl project with:

```sh
claude --plugin-dir /path/to/plume-agent-plugins/plugins/plume
```
