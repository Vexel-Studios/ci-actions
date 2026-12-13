import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from vexel_ci.node_version import main
from vexel_ci.standard import LATEST, MANIFEST_PATH, STANDARDS


class NodeVersionTest(unittest.TestCase):
    """The setup action's Node: a release that adds a standard must not move a repository on an older one."""

    def run_main(self, manifest):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory, "output")
            if manifest is not None:
                path = Path(directory, MANIFEST_PATH)
                path.parent.mkdir()
                path.write_text(manifest)
            printed = io.StringIO()
            with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}), redirect_stdout(printed):
                code = main(["--root", directory])
            return code, output.read_text() if output.exists() else "", printed.getvalue()

    def test_each_declared_standard_gets_its_own_node(self):
        for version, major in {"1": "24", "2": "26"}.items():
            with self.subTest(version):
                self.assertEqual(self.run_main(json.dumps({"standard": version}))[:2], (0, f"version={major}\n"))

    def test_without_a_manifest_the_latest_standards_node_is_installed_with_a_warning(self):
        code, output, printed = self.run_main(None)
        self.assertEqual((code, output), (0, f"version={STANDARDS[LATEST].node_major}\n"))
        self.assertIn("::warning", printed)

    def test_a_manifest_without_a_known_standard_fails_the_step(self):
        for manifest in ('{"standard": "99"}', "{}", "[]", "{not json"):
            with self.subTest(manifest):
                code, output, printed = self.run_main(manifest)
                self.assertEqual((code, output), (1, ""))
                self.assertIn("::error", printed)


if __name__ == "__main__":
    unittest.main()
