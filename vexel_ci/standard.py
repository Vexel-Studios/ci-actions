"""The facts of the Vexel CI standard that code checks: tool versions and shared names.

Each standard version keeps its own toolchain, so a consumer that declares version "1" in its
`.github/vexel-ci.json` is checked against version 1's pins even after a later version raises
them; the conformance report shows who is behind the latest.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Toolchain:
    """Exact versions every TypeScript consumer pins (root package.json or its catalog)."""

    bun: str
    node_major: str
    vite_plus: str
    code_style: str
    turbo: str
    # The vite-plus version before `vite_plus`, still accepted with a `toolchain.upgrade` warning while
    # consumers move; empty once every consumer has.
    vite_plus_previous: str = ""
    # Standalone tsrs, checked where the root package.json's dependencies or catalogs pin it (a repository may
    # type-check only through vite-plus's own copy); empty: not checked.
    tsrs: str = ""
    # Vitest and the `vite` alias (npm:@voidzero-dev/vite-plus-core@...) that this vite-plus depends on: Vitest where the
    # root package.json pins it (dependencies, catalogs, overrides, resolutions), the alias where overrides or resolutions
    # pin `vite`. Another version installs a second Vitest or Vite core.
    vitest: str = ""
    vite_core: str = ""
    # The text bun.lock must lock every platform binary of each locked package (bun_lock.py).
    portable_lock: bool = False
    # A literal `bun-version:` in any workflow must be `bun`: a deploy workflow that runs setup-bun itself, outside the
    # setup action, otherwise keeps the old Bun after a repository moves.
    workflow_bun: bool = False


STANDARDS = {
    # 23 November 2026; vite-plus 1.8.0 (tsrs 7.1.0-beta.tsrs4) since 26 November 2026 (Levi's approval, relayed by the lead),
    # with 1.7.0 a warning until every consumer had moved (2 December 2026).
    "1": Toolchain(bun="1.4.5", node_major="24", vite_plus="1.8.0", code_style="1.0.4", turbo="2.11.10"),
    # 13 December 2026 (Levi): Node 26, LTS since 28 October 2026. Node 24 parses a package's whole package.json again for
    # each file imported from it; on 26.15.0 pulse-onboard's test suites took 21% less CPU than on 24.22.2.
    "2": Toolchain(bun="1.4.5", node_major="26", vite_plus="1.8.0", code_style="1.0.4", turbo="2.11.10"),
    # 20 December 2026, a candidate: Bun 1.5.0 (18 December), vite-plus 1.12.0 (24 December, in this
    # candidate since 31 December: the first version without GHSA-wjh6-3hx9-jchm, which makes the install scanner
    # refuse 1.11.1; tsrs 7.1.0, Oxlint 1.99, Oxfmt 0.84, Vitest 5.1.2),
    # tsrs 7.1.0 (18 December) and Turbo 2.11.17 (17 December: `--affected` fixes for Bun workspaces). A lock
    # written while a release's platform binaries are inside a consumer's minimumReleaseAge leaves them out
    # without an error, so this standard also checks the lock (portable_lock).
    "3": Toolchain(
        bun="1.5.0", node_major="26", vite_plus="1.12.0", code_style="1.0.4", turbo="2.11.17", tsrs="7.1.0",
        vitest="5.1.2", vite_core="8.4.5000", portable_lock=True, workflow_bun=True,
    ),
}
LATEST = "2"
# Standards a repository may declare before they become LATEST: checked and installed as declared, never
# the default for a repository without a manifest. Promoting one is a separate change: it moves LATEST and the template
# once consumers have verified the candidate, and drops it from CANDIDATES.
CANDIDATES = frozenset({"3"})

# A full run that passed uploads an artifact with this prefix and its source tree's hash; a push to
# the integration branch with the same tree is then `verified` and runs nothing (scope.py, complete.py).
VERIFIED_ARTIFACT_PREFIX = "ci-full-passed-"

# The consumer's description of itself: standard version, kind and recorded deviations (conformance.py).
MANIFEST_PATH = ".github/vexel-ci.json"
