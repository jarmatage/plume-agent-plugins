# Commands for working on the plugins. `just check` is the gate.

default:
    @just --list

# Test the hooks with the real `plume`, and the gate on broken copies of this repository
test:
    python3 -m unittest discover -s tests -p 'test_*.py'

# Check the marketplace and plugin manifests, then the layout
validate:
    claude plugin validate --strict .
    for plugin in plugins/*/; do claude plugin validate --strict "$plugin" || exit 1; done
    python3 scripts/check_layout.py

# Prove the plugin in three real Claude Code sessions: costs usage, needs a login and `plume`
session:
    python3 tests/session.py

# Prove the README's install commands in a clean AlmaLinux 8 container; `--local` installs this commit, not GitHub's
install *args:
    python3 tests/install.py {{args}}

# The gate: everything that must pass before work is done
check: test validate
