"""Unit tests for scripts/registry.py — global memory of fab7-sdlc projects."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import registry  # noqa: E402


class TestRegistry(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.environ["FAB7_SDLC_HOME"] = self.home
        self.a = tempfile.mkdtemp()
        self.b = tempfile.mkdtemp()

    def tearDown(self):
        os.environ.pop("FAB7_SDLC_HOME", None)

    def test_global_dir_honors_env(self):
        self.assertEqual(registry.global_dir(), self.home)

    def test_register_and_list(self):
        registry.register(self.a, targets="claude")
        registry.register(self.b, targets="agents")
        paths = {p["path"] for p in registry.projects()}
        self.assertEqual(paths, {self.a, self.b})

    def test_register_is_idempotent_by_path(self):
        registry.register(self.a, targets="claude")
        registry.register(self.a, targets="claude")  # same path again
        self.assertEqual(len(registry.projects()), 1)

    def test_deregister(self):
        registry.register(self.a)
        registry.register(self.b)
        registry.deregister(self.a)
        paths = {p["path"] for p in registry.projects()}
        self.assertEqual(paths, {self.b})

    def test_existing_paths_skips_missing(self):
        registry.register(self.a)
        registry.register(os.path.join(self.a, "gone"))  # nonexistent dir
        self.assertEqual(registry.existing_project_paths(), [self.a])

    def test_empty_when_no_registry(self):
        self.assertEqual(registry.projects(), [])


if __name__ == "__main__":
    unittest.main()
