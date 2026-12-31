import base64
import dataclasses
import json
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from vexel_ci.conformance import GitHubFiles, LocalFiles, check_repository, report
from vexel_ci.conformance import main as conformance_main
from vexel_ci.standard import LATEST, STANDARDS

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
TOOLS = STANDARDS[LATEST]


def package(**overrides):
    value = {
        "packageManager": f"bun@{TOOLS.bun}",
        "devDependencies": {"turbo": "catalog:", "vite-plus": TOOLS.vite_plus,
                            "@vexel-studios/code-style": f"github:Vexel-Studios/code-style#v{TOOLS.code_style}"},
        "catalog": {"turbo": TOOLS.turbo},
        "scripts": {"lint": "turbo run lint", "test": "turbo run test"},
    }
    value.update(overrides)
    return value


class ConformanceTest(unittest.TestCase):
    """The template the standard hands out, and the drift each rule catches in a copy of it."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / ".github/workflows").mkdir(parents=True)
        shutil.copy(TEMPLATES / "ci.yml", self.root / ".github/workflows/ci.yml")
        shutil.copy(TEMPLATES / "vexel-ci.json", self.root / ".github/vexel-ci.json")
        (self.root / "turbo.json").write_text(json.dumps({"globalEnv": ["CI_RUNTIME"]}))
        self.write("package.json", json.dumps(package()))

    def write(self, path, text):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def edit_ci(self, old, new):
        path = self.root / ".github/workflows/ci.yml"
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def findings(self):
        return check_repository(LocalFiles(self.root))[1]

    def rules(self):
        return {finding.rule for finding in self.findings() if not finding.deviation and not finding.warning}

    def test_the_template_conforms(self):
        self.assertEqual(self.findings(), [])

    def test_the_merge_key_in_the_router_fails_a_strict_run(self):
        self.edit_ci("secrets.VEXEL_CI_ROUTE_PRIVATE_KEY }}", "secrets.VEXEL_CI_ROUTE_PRIVATE_KEY || secrets.VEXEL_CI_BOT_PRIVATE_KEY }}")
        failed = [f for f in self.findings() if f.rule == "flow.route-key"]
        self.assertEqual([(f.warning, "VEXEL_CI_BOT_PRIVATE_KEY" in f.message) for f in failed], [(False, True)])
        self.assertEqual(conformance_main(["--root", str(self.root), "--strict"]), 1)

    def test_vp_lint_and_fmt_need_their_sections_in_vite_config(self):
        self.write("package.json", json.dumps(package(scripts={"lint": "turbo run lint", "format:check": "vp fmt --check"})))
        self.assertEqual(self.rules(), {"toolchain.vite-config"})
        self.write("vite.config.ts", "export default defineConfig({ lint: { extends: [oxlint] } })\n")
        self.assertEqual(self.rules(), {"toolchain.vite-config"})
        self.write("vite.config.ts", "export default defineConfig({\n  lint: lintConfig,\n  fmt: fmtConfig,\n})\n")
        self.assertEqual(self.rules(), set())
        for shorthand in ("export default defineConfig({ fmt, lint })\n", "export default defineConfig({\n  lint,\n  fmt\n})\n"):
            with self.subTest(shorthand=shorthand):
                self.write("vite.config.ts", shorthand)
                self.assertEqual(self.rules(), set())

    def test_a_corepack_hash_and_a_node_expression_still_conform(self):
        self.write("package.json", json.dumps(package(packageManager=f"bun@{TOOLS.bun}+sha512.abc")))
        self.edit_ci("    timeout-minutes: 15\n    env:", "    timeout-minutes: 15\n    # node-version: 22\n    env:")
        self.write(".github/workflows/deploy.yml", "jobs:\n  deploy:\n    runs-on: ${{ fromJSON(vars.CI_RUNS_ON) }}\n    steps:\n      - uses: actions/setup-node@v7\n        with:\n          node-version: ${{ env.NODE }}\n")
        self.assertEqual(self.findings(), [])

    def test_a_named_node_version_is_checked_against_the_declared_standard(self):
        deploy = "jobs:\n  deploy:\n    runs-on: ${{ fromJSON(vars.CI_RUNS_ON) }}\n    steps:\n      - uses: actions/setup-node@v7\n        with:\n          node-version: %s\n"
        for standard, node, rules in (("1", "24", set()), ("1", "26", {"toolchain.node"}), ("2", "26", set()), ("2", "24", {"toolchain.node"})):
            with self.subTest(standard=standard, node=node):
                self.write(".github/vexel-ci.json", json.dumps({"standard": standard, "kind": "typescript"}))
                self.write(".github/workflows/deploy.yml", deploy % node)
                self.assertEqual(self.rules(), rules)

    def test_the_old_ci_runners_paths_still_conform_while_consumers_move(self):
        path = self.root / ".github/workflows/ci.yml"
        path.write_text(path.read_text().replace("Vexel-Studios/ci-actions/", "Vexel-Studios/ci-runners/.github/actions/"))
        self.assertEqual(self.findings(), [])

    def test_the_previous_vite_plus_is_a_warning_while_a_standard_names_one(self):
        moving = dataclasses.replace(TOOLS, vite_plus_previous="1.7.0")
        self.write("package.json", json.dumps(package(devDependencies={**package()["devDependencies"], "vite-plus": "1.7.0"})))
        with mock.patch.dict(STANDARDS, {LATEST: moving}):
            upgrade = [f for f in self.findings() if f.rule == "toolchain.upgrade"]
            self.assertEqual([(f.warning, TOOLS.vite_plus in f.message) for f in upgrade], [(True, True)])
            self.assertEqual(self.rules(), set())
            self.assertEqual(conformance_main(["--root", str(self.root), "--strict"]), 0)

    def test_vite_plus_1_7_0_fails_now_that_every_consumer_has_moved(self):
        self.write("package.json", json.dumps(package(devDependencies={**package()["devDependencies"], "vite-plus": "1.7.0"})))
        self.assertEqual({f.rule for f in self.findings()}, {"toolchain.vite-plus"})
        self.assertEqual(conformance_main(["--root", str(self.root), "--strict"]), 1)

    def test_tool_versions_must_be_exact_pins_of_the_standard(self):
        cases = {
            "toolchain.bun": package(packageManager="bun@1.4.4"),
            "toolchain.vite-plus": package(devDependencies={**package()["devDependencies"], "vite-plus": "1.6.0"}),
            "toolchain.vite-plus (range)": package(devDependencies={**package()["devDependencies"], "vite-plus": f"^{TOOLS.vite_plus}"}),
            "toolchain.code-style": package(devDependencies={**package()["devDependencies"], "@vexel-studios/code-style": "github:Vexel-Studios/code-style#v1.0.3"}),
            "toolchain.turbo": package(catalog={"turbo": "2.11.7"}),
            "toolchain.task-runner": package(scripts={"test": "vp run -r test"}),
        }
        for rule, value in cases.items():
            with self.subTest(rule):
                self.write("package.json", json.dumps(value))
                self.assertEqual(self.rules(), {rule.split()[0]})

    def standard_3(self, lock):
        """A repository that declares candidate standard 3, with standalone tsrs and the given bun.lock text."""
        three = STANDARDS["3"]
        self.write(".github/vexel-ci.json", json.dumps({"standard": "3", "kind": "typescript"}))
        self.write("package.json", json.dumps(package(
            packageManager=f"bun@{three.bun}",
            devDependencies={"turbo": "catalog:", "vite-plus": three.vite_plus, "tsrs": "catalog:",
                             "@vexel-studios/code-style": f"github:Vexel-Studios/code-style#v{three.code_style}"},
            catalog={"turbo": three.turbo, "tsrs": three.tsrs},
        )))
        if lock is not None:
            self.write("bun.lock", lock)

    # Bun's text lock as it writes it (trailing commas). vite-plus nests its own tsrs, whose darwin binary Bun
    # places one level up, beside it under vite-plus: the lookup must find it there, not at the root.
    LOCK = """{
  "lockfileVersion": 1,
  "packages": {
    "tsrs": ["tsrs@7.1.0", "", { "optionalDependencies": { "@tsrs/darwin-arm64": "7.1.0", "@tsrs/linux-x64-gnu": "7.1.0", }, "bin": { "tsrs": "./bin/a,] \\"b\\"" }, }, "sha512-a"],
    "@tsrs/darwin-arm64": ["@tsrs/darwin-arm64@7.1.0", "", { "os": "darwin", "cpu": "arm64" }, "sha512-b"],
    "@tsrs/linux-x64-gnu": ["@tsrs/linux-x64-gnu@7.1.0", "", { "os": "linux", "cpu": "x64" }, "sha512-c"],
    "vite-plus": ["vite-plus@1.11.1", "", { "dependencies": { "tsrs": "=7.1.0-rc.5" }, "optionalDependencies": { "@voidzero-dev/vite-plus-darwin-arm64": "1.11.1", "@voidzero-dev/vite-plus-linux-x64-gnu": "1.11.1" } }, "sha512-d"],
    "@voidzero-dev/vite-plus-darwin-arm64": ["@voidzero-dev/vite-plus-darwin-arm64@1.11.1", "", { "os": "darwin", "cpu": "arm64" }, "sha512-e"],
    "@voidzero-dev/vite-plus-linux-x64-gnu": ["@voidzero-dev/vite-plus-linux-x64-gnu@1.11.1", "", { "os": "linux", "cpu": "x64" }, "sha512-f"],
    "vite-plus/tsrs": ["tsrs@7.1.0-rc.5", "", { "optionalDependencies": { "@tsrs/darwin-arm64": "7.1.0-rc.5" } }, "sha512-g"],
    "vite-plus/@tsrs/darwin-arm64": ["@tsrs/darwin-arm64@7.1.0-rc.5", "", { "os": "darwin", "cpu": "arm64" }, "sha512-h"],
  },
}
"""

    def test_candidate_standard_3_conforms_with_a_lock_that_holds_every_platform(self):
        self.standard_3(self.LOCK)
        self.assertEqual(self.findings(), [])
        self.assertIn("standard 3 (a candidate; the default is 2)", report("repo", "3", []))

    def test_standard_3_reports_platform_packages_a_young_release_left_out_of_the_lock(self):
        # As Bun 1.5.0 locked them on Linux while the other binaries were inside the release-age gate:
        # vite-plus's darwin binary dropped, tsrs's listed as unresolved, and the hoisted darwin binary another tsrs's.
        dropped = self.LOCK.replace(
            '    "@voidzero-dev/vite-plus-darwin-arm64": ["@voidzero-dev/vite-plus-darwin-arm64@1.11.1", "", { "os": "darwin", "cpu": "arm64" }, "sha512-e"],\n', "")
        hoisted = self.LOCK.replace('"@tsrs/darwin-arm64@7.1.0", ""', '"@tsrs/darwin-arm64@7.1.0-rc.5", ""')
        unresolved = hoisted.replace('"7.1.0", }, "bin"', '"7.1.0", }, "unresolved": ["@tsrs/darwin-arm64"], "bin"')
        # A binary for an architecture the name rule must know, left out with no entry to read `cpu` from.
        armv6 = self.LOCK.replace('"@voidzero-dev/vite-plus-linux-x64-gnu": "1.11.1" }',
                                  '"@voidzero-dev/vite-plus-linux-x64-gnu": "1.11.1", "@voidzero-dev/vite-plus-linux-armv6": "1.11.1" }')
        for name, lock, expected in (
            ("dropped", dropped, "vite-plus@1.11.1: @voidzero-dev/vite-plus-darwin-arm64"),
            ("dropped, armv6", armv6, "vite-plus@1.11.1: @voidzero-dev/vite-plus-linux-armv6"),
            ("unresolved", unresolved, "tsrs@7.1.0: @tsrs/darwin-arm64. "),
            ("another version", hoisted, "tsrs@7.1.0: @tsrs/darwin-arm64 (locked 7.1.0-rc.5, needs 7.1.0)"),
            ("no lock", None, "No text bun.lock"),
        ):
            with self.subTest(name):
                (self.root / "bun.lock").unlink(missing_ok=True)
                self.standard_3(lock)
                found = [f.message for f in self.findings() if f.rule == "toolchain.lock-platforms"]
                self.assertEqual(len(found), 1, found)
                self.assertIn(expected, found[0])
                self.assertEqual(conformance_main(["--root", str(self.root), "--strict"]), 1)

    def test_standard_3_lock_rule_checks_only_platform_binaries(self):
        # Ordinary optional features (an image module's ipx, an editor's menus) are no platform binary: one a lock leaves
        # out or lists as unresolved, or holds at another version, is no finding, while the binary dropped beside it is.
        ordinary = (
            '    "@nuxt/image": ["@nuxt/image@2.0.0", "", { "optionalDependencies": { "ipx": "^3.1.1" }, "unresolved": ["ipx"] }, "sha512-i"],\n'
            '    "@tiptap/vue-3": ["@tiptap/vue-3@3.0.0", "", { "optionalDependencies": { "@tiptap/extension-bubble-menu": "3.0.0" } }, "sha512-j"],\n'
            '    "@tiptap/extension-bubble-menu": ["@tiptap/extension-bubble-menu@3.1.0", "", {}, "sha512-k"],\n'
        )
        lock = self.LOCK.replace('  "packages": {\n', '  "packages": {\n' + ordinary).replace(
            '    "@voidzero-dev/vite-plus-darwin-arm64": ["@voidzero-dev/vite-plus-darwin-arm64@1.11.1", "", { "os": "darwin", "cpu": "arm64" }, "sha512-e"],\n', "")
        # A range pins presence only: a platform binary at another version within it is no finding.
        lock = lock.replace('"@tsrs/darwin-arm64": "7.1.0", "@tsrs/linux', '"@tsrs/darwin-arm64": "^7.1.0-rc.1", "@tsrs/linux').replace(
            '"@tsrs/darwin-arm64@7.1.0", ""', '"@tsrs/darwin-arm64@7.1.0-rc.5", ""')
        self.standard_3(lock)
        found = [f.message for f in self.findings() if f.rule == "toolchain.lock-platforms"]
        self.assertEqual(len(found), 1, found)
        self.assertIn("vite-plus@1.11.1: @voidzero-dev/vite-plus-darwin-arm64", found[0])

    def test_standard_3_reports_a_lock_whose_entries_are_not_shaped_as_bun_writes_them(self):
        tsrs = '"tsrs": ["tsrs@7.1.0", "", { "optionalDependencies": { "@tsrs/darwin-arm64": "7.1.0", "@tsrs/linux-x64-gnu": "7.1.0", }, '
        for name, lock in (
            ("unresolved not a list", self.LOCK.replace(tsrs, tsrs + '"unresolved": true, ')),
            ("optional dependencies not an object", self.LOCK.replace(
                '"optionalDependencies": { "@tsrs/darwin-arm64": "7.1.0", "@tsrs/linux-x64-gnu": "7.1.0", }', '"optionalDependencies": ["x"]')),
            ("an optional dependency's version not a string", self.LOCK.replace('"@tsrs/linux-x64-gnu": "7.1.0", }', '"@tsrs/linux-x64-gnu": 7, }')),
            ("os not a name", self.LOCK.replace('{ "os": "linux", "cpu": "x64" }, "sha512-c"', '{ "os": 1, "cpu": "x64" }, "sha512-c"')),
            ("entry not a list", self.LOCK.replace('"vite-plus/tsrs": ["tsrs@7.1.0-rc.5", "", {', '"vite-plus/tsrs": {"x": ["tsrs@7.1.0-rc.5", "", {').replace(
                '"sha512-g"],', '"sha512-g"]},')),
        ):
            with self.subTest(name):
                self.standard_3(lock)
                found = [f.message for f in self.findings() if f.rule == "toolchain.lock-platforms"]
                self.assertEqual(len(found), 1, found)
                self.assertIn("bun.lock does not parse: package `", found[0])

    def test_standard_3_holds_a_workflow_that_installs_its_own_bun_to_the_standard(self):
        # A deploy workflow that runs setup-bun itself, outside the shared setup action, kept the old Bun after the move.
        self.standard_3(self.LOCK)
        three = STANDARDS["3"]
        old = f".github/workflows/deploy.yml sets bun-version 1.4.5; the standard is bun@{three.bun}"

        def reported(workflow):
            self.write(".github/workflows/deploy.yml", workflow)
            return [f.message for f in self.findings() if "bun-version" in f.message]

        steps = "jobs:\n  deploy:\n    runs-on: ${{ fromJSON(vars.CI_RUNS_ON) }}\n    steps:\n%s"
        setup_bun = steps % "      - uses: oven-sh/setup-bun@v2\n        with:%s\n"
        for name, inputs, expected in (
            ("the old Bun", "\n          bun-version: 1.4.5", [old]),
            ("the standard's Bun, quoted", f"\n          bun-version: '{three.bun}'", []),
            ("latest", "\n          bun-version: latest", [f".github/workflows/deploy.yml sets bun-version latest; the standard is bun@{three.bun}"]),
            ("a quoted key", '\n          "bun-version": "1.4.5"', [old]),
            ("an expression", "\n          bun-version: ${{ env.BUN }}", []),
            ("a version built from an expression", "\n          bun-version: v${{ env.BUN }}", []),
            ("words before an expression", "\n          bun-version: selected value ${{ env.BUN }}", []),
            ("the package.json's packageManager", "\n          bun-version-file: package.json", []),
            ("another input whose name ends in the key", "\n          custom-bun-version: 1.4.5", []),
            ("a comment", "\n          # bun-version: 1.4.5", []),
            ("a flow mapping", f" {{bun-version: {three.bun}, no-cache: true}}", []),
            ("a flow mapping without spaces", f" {{bun-version: {three.bun},no-cache: true}}", []),
            ("a flow mapping with the old Bun", " { no-cache: true, bun-version: 1.4.5 }", [old]),
            ("a flow mapping with an expression beside the old Bun", " {bun-version: 1.4.5, token: ${{ github.token }}}", [old]),
            ("a flow mapping whose quoted value names the key", ' {args: "a, bun-version: 1.4.5"}', []),
            ("an escaped quote in a flow value that names the key",
             ' {args: "a, \\"x, bun-version: 1.4.5\\"", bun-version: %s}' % three.bun, []),
            ("an escaped quote in a flow value beside the old Bun", ' {args: "a\\\\\\", b", bun-version: 1.4.5}', [old]),
            ("an escaped backslash ending a flow value beside the old Bun", ' {args: "a\\\\", bun-version: 1.4.5}', [old]),
            ("a single-quoted flow value ending in a backslash beside the old Bun", " {args: 'a\\', bun-version: 1.4.5}", [old]),
            ("a block scalar holding an expression", "\n          bun-version: |\n            ${{ env.BUN }}", []),
            ("a block scalar with chomping and indentation", "\n          bun-version: >-2\n            ${{ env.BUN }}", []),
            ("a block scalar with indentation and chomping", "\n          bun-version: |2+\n            ${{ env.BUN }}", []),
            ("a quoted bar", '\n          bun-version: "|"', [f".github/workflows/deploy.yml sets bun-version |; the standard is bun@{three.bun}"]),
        ):
            with self.subTest(name):
                self.assertEqual(reported(setup_bun % inputs), expected)
        for name, workflow, expected in (
            ("a step whose first key is with, then a script naming the key",
             steps % "      - with:\n          bun-version: 1.4.5\n        uses: oven-sh/setup-bun@v2\n"
             "      - run: |\n          bun-version: 1.4.4\n", [old]),
            ("a block scalar, then a step with the old Bun",
             steps % "      - uses: oven-sh/setup-bun@v2\n        with:\n          bun-version: |-\n            ${{ env.BUN }}\n"
             "      - uses: oven-sh/setup-bun@v2\n        with:\n          bun-version: 1.4.5\n", [old]),
            ("an input's multi-line value that names the key",
             steps % "      - uses: actions/github-script@v8\n        with:\n          script: |\n            bun-version: 1.4.5\n", []),
            ("a reusable workflow's call", "jobs:\n  deploy:\n    uses: ./.github/workflows/build.yml\n    with:\n      bun-version: 1.4.5\n", [old]),
            ("the key inside a command", steps % "      - run: echo foo, bun-version: 1.4.5 bun-version:diagnostic\n", []),
            ("the key inside a block scalar", steps % "      - run: |\n          echo \"{bun-version: 1.4.5}\"\n          bun-version: 1.4.5\n", []),
            ("a reusable workflow's input declaration",
             "on:\n  workflow_call:\n    inputs:\n      bun-version:\n        type: string\n"
             + setup_bun % "\n          bun-version: ${{ inputs.bun-version }}", []),
            ("a reusable workflow's input declared in a flow mapping",
             "on:\n  workflow_call:\n    inputs:\n      bun-version: { type: string, required: true }\n"
             + setup_bun % "\n          bun-version: ${{ inputs.bun-version }}", []),
        ):
            with self.subTest(name):
                self.assertEqual(reported(workflow), expected)
        # Standards 1 and 2 never checked these lines, so a repository that declares one is not held to them now.
        self.write(".github/vexel-ci.json", json.dumps({"standard": "2", "kind": "typescript"}))
        self.assertEqual(reported(setup_bun % "\n          bun-version: 1.4.4"), [])

    def test_standard_3_keeps_vitest_and_the_vite_alias_on_the_versions_vite_plus_uses(self):
        self.standard_3(self.LOCK)
        value = json.loads((self.root / "package.json").read_text())
        three = STANDARDS["3"]
        value["catalog"]["vitest"] = three.vitest
        value["overrides"] = {"vite": f"npm:@voidzero-dev/vite-plus-core@{three.vite_core}", "vitest": three.vitest}
        self.write("package.json", json.dumps(value))
        self.assertEqual(self.rules(), set())
        # Standard 2's pins left behind after vite-plus moved: a second Vite core and a second Vitest.
        value["catalog"]["vitest"] = "5.1.1"
        value["optionalDependencies"] = {"vitest": "5.1.0"}
        value["overrides"]["vite"] = "npm:@voidzero-dev/vite-plus-core@8.3.8001"
        self.write("package.json", json.dumps(value))
        found = {f.message.split(";")[0] for f in self.findings() if f.rule == "toolchain.vite-plus-bundle"}
        self.assertEqual(found, {"catalog pins `vitest` to `5.1.1`", "optionalDependencies pins `vitest` to `5.1.0`",
                                 "overrides pins `vite` to `npm:@voidzero-dev/vite-plus-core@8.3.8001`"})
        # The same pins are standard 2's own: a repository that declares it is not checked.
        self.write(".github/vexel-ci.json", json.dumps({"standard": "2", "kind": "typescript"}))
        self.assertNotIn("toolchain.vite-plus-bundle", {f.rule for f in self.findings()})

    def test_standard_3_checks_standalone_tsrs_where_the_root_or_its_catalogs_pin_it(self):
        self.standard_3(self.LOCK)
        base = json.loads((self.root / "package.json").read_text())
        dev = {k: v for k, v in base["devDependencies"].items() if k != "tsrs"}
        others = {k: v for k, v in base.items() if k not in ("devDependencies", "catalog")}
        old, new = "7.1.0-beta.tsrs4", STANDARDS["3"].tsrs

        def packages(tsrs):
            """Each place a root package.json can pin tsrs, with that pin; workspace packages take it from a catalog."""
            return {
                "a root dependency": {**others, "devDependencies": {**dev, "tsrs": tsrs}, "catalog": {**base["catalog"], "tsrs": new}},
                "a root optional dependency": {**others, "devDependencies": dev, "optionalDependencies": {"tsrs": tsrs}, "catalog": {**base["catalog"], "tsrs": new}},
                "the catalog, through a root `catalog:`": {**others, "devDependencies": {**dev, "tsrs": "catalog:"}, "catalog": {**base["catalog"], "tsrs": tsrs}},
                "the catalog only": {**others, "devDependencies": dev, "catalog": {**base["catalog"], "tsrs": tsrs}},
                "workspaces.catalog only": {**others, "devDependencies": dev, "workspaces": {"catalog": {**base["catalog"], "tsrs": tsrs}}},
                "a named catalog": {**others, "devDependencies": {**dev, "tsrs": "catalog:tools"}, "catalog": base["catalog"], "catalogs": {"tools": {"tsrs": tsrs}}},
            }

        stale, current = packages(old), packages(new)
        for place in stale:
            with self.subTest(place):
                self.write("package.json", json.dumps(stale[place]))
                found = [f.message for f in self.findings() if f.rule == "toolchain.tsrs"]
                self.assertEqual(len(found), 1, found)
                self.assertIn(old, found[0])
                self.assertEqual(self.rules(), {"toolchain.tsrs"})
                self.write("package.json", json.dumps(current[place]))
                self.assertEqual(self.rules(), set())
        # No standalone tsrs: vite-plus's own copy type-checks, and that is no pin.
        self.write("package.json", json.dumps({**others, "devDependencies": dev, "catalog": {"turbo": base["catalog"]["turbo"]}}))
        self.assertEqual(self.rules(), set())
        # Standard 2 does not check tsrs.
        self.write("package.json", json.dumps(packages(old)["the catalog only"]))
        self.write(".github/vexel-ci.json", json.dumps({"standard": "2", "kind": "typescript"}))
        self.assertNotIn("toolchain.tsrs", {f.rule for f in self.findings()})

    def test_over_the_api_a_lock_over_1_mb_is_read_from_its_blob(self):
        lock = base64.b64encode(self.LOCK.encode()).decode()
        responses = {
            "/repos/o/r/contents/bun.lock": {"type": "file", "encoding": "none", "content": "", "sha": "abc"},
            "/repos/o/r/git/blobs/abc": {"content": lock, "encoding": "base64"},
        }
        api = mock.Mock(get=lambda path: responses[path])
        self.assertEqual(GitHubFiles(api, "o/r").read("bun.lock"), self.LOCK)

    def test_an_earlier_standard_does_not_read_the_lock(self):
        self.write("bun.lock", "not a lock")
        self.assertEqual(self.findings(), [])

    def test_runner_rules(self):
        scenarios = {
            # One job fixed to a 4 vCPU Blacksmith runner.
            "fixed 4 vCPU": (
                "  tests:\n    needs: preflight\n    if: needs.preflight.outputs.mode == 'full' && needs.preflight.outputs.docs_only != 'true'\n    runs-on: ${{ fromJSON(needs.preflight.outputs.heavy_runs_on || vars.CI_RUNS_ON || '\"ubuntu-24.04\"') }}",
                "  tests:\n    needs: preflight\n    if: needs.preflight.outputs.mode == 'full' && needs.preflight.outputs.docs_only != 'true'\n    runs-on: blacksmith-4vcpu-ubuntu-2404",
                # The tests job leaves the heavy route too, so there is no tests job left.
                {"runners.blacksmith-2vcpu", "runners.no-fixed-blacksmith", "runners.routed", "flow.tests-job"},
            ),
            # The closing job on the router's runner.
            "closing job on the router": (
                "    runs-on: ${{ fromJSON(needs.preflight.outputs.small_runs_on",
                "    runs-on: ${{ fromJSON(vars.CI_ROUTER_RUNS_ON || needs.preflight.outputs.small_runs_on",
                {"cost.router-only"},
            ),
            "a GitHub-hosted job": (
                "    runs-on: ${{ fromJSON(needs.preflight.outputs.light_runs_on || vars.CI_LIGHT_RUNS_ON || vars.CI_RUNS_ON || '\"ubuntu-24.04\"') }}\n    timeout-minutes: 15",
                "    runs-on: ubuntu-latest\n    timeout-minutes: 15",
                {"runners.routed"},
            ),
        }
        for name, (old, new, rules) in scenarios.items():
            with self.subTest(name):
                self.setUp()
                self.edit_ci(old, new)
                self.assertEqual(self.rules(), rules)

    def test_a_merge_in_a_job_of_its_own_is_one_more_billed_job(self):
        self.edit_ci("  close:\n", "  merge:\n    needs: preflight\n    runs-on: ${{ fromJSON(needs.preflight.outputs.light_runs_on) }}\n    steps:\n      - uses: Vexel-Studios/ci-actions/merge-request@v1\n        with:\n          action: merge\n\n  close:\n")
        self.assertEqual(self.rules(), {"cost.closing-job"})

    def test_flow_rules(self):
        scenarios = {
            "flow.stale-base": ("action: check-base", "action: noop"),
            "flow.drafts": ("pull_request.draft", "pull_request.locked"),
            "flow.cache-recheck": ("verify-cache-hit@v1", "other@v1"),
        }
        for rule, (old, new) in scenarios.items():
            with self.subTest(rule):
                self.setUp()
                path = self.root / ".github/workflows/ci.yml"
                path.write_text(path.read_text().replace(old, new))
                self.assertEqual(self.rules(), {rule})

    def test_the_router_must_read_pull_requests_and_the_cache_must_hash_the_runtimes(self):
        self.edit_ci("      actions: read\n      pull-requests: read\n", "      actions: read\n")
        self.assertEqual(self.rules(), {"flow.router-permissions"})
        self.setUp()
        (self.root / "turbo.json").write_text(json.dumps({"globalEnv": ["OTHER"]}))
        self.assertEqual(self.rules(), {"flow.turbo-cache"})
        # A turbo.json with comments is not read, so it is not reported.
        (self.root / "turbo.json").write_text('{\n  // the runtimes\n  "globalEnv": ["CI_RUNTIME"]\n}')
        self.assertEqual(self.rules(), set())
        self.edit_ci("      contents: read\n      actions: read\n      pull-requests: read\n", "      contents: 'read'\n      actions: read  # verified pushes\n      pull-requests: read\n")
        self.assertEqual(self.rules(), set())
        self.edit_ci("    permissions:\n      contents: 'read'\n      actions: read  # verified pushes\n      pull-requests: read\n", "    permissions: read-all\n")
        self.assertEqual(self.rules(), set())

    def test_a_recorded_deviation_is_reported_but_is_no_violation(self):
        manifest = json.loads((TEMPLATES / "vexel-ci.json").read_text())
        manifest["deviations"] = [{"rule": "toolchain.bun", "reason": "Bun 1.4.5 breaks the Workers tests", "decided": "2026-11-23", "by": "the owner"}]
        self.write(".github/vexel-ci.json", json.dumps(manifest))
        self.write("package.json", json.dumps(package(packageManager="bun@1.4.4")))
        findings = self.findings()
        self.assertEqual([(f.rule, f.deviation) for f in findings], [("toolchain.bun", "Bun 1.4.5 breaks the Workers tests")])

    def test_the_tests_job_and_the_light_tests_scope(self):
        self.edit_ci("      - name: Test\n        run: bun x turbo run test\n", "      - name: Lint\n        run: bun x turbo run lint && bun x turbo run test\n")
        self.assertEqual(self.rules(), {"flow.tests-job"})
        self.setUp()
        self.edit_ci('scope=("--filter=[$TURBO_SCM_BASE]")', 'scope=()')
        self.assertEqual(self.rules(), {"flow.light-tests-scope"})

    def test_a_recorded_deviation_that_finds_nothing_is_still_reported(self):
        manifest = json.loads((TEMPLATES / "vexel-ci.json").read_text())
        manifest["deviations"] = [{"rule": "flow.tests-job", "reason": "one test job", "decided": "2026-11-23", "by": "the owner"}]
        self.write(".github/vexel-ci.json", json.dumps(manifest))
        findings = self.findings()
        self.assertEqual([(f.rule, f.deviation, f.triggered) for f in findings], [("flow.tests-job", "one test job", False)])
        self.assertEqual(self.rules(), set())
        text = report("example-org/app", "1", findings)
        self.assertIn("1 recorded but not triggered", text)
        self.assertIn("deviation (recorded, not triggered): one test job", text)

    def test_a_gated_merge_job_may_withdraw_its_own_refused_merge(self):
        # Mine-imator re-checks the base right before the merge and withdraws the request when it refuses.
        self.edit_ci("          merge-method: ${{ vars.CI_MERGE_METHOD || 'merge' }}\n",
                     "          merge-method: ${{ vars.CI_MERGE_METHOD || 'merge' }}\n"
                     "      - if: failure()\n        uses: Vexel-Studios/ci-actions/merge-request@v1\n        with:\n          action: blocked\n")
        self.assertEqual(self.rules(), set())

    def test_the_app_key_stays_out_of_jobs_that_run_in_every_run(self):
        # The pre-v1.4.0 template: the merge step inside the closing job, which runs in every run.
        self.edit_ci("    if: ${{ !cancelled() && needs.preflight.outputs.merge_request == 'true' && needs.preflight.outputs.mode == 'full' && needs.close.outputs.passed == 'true' }}\n",
                     "    if: ${{ !cancelled() }}\n")
        self.assertEqual(self.rules(), {"flow.merge-key-scope", "cost.closing-job"})

    def test_an_incomplete_deviation_records_nothing(self):
        manifest = json.loads((TEMPLATES / "vexel-ci.json").read_text())
        manifest["deviations"] = [{"rule": "toolchain.bun", "reason": "", "decided": "2026-11-23", "by": "the owner"},
                                  {"rule": "no.such.rule", "reason": "x", "decided": "2026-11-23", "by": "the owner"}]
        self.write(".github/vexel-ci.json", json.dumps(manifest))
        self.write("package.json", json.dumps(package(packageManager="bun@1.4.4")))
        self.assertEqual(self.rules(), {"manifest", "toolchain.bun"})

    def test_a_native_repository_skips_the_typescript_rules(self):
        manifest = json.loads((TEMPLATES / "vexel-ci.json").read_text())
        manifest["kind"] = "native"
        self.write(".github/vexel-ci.json", json.dumps(manifest))
        (self.root / "package.json").unlink()
        (self.root / "turbo.json").unlink()
        self.edit_ci("      - name: Decide what this run covers\n        id: scope\n        uses: Vexel-Studios/ci-actions/scope@v1",
                     "      - name: Decide what this run covers\n        id: scope\n        run: ./select-mode.sh")
        self.assertEqual(self.rules(), set())

    def retries(self):
        return [finding.message for finding in self.findings() if finding.rule == "tests.no-retry" and not finding.warning]

    def test_every_way_to_run_a_failed_test_again_is_reported(self):
        run = "        run: bun x turbo run test\n"
        ci = self.root / ".github/workflows/ci.yml"
        template = ci.read_text()
        for name, step in {
            "a retry flag": "        run: bun x vp test run --retry=2\n",
            "Playwright's flag over two lines": "        run: |\n          bun x playwright test \\\n            --retries 2\n",
            "CTest": "        run: ctest --preset release --repeat until-pass:3\n",
            "CTest on a timeout": "        run: ctest --preset release --repeat after-timeout:2\n",
            "a second try": "        run: npm test || npm test\n",
            "a wrapper script": "        run: bash .github/scripts/retry-on-hang.sh 12 bun run test --concurrency=2\n",
            "a loop": "        run: until bun run test:e2e; do sleep 5; done\n",
            "a loop while it fails": "        run: while ! bun run test; do sleep 5; done\n",
            "a retry action": "        uses: nick-fields/retry@v3\n        with:\n          command: bun run test\n",
            "a step that may fail": "        continue-on-error: true\n" + run,
            "a step that may fail on some runners": "        continue-on-error: ${{ runner.os == 'Windows' }}\n" + run,
        }.items():
            with self.subTest(name):
                self.edit_ci(run, step)
                self.assertEqual(len(self.retries()), 1, self.retries())
                ci.write_text(template)
        with self.subTest("a job that may fail"):
            self.edit_ci("\n  tests:\n", "\n  tests:\n    continue-on-error: true\n")
            self.assertEqual(len(self.retries()), 1)
            ci.write_text(template)
        for path, text in {
            ".github/scripts/run-tests.sh": "#!/usr/bin/env bash\nbunx vitest run --retry 3\n",
            "package.json": json.dumps(package(scripts={"test": "turbo run test", "test:ci": "vitest run --retry=1"})),
            "vitest.config.ts": "export default defineConfig({ test: { retry: process.env.CI ? 2 : 0 } })\n",
            "playwright.config.ts": "export default defineConfig({\n  retries: 1,\n})\n",
        }.items():
            with self.subTest(path):
                before = (self.root / path).read_text() if (self.root / path).exists() else None
                self.write(path, text)
                self.assertEqual(len(self.retries()), 1)
                self.write(path, before or "")

    def test_retries_that_run_no_test_are_fine(self):
        # Forms the consumers use: downloads and polls that retry, retries turned off, tests of retry code.
        self.edit_ci("        run: bun x turbo run test\n", "\n".join((
            "        run: |",
            "          curl --fail --retry 3 --retry-all-errors -o tool.tgz https://example.com/tool.tgz",
            "          until test -s ready; do sleep 1; done",
            "          bun x turbo run test || status=$?",
            "          ctest --preset release --repeat until-fail:20",
            "          for app in web landing; do bun run --cwd \"apps/$app\" test; done",
            "          bun x turbo run test  # no retry: a flaky test is a defect",
            "          bun x vitest run --retry=0 test/retry-policy.test.ts",
            "          bun x turbo run test --filter=@example/retry",
            "      - name: Publish the report",
            "        continue-on-error: true",
            "        run: bun run publish-report", "",
        )))
        self.write("playwright.config.ts", "// No retries: 2 would hide a flaky test.\nexport default defineConfig({ retries: 0 })\n")
        self.assertEqual(self.findings(), [])


if __name__ == "__main__":
    unittest.main()
