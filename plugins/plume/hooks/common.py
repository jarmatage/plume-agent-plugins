"""What the plugin's hooks share. Standard library only, for Python 3.6."""

import os

EXTENSIONS = (".tcl", ".tm", ".sdc", ".upf")  # the ones in lspServers in plugin.json
TIMEOUT = 20  # seconds; below the hooks' own in hooks.json


def uses_plume(path):
    """Whether a plume.toml is in the file's directory or above it."""
    directory = os.path.dirname(path)
    while not os.path.isfile(os.path.join(directory, "plume.toml")):
        parent = os.path.dirname(directory)
        if parent == directory:
            return False
        directory = parent
    return True
