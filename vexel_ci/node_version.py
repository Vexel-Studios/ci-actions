"""The Node major version of the standard that the checked-out repository declares, for the setup action.

  python3 -m vexel_ci.node_version [--root DIR]
      prints `version=<major>` and writes it to $GITHUB_OUTPUT

The action reads it from `.github/vexel-ci.json`, so a release of these actions that adds a standard version
never changes the Node of a repository that still declares an earlier one. A manifest that names no known
standard fails the step, since any Node it picked could be the wrong one.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .standard import MANIFEST_PATH, STANDARDS

# A checkout without a manifest declares nothing. It keeps the first standard's Node for as long as `@v1` lives, so a new
# standard never moves it.
WITHOUT_MANIFEST = "1"


def declared_node_major(root: Path) -> str:
    """Node's major version for the standard in the manifest; standard 1's without a manifest."""
    try:
        raw = (root / MANIFEST_PATH).read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"::warning title=Vexel CI setup::No {MANIFEST_PATH} in the checkout: installing the Node of standard {WITHOUT_MANIFEST}")
        return STANDARDS[WITHOUT_MANIFEST].node_major
    manifest = json.loads(raw)
    version = str(manifest.get("standard", "")) if isinstance(manifest, dict) else ""
    if version not in STANDARDS:
        raise ValueError(f"standard `{version}` is not one of {', '.join(STANDARDS)}")
    return STANDARDS[version].node_major


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m vexel_ci.node_version")
    parser.add_argument("--root", default=".", help="the checkout to read (default: the current directory)")
    args = parser.parse_args(argv)
    try:
        line = f"version={declared_node_major(Path(args.root))}"
    except ValueError as error:  # json.JSONDecodeError is one
        print(f"::error title=Vexel CI setup::{MANIFEST_PATH}: {error}")
        return 1
    print(line)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
