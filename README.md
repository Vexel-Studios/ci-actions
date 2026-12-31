# Vexel CI actions

Shared GitHub Actions of the Vexel CI standard: the composite actions that a consumer repository's `ci.yml`
calls for its run modes (light, full, verified), its `ci:merge` merge gate, its runner routing with Blacksmith
overflow, its Bun and Turbo setup and its conformance check. [`templates/ci.yml`](templates/ci.yml) is the
standard workflow that uses all of them, with [`templates/vexel-ci.json`](templates/vexel-ci.json) beside it.

The repository is public so that consumers in any organization can use the actions. It holds no configuration of
any pool: runner groups, labels and budgets reach the actions as inputs.

## Actions

| `uses:` | What it does |
| --- | --- |
| `Vexel-Studios/ci-actions/scope@v1` | Decides what the run covers without an install: full, light or verified, documentation only, the affected packages, the packages whose tests run in full, and configurable path flags |
| `Vexel-Studios/ci-actions/route@v1` | Picks the heavy and light `runs-on` values: the self-hosted pool given in `pool`, or Blacksmith's 2 vCPU runner as overflow for light jobs within a daily budget. Never fails the run |
| `Vexel-Studios/ci-actions/merge-request@v1` | The `ci:merge` flow: `merge` the tested head as the repository's App with the SHA pinned, `blocked`, `reset`, `abort`, and `check-base`, the stale merge-ref guard |
| `Vexel-Studios/ci-actions/complete@v1` | The closing job's verdict and summary, and the record that makes a later push of the same tree `verified` |
| `Vexel-Studios/ci-actions/setup@v1` | Bun from `packageManager`, the Node of the standard the repository declares, a frozen install with or without the advisory scan |
| `Vexel-Studios/ci-actions/turbo-cache@v1` | Connects turbo to a remote cache: read and write on pull requests and integration pushes, write only elsewhere |
| `Vexel-Studios/ci-actions/verify-cache-hit@v1` | Reruns one remote cache hit for real and fails when it does not reproduce |
| `Vexel-Studios/ci-actions/conformance@v1` | Reports where the repository differs from the standard version it declares in `.github/vexel-ci.json` |

Each `action.yml` documents its inputs and outputs. The Python they run is the `vexel_ci` package at the root of
this repository, with the standard library only (Python 3.9 or later). Every action runs it isolated, as
`python3 -I "$VEXEL_CI_ROOT/run.py" vexel_ci.<module>` with `VEXEL_CI_ROOT` set to `${{ github.action_path }}/..`, so
neither the job's working directory nor `PYTHONPATH` can put other code in its place.

### The route's pool

`route` reads the pool from its `pool` input, usually a repository variable:

```json
{
  "group_id": 123,
  "runner_labels": ["pool-host", "pool-x64", "pool-heavy"],
  "heavy": ["pool-heavy", "pool-x64"],
  "light": ["pool-light", "pool-x64"],
  "blacksmith_daily_minutes": 60
}
```

