# plume-agent-plugins

A marketplace of plugins that give coding agents plume, the Tcl linter, formatter
and language server in `../plume`. The one plugin so far is for Claude Code.

## Layout

- `.claude-plugin/marketplace.json` - the marketplace; one entry per plugin
- `plugins/plume/.claude-plugin/plugin.json` - the plugin, with its language server in `lspServers`
- `plugins/plume/hooks/` - `hooks.json`; `format.py`, which formats the Tcl that Claude edits; `check.py`, which holds a finish on errors Claude introduced; `install.py`, what the user is told when plume is missing or too old; `common.py`, what they share
- `scripts/check_layout.py` - the layout mistakes that `claude plugin validate` lets through
- `tests/test_gate.py` - runs `just validate` on broken copies of this repository
- `tests/test_format.py`, `tests/test_check.py` - run each hook's command on throwaway projects, with the real `plume`; `tests/hook_case.py` is what they share
- `tests/test_readme.py` - keeps the README's commands equal to the plugin's own
- `tests/session.py` - proves the plugin in three real Claude Code sessions, one of them without plume
- `tests/install.py` - runs the README's install commands in a clean AlmaLinux 8 container, then a session there

## Verification

A change is done when `just check` passes (`just test` and `just validate`). It is
offline and free, and needs plume 0.2.0 or later on `PATH`. A change to what the
plugin does in a session (its manifest, a hook) also needs `just session`, which
costs usage and needs a login, the network and the same `plume`. A change to how
the plugin is installed needs `just install --local`, which installs the current
commit in a container. It costs usage too, and needs Docker and
`CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`. Without `--local` it installs
what is on GitHub.

## Gotchas

- Declare language servers in `plugin.json`, never in `.lsp.json`: `claude plugin
  validate` passes a broken `.lsp.json`.
- Claude Code shows diagnostics only when the session has the Bash tool. Don't
  disallow Bash in a session test; check that it wasn't used instead.
- Diagnostics arrive with a later step, never in the edit's own result, so a
  session test must give Claude something to do after the edit.
- A throwaway project for a real session can't live in a session's scratchpad: the
  LSP tool refuses Claude's own folders. Use `~/.cache/plume-agent-plugins/`.
- Test real sessions with `claude -p`. An interactive one stops at the trust dialog
  in a new folder.
- `test_gate.py` must run `just validate`, never `just check`, which would recurse.
- Bump `version` in `plugin.json` with every change to the plugin: installed copies
  stay on the old one until it changes.
- `just install --local` installs the current commit, so commit first.
- `tests/install.py` must redirect both forms of the GitHub URL, with and without
  `.git`: Claude Code clones the one with `.git`.
