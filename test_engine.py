import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pob


ROOT = Path(__file__).resolve().parent


class SharedEngine(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows console creation")
    def test_engine_git_checks_run_without_a_console(self):
        with patch("subprocess.Popen", wraps=subprocess.Popen) as launch:
            pob.engine_path()

        commands = [call.args[0] for call in launch.call_args_list]
        self.assertIn(["git", "rev-parse", "HEAD"], commands)
        self.assertIn(["git", "--no-optional-locks", "status", "--porcelain"], commands)
        for call in launch.call_args_list:
            self.assertTrue(call.kwargs.get("creationflags", 0) & subprocess.CREATE_NO_WINDOW, call)

    def test_worktree_removal_preserves_engine(self):
        engine = Path(os.environ["LOCALAPPDATA"]) / "poe/PoB2/v0.26.0"
        files = [engine / "runtime/lua51.dll", engine / "src/HeadlessWrapper.lua"]
        before = [path.read_bytes() for path in files]

        def check_cli(checkout):
            python = [sys.executable, "-B"]
            build = "fixtures/stormweaver.xml"
            doctor = subprocess.check_output(python + ["verify.py", "--doctor", build],
                                             cwd=checkout, text=True)
            self.assertIn(str(engine), doctor)
            result = subprocess.check_output(python + ["compare.py", build, "fixtures/belt.txt"],
                                             cwd=checkout, text=True)
            self.assertIn("UPGRADE | +86 Effective Hit Pool", " ".join(result.split()))
            self.assertFalse(os.path.lexists(checkout / ".pob"))

        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder) / "repo"
            worktree = Path(folder) / "worktree"
            repo.mkdir()
            for pattern in ("*.py", "*.lua", ".gitignore"):
                for source in ROOT.glob(pattern):
                    shutil.copyfile(source, repo / source.name)
            shutil.copytree(ROOT / "fixtures", repo / "fixtures")

            def git(*args):
                subprocess.run(["git", *args], cwd=repo, check=True, stdout=subprocess.DEVNULL)

            git("init", "-q")
            git("add", ".")
            git("-c", "user.name=Test", "-c", "user.email=test@example.org",
                "commit", "--no-gpg-sign", "-qm", "CLI fixtures")
            git("worktree", "add", "-q", "--detach", worktree)
            check_cli(worktree)
            git("worktree", "remove", worktree)
            self.assertFalse(worktree.exists())
            self.assertEqual(before, [path.read_bytes() for path in files])
            check_cli(repo)
