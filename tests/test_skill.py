"""检查发布范围和投稿说明中的命令，不执行文档中的命令。"""

import csv
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from scripts.bili_review import COLUMNS


ROOT = Path(__file__).resolve().parents[1]


class SkillTests(unittest.TestCase):
    def test_empty_templates(self):
        with (ROOT / "profile/发布记录.example.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(list(csv.reader(f)), [COLUMNS])
        for name in ("profile/账号定位.example.md", "references/优秀投稿样本.example.md"):
            self.assertTrue((ROOT / name).read_text(encoding="utf-8").strip())

    def test_documented_commands_match_script_options(self):
        docs = "\n".join((ROOT / path).read_text(encoding="utf-8")
                         for path in ("SKILL.md", "references/covers.md"))
        for script in ("bili_brief.py", "bili_cover.py", "bili_review.py"):
            prefix = f"python -X utf8 scripts/{script}"
            self.assertIn(prefix, docs)
            help_text = subprocess.check_output(
                [sys.executable, "-X", "utf8", str(ROOT / "scripts" / script), "--help"],
                encoding="utf-8")
            options = set(re.findall(r"--[a-z][a-z-]*", help_text))
            for args in re.findall(re.escape(prefix) + r"([^\n`]*)", docs):
                self.assertFalse(set(re.findall(r"--[a-z][a-z-]*", args)) - options, args)
        self.assertEqual(set(re.findall(r"--check-package --stage (\w+)", docs)),
                         {"candidate", "final"})

    @unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "需要 Git 工作区")
    def test_private_material_stays_out_of_git(self):
        for path in (".cache/session/source.tsv", ".cache/session/layout/01.jpg",
                     "bili/投稿包.md", "profile/账号定位.md", "profile/发布记录.csv",
                     "profile/本号实测.md", "references/优秀投稿样本.md", ".env"):
            with self.subTest(path=path):
                subprocess.run(["git", "check-ignore", "--quiet", "--no-index", "--", path],
                               cwd=ROOT, check=True)
        self.assertFalse(subprocess.check_output(
            ["git", "ls-files", "--cached", "--ignored", "--exclude-standard"], cwd=ROOT),
            "已跟踪的文件超出公开范围，请先检查 Git 暂存区和提交历史。")