A runner of the group (in the consumer's own organization) that carries every one of `runner_labels` is part of
the pool. `heavy` and `light` are the `runs-on` values of the two kinds of job, each with its route label first.
`blacksmith_daily_minutes` is the daily overflow budget in 2 vCPU minutes; without it the repository never
overflows. The App behind `client-id` and `private-key` needs organization self-hosted runners read and Actions
read. Give the route its own read-only App (organization self-hosted runners read, Actions read; repository settings `VEXEL_CI_ROUTE_CLIENT_ID` and `VEXEL_CI_ROUTE_PRIVATE_KEY`), not the App that merges: the router job runs in every run, and a job's runner receives every secret the job names. Conformance fails a router job that names any other private key (`flow.route-key`; a warning until 2 December 2026, while consumers got their route Apps). An empty `pool`, a missing token or any error reading GitHub gives empty outputs, and the consumer's
`CI_RUNS_ON` and `CI_LIGHT_RUNS_ON` variables decide.

A pool may also reserve small runners for short jobs (a closing job, a quick check): `"small": ["pool-small",
"pool-x64"]` is their `runs-on`, route label first, and `"small_runner_labels"` the labels each of them carries,
which must include that route label. The `small-runs-on` output is then a reserved runner when one is free within
about five minutes, and otherwise exactly `light-runs-on` (the pool, or Blacksmith within the budget). The choice
is made when the run starts: a job routed to the reserved runners waits for them if they all go offline meanwhile,
so reserve more than one when that matters.

## Versions

Releases are tagged `v1.0.0`, `v1.0.1`, ... (never moved), and the major tag `v1` points at the latest `v1.x.y`.

- `@v1`: the default; a consumer gets fixes when `v1` moves, and never a breaking change.
- `@<full commit SHA>  # v1.0.0`: for a consumer that pins every action exactly; it moves by changing the SHA.
  Prefer it for `merge-request` and `route`, which receive the repository's App private key: a SHA cannot move.
- `@main`: unreleased; not for consumers.

Only the repository's administrators can create, move or delete `v*` tags (a tag ruleset). The actions these
actions use are pinned by commit SHA.

A new standard version (`STANDARDS` in `vexel_ci/standard.py`) is a minor release: conformance and the `setup` action
both follow the version a repository declares in `.github/vexel-ci.json`, so `v1` can move before any consumer does.
Standard 2 (Node 26) came with v1.12.0. A consumer that pins `setup` or `conformance` by SHA moves those pins to that
release or later when it declares standard 2: an older `setup` installs Node 24 whatever the manifest says.

A standard can ship first as a candidate (`CANDIDATES` in `vexel_ci/standard.py`): a repository that declares it is
checked and installed as declared, while `LATEST` and the template stay on the standard before it. A repository
without a manifest is checked as `LATEST` by `conformance`, while `setup` keeps installing standard 1's Node 24 for it
for as long as `@v1` lives, so that a new `v1` never changes its Node. Promoting a candidate is a separate change
after consumers have verified it: it moves `LATEST` and `templates/vexel-ci.json` to the candidate and drops it from
`CANDIDATES`. Declaring a candidate is opt-in, so its stricter rules need no new major version.

### Standard 3 (candidate, 20 December 2026)

| Tool | Standard 2 | Standard 3 | Why |
| --- | --- | --- | --- |
| Bun (`packageManager`) | 1.4.5 | 1.5.0 | [Bun 1.5](https://bun.com/blog/bun-v1.5): security fixes in the package manager, TLS and HTTP since 1.4.5; `--frozen-lockfile` also fails when a direct dependency is locked outside its range; on Linux only the host's libc build is installed. Breaking for tests: async assertions in `bun test` need an `await` |
| vite-plus | 1.8.0 | 1.12.0 | [1.12.0](https://github.com/voidzero-dev/vite-plus/releases/tag/v1.12.0) is the first version without [GHSA-wjh6-3hx9-jchm](https://github.com/voidzero-dev/vite-plus/security/advisories/GHSA-wjh6-3hx9-jchm) (high), and 1.11.1 fixed four more, all in `vp`'s own downloads and config reads; depends on Vitest 5.1.2, vite-plus-core 8.4.5000 and tsrs 7.1.0, bundles Oxlint 1.99.0 and Oxfmt 0.84.0 |
| tsrs, where the root package.json or its catalogs pin it | not checked | 7.1.0 | [7.1.0](https://github.com/oxc-project/tsrs/releases/tag/v7.1.0), the first stable release (TypeScript 7.1.2) |
| Turbo | 2.11.10 | 2.11.17 | [2.11.15–2.11.17](https://github.com/vercel/turborepo/releases/tag/v2.11.17): `--affected` across the whole graph and every Bun copy of a package |
| Node | 26 | 26 | unchanged |
| code-style | 1.0.4 | 1.0.4 | unchanged |

Standard 3 also checks the lock (`toolchain.lock-platforms`): every platform binary that a locked package lists as an
optional dependency must be in the lock, and at the version that package pins when the pin is exact (a range is
checked for presence only). A binary in the lock is one whose entry names an `os` or `cpu`; one the lock leaves out is
known by its name, which must carry both an OS and an architecture that the rule knows, such as `darwin-arm64` or
`linux-armv6`. Ordinary optional dependencies, an optional feature rather than a binary, are not checked, nor is a
left-out binary whose name lacks either part: `fsevents` names neither, and a WebAssembly build named `…-wasm32-wasi`
names an architecture (`wasm32`) but no OS. Bun locks a young release's platform binaries only once they pass
`minimumReleaseAge`, and leaves the rest out without an error. vite-plus 1.11.1 and tsrs 7.1.0 did this on 19 and 20
December 2026. A frozen install of such a lock still passes on the Linux runner. On a Mac or Windows machine it either
gets no `vp` or `tsrs` binary, or the binary of the version locked before: vite-plus 1.8.0's binary under vite-plus
1.11.1's JavaScript.

The rule reads the lock; it installs nothing and runs nothing. The candidate, then with vite-plus 1.11.1, was verified on a throwaway copy of
a consumer repository on Linux: conformance, a native `bun install --frozen-lockfile`, and
`bun install --frozen-lockfile --os=darwin --cpu=arm64` (and `--os=win32 --cpu=x64`). Those cross-target installs
show which binaries a Mac or Windows machine resolves from the lock. They do not run those binaries on a Mac or on
Windows.

It also checks Vitest and the `vite` alias against what vite-plus 1.12.0 depends on (`toolchain.vite-plus-bundle`):
Vitest where the root package.json pins it (a dependency, the root's catalogs, `overrides` or `resolutions`), and `vite`
where `overrides` or `resolutions` pin it, which must be `npm:@voidzero-dev/vite-plus-core@8.4.5000`. Pins left at
standard 2's versions install a second Vite core and a second Vitest.

And it checks every literal `bun-version:` in `.github/workflows` against the standard's Bun (`toolchain.bun`). A
workflow that runs `oven-sh/setup-bun` itself, such as a deploy, otherwise keeps installing the old Bun after
`packageManager` moves. The check reads lines, not YAML. It reads a key of the block below a `with:` key
(`bun-version: 1.4.5`, the key quoted or not), or of a flow mapping on the `with:` line itself
(`with: { bun-version: 1.4.5 }`). That is where a step or a reusable workflow call gives an input, but any `with:`
counts: one in a matrix entry (`strategy.matrix.include`) or written in a script's text is read the same way. A key
outside a `with:` (an `inputs:` declaration, a matrix value, a `run:` line), a longer input name such as
`custom-bun-version`, a block scalar (`bun-version: |`), a flow mapping over several lines, a value with an expression
(`${{ ... }}`) and `bun-version-file` are not checked. Standards 1 and 2 do not check these lines. `toolchain.node`
reads `node-version` the same way, in every standard.

Moving a repository to standard 3:

1. Set the versions above, Vitest 5.1.2, the `vite` alias `npm:@voidzero-dev/vite-plus-core@8.4.5000`, and
   `"standard": "3"` in `.github/vexel-ci.json`. Move the `@vitest/*` packages the repository pins (such as
   `@vitest/coverage-v8`) to 5.1.2 by hand: conformance checks only `vitest` itself. Change every existing reference
   to `setup` and `conformance`, wherever a workflow uses one (`setup` in deploys too), to the release that adds
   standard 3 or later: an older `setup` fails on a standard it does not know. Set any literal `bun-version:` in the
   workflows to 1.5.0.
2. Run `bun install`, then conformance (`python3 -I run.py vexel_ci.conformance --root <checkout>`).
3. A `toolchain.lock-platforms` finding that names packages means the lock leaves out a platform binary, or holds it
   at another version than an exact pin names. The usual cause is a release younger than the repository's
   `minimumReleaseAge` when the lock was written; a lock edited by hand or merged badly can also do it. Delete the
   lock entries of the packages the finding names and lock again, after the release has passed the gate if it is the
   cause. A plain `bun install` or `bun update` keeps the incomplete entries; each package entry is one line under
   `packages`, such as every line whose value starts with `["vite-plus@`, `["tsrs@`, `["@voidzero-dev/vite-plus` or
   `["@tsrs/`. To adopt a release before it passes the gate, a repository may exempt only what its own policy allows:
   the exact `name@version` of a directly chosen tool it trusts and the platform binaries of that same release, after
   checking their provenance (one release workflow and commit, with integrity that matches the attestation). Every
   other dependency, direct or indirect, keeps the age gate and the advisory scanner; no package is exempted by name
   alone. A finding that there is no text `bun.lock`, or that it does not parse, needs a text lock written again
   (`bun install --save-text-lockfile`, then remove any `bun.lockb`), not a wait.
4. Run `vp check --fix --continue-on-error` once, as vite-plus 1.10.0, 1.11.0 and 1.12.0 advise. Oxlint 1.99, Oxfmt 0.84
   and tsrs can report or reformat code that passed before. Commit the formatting on its own.
5. Note vite-plus's behaviour changes:
   - Cached `vp run` tasks no longer receive `GITHUB_*`, `*_TOKEN` and most `VP_*` variables (1.9.0).
   - `vp check`, `vp lint` and `vp fmt` read the `lint` and `fmt` sections of `vite.config.*` as literals. Plugins can
     no longer add them, and code that runs only inside the Oxlint or Oxfmt process no longer runs (1.10.0, 1.11.1).
   - A bare `vp lint --no-ignore` now also turns off `.gitignore` and `ignorePatterns` (1.11.0).
   - `vp` no longer downloads package managers through `NPM_CONFIG_REGISTRY`; a mirror goes in `VP_PM_REGISTRY` (1.12.0).
   - `vp lint` reports custom matcher types that do not work with Vitest 5, as an error by default (1.12.0).

The advisory scan stays on for such a change: the scope action marks any change to `bun.lock`, a `package.json`,
`bunfig.toml` or `patches/` as a dependency change, and `setup` then installs with the scanner.

A change that breaks an input or an output, or a stricter conformance rule, is a new major version (`v2`). One
exception: a rule that shipped as a warning (`WARNING_RULES` in `vexel_ci/conformance.py`, so it fails no strict run)
may turn strict within `v1` once every consumer passes it, checked against each consumer's integration branch
before `v1` moves. `flow.route-key` turned strict that way in v1.8.0 (2 December 2026), and
`tests.no-retry` in v1.11.0 (12 December 2026).

## Development

```sh
python3 -m unittest discover -s tests
```

The suite uses fakes for GitHub and runs offline in under a second; the `test` workflow runs it on every pull
request. Keep the code standard-library only and Python 3.9 compatible. `tests/test_actions.py` checks every
`action.yml` (declared inputs, the modules it runs, YAML values GitHub would fail to parse), and
`tests/test_conformance.py` keeps the template conformant.

## License

[MIT](LICENSE).
