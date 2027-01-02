"""Build the JavaScript package in js/, run its own tests and compare it with this package.

Needs Node 20 or newer. Without it these tests are skipped, except in CI, where they fail.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path

import js_parity

JS = Path(__file__).resolve().parents[1] / "js"


def run(*command: str) -> str:
    out = subprocess.run(command, cwd=JS, capture_output=True, text=True, encoding="utf-8", check=False)
    if out.returncode:
        raise AssertionError(f"{' '.join(command)} failed:\n{out.stdout[-6000:]}\n{out.stderr[-3000:]}")
    return out.stdout


@unittest.skipUnless(JS.exists(), "js/ is not shipped with the sdist tests")
class JavaScriptTest(unittest.TestCase):
    node: str

    @classmethod
    def setUpClass(cls) -> None:
        node, npm = shutil.which("node"), shutil.which("npm")
        if not node or not npm or int(run(node, "--version").lstrip("v").split(".")[0]) < 20:
            message = "the tests of js/ need Node 20 or newer with npm"
            if os.environ.get("CI"):
                raise AssertionError(message)
            raise unittest.SkipTest(message)
        cls.node = node
        if not (JS / "node_modules" / "typescript").exists():
            run(npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund")
        run(npm, "run", "build")

    def test_javascript_tests(self) -> None:
        run(self.node, "--test", *sorted(str(p) for p in (JS / "test").glob("*.test.mjs")))

    def test_same_results_as_python(self) -> None:
        seen, mismatches = js_parity.compare(seed=1, count=3000, node=self.node)
        self.assertEqual(mismatches[:5], [], f"{len(mismatches)} cases differ")
        self.assertGreater(sum(seen.values()), 10_000)
