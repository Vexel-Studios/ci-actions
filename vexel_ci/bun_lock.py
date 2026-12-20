"""What a text bun.lock leaves out for other machines: platform binaries it did not lock.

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
# specs instead); a range is checked for presence only.
EXACT = re.compile(r"^=?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$")
# A JSON string (kept as it is) or a comma that only a closing bracket follows (dropped).
STRING_OR_TRAILING_COMMA = re.compile(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])')
# A platform binary the lock does not hold has no entry to read its `os` and `cpu` from, so its name decides: an OS
# part and an architecture part, as in `@tsrs/darwin-arm64`, `vite-plus-win32-x64-msvc` or `@turbo/windows-64`. Both
# sets hold Node's names (`process.platform`, `process.arch`, which npm's `os` and `cpu` use) and the names packages give
# them (`macos`, `windows`, `aarch64`).
PLATFORM_OS = frozenset({
    "darwin", "macos", "linux", "linuxmusl", "win32", "windows", "freebsd", "openbsd", "netbsd", "sunos", "android", "aix",
    "openharmony",
})
PLATFORM_CPU = frozenset({
    "x64", "x86_64", "ia32", "i686", "x86", "arm", "arm64", "aarch64", "armv6", "armv7", "riscv64", "ppc", "ppc64",
    "ppc64le", "powerpc64le", "s390", "s390x", "loong64", "loongarch64", "mips", "mipsel", "mips64el", "wasm32", "universal",
    "32", "64",
})


def parse(text: str) -> dict[str, Any]:
    """bun.lock as a dictionary; ValueError, naming the package, when it or an entry is not shaped as Bun writes it."""
    value = json.loads(STRING_OR_TRAILING_COMMA.sub(lambda match: "" if match.group(0) == "," else match.group(0), text))
    if not isinstance(value, dict) or not isinstance(value.get("packages"), dict):
        raise ValueError("not a bun.lock: no `packages` object")
    for key, entry in value["packages"].items():
        _check_entry(key, entry)
    return value


def _is_names(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _check_entry(key: str, entry: Any) -> None:
    """The fields read here, as Bun writes them; ValueError otherwise."""
    if not isinstance(entry, list) or not entry or not isinstance(entry[0], str):
        raise ValueError(f"package `{key}` is not a list that starts with its name@version")
    meta = _meta(entry) or {}
    optional = meta.get("optionalDependencies", {})
    if not isinstance(optional, dict) or not all(isinstance(spec, str) for spec in optional.values()):
        raise ValueError(f"package `{key}`: `optionalDependencies` is not an object of versions")
    if not _is_names(meta.get("unresolved", [])):
        raise ValueError(f"package `{key}`: `unresolved` is not a list of names")
    for field in ("os", "cpu"):
        if field in meta and not (isinstance(meta[field], str) or _is_names(meta[field])):
            raise ValueError(f"package `{key}`: `{field}` is not a name or a list of names")


def _meta(entry: list[Any]) -> dict[str, Any] | None:
    """A registry entry keeps its metadata third, a git or tarball entry second; a workspace entry has none."""
    return next((part for part in entry[1:] if isinstance(part, dict)), None)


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


def _resolve(packages: dict[str, Any], parent: str, name: str) -> list[Any] | None:
    """The entry Bun links for `name` under the package at `parent`: the nearest nesting first, then the root."""
    path = _names(parent)
    while path:
        entry = packages.get("/".join(path + [name]))
        if entry is not None:
            return entry
        path.pop()
    return packages.get(name)


def _version(entry: list[Any]) -> str:
    """`["tsrs@7.1.0", "", {...}, "sha512-..."]` gives 7.1.0."""
    return entry[0].rsplit("@", 1)[1] if "@" in entry[0][1:] else ""


def _names_a_platform(name: str) -> bool:
    """For a binary the lock leaves out: an OS part and an architecture part in its name."""
    parts = set(name.rsplit("/", 1)[-1].split("-"))
    return bool(parts & PLATFORM_OS) and bool(parts & PLATFORM_CPU)


def _is_platform_binary(name: str, entry: list[Any] | None) -> bool:
    """A locked entry says so with `os` or `cpu`; one the lock leaves out, by its name."""
    if entry is None:
        return _names_a_platform(name)
    meta = _meta(entry) or {}
    return "os" in meta or "cpu" in meta


def unlocked_platform_packages(lock: dict[str, Any]) -> list[str]:
    """One line per locked package whose platform binaries the lock leaves out, or holds at another version than an
    exact pin names. Ordinary optional dependencies (an optional feature, not a binary) are not read."""
    packages = lock["packages"]
    problems = []
    for key, entry in sorted(packages.items()):
        meta = _meta(entry)
        if meta is None:
            continue
        unresolved = meta.get("unresolved", [])
        missing = [name for name in unresolved if _is_platform_binary(name, _resolve(packages, key, name))]
        for dependency, spec in sorted(meta.get("optionalDependencies", {}).items()):
            if dependency in unresolved:
                continue
            locked = _resolve(packages, key, dependency)
            if not _is_platform_binary(dependency, locked):
                continue
            if locked is None:
                missing.append(dependency)
            elif (exact := EXACT.match(spec)) and _version(locked) != exact.group(1):
                missing.append(f"{dependency} (locked {_version(locked) or '?'}, needs {spec})")
        if missing:
            # The entry's own name@version: a key such as `vite` may alias another package.
            problems.append(f"{entry[0]}: {', '.join(missing)}")
    return problems
