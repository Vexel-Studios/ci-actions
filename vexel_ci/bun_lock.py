"""What a text bun.lock leaves out for other machines: platform packages it did not lock.

A frozen install on a Mac or Windows machine installs only what the lock names. When Bun writes the
lock while a package's platform binaries are younger than `minimumReleaseAge`, it locks the binary of
the machine that wrote it and drops the rest without an error: vite-plus 1.11.1 was locked on Linux
on 19 December 2026 with no darwin or win32 binary, and tsrs 7.1.0 listed its other seven under
`unresolved` while the hoisted `@tsrs/darwin-arm64` was another tsrs's 7.1.0-rc.5. Such a lock passes
`bun install --frozen-lockfile` on the Linux runner and leaves `vp` and `tsrs` without a binary
elsewhere, so this reads the lock itself.

bun.lock is JSON with trailing commas; Bun writes no comments in it.
"""

from __future__ import annotations

import json
import re
from typing import Any

# An exact version as a lock records a parent's pin, `=1.2.3` included (conformance's EXACT_VERSION reads package.json
# specs instead); a range is not checked against the lock.
EXACT = re.compile(r"^=?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$")
# A JSON string (kept as it is) or a comma that only a closing bracket follows (dropped).
STRING_OR_TRAILING_COMMA = re.compile(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])')


def parse(text: str) -> dict[str, Any]:
    """bun.lock as a dictionary; ValueError when it is not one."""
    value = json.loads(STRING_OR_TRAILING_COMMA.sub(lambda match: "" if match.group(0) == "," else match.group(0), text))
    if not isinstance(value, dict) or not isinstance(value.get("packages"), dict):
        raise ValueError("not a bun.lock: no `packages` object")
    return value


def _names(key: str) -> list[str]:
    """`vite-plus/tsrs/@tsrs/linux-x64-gnu` gives the path of package names `vite-plus`, `tsrs`, `@tsrs/linux-x64-gnu`."""
    parts = key.split("/")
    names: list[str] = []
    index = 0
    while index < len(parts):
        if parts[index].startswith("@") and index + 1 < len(parts):
            names.append(f"{parts[index]}/{parts[index + 1]}")
            index += 2
        else:
            names.append(parts[index])
            index += 1
    return names


def _resolve(packages: dict[str, Any], parent: str, name: str) -> Any:
    """The entry Bun links for `name` under the package at `parent`: the nearest nesting first, then the root."""
    path = _names(parent)
    while path:
        entry = packages.get("/".join(path + [name]))
        if entry is not None:
            return entry
        path.pop()
    return packages.get(name)


def _version(entry: Any) -> str:
    """`["tsrs@7.1.0", "", {...}, "sha512-..."]` gives 7.1.0."""
    if isinstance(entry, list) and entry and isinstance(entry[0], str) and "@" in entry[0][1:]:
        return entry[0].rsplit("@", 1)[1]
    return ""


def unlocked_platform_packages(lock: dict[str, Any]) -> list[str]:
    """One line per locked package whose optional dependencies the lock does not hold at the pinned version."""
    packages = lock["packages"]
    problems = []
    for key, entry in sorted(packages.items()):
        # A registry entry keeps its metadata third, a git or tarball entry second; a workspace entry has none.
        meta = next((part for part in entry[1:] if isinstance(part, dict)), None) if isinstance(entry, list) else None
        if meta is None:
            continue
        unresolved = [str(item) for item in meta.get("unresolved") or []]
        missing = list(unresolved)
        for dependency, spec in sorted((meta.get("optionalDependencies") or {}).items()):
            if dependency in unresolved or not isinstance(spec, str):
                continue
            locked = _resolve(packages, key, dependency)
            if locked is None:
                missing.append(dependency)
            elif (exact := EXACT.match(spec)) and _version(locked) != exact.group(1):
                missing.append(f"{dependency} (locked {_version(locked) or '?'}, needs {spec})")
        if missing:
            # The entry's own name@version: a key such as `vite` may alias another package.
            problems.append(f"{entry[0]}: {', '.join(missing)}")
    return problems
