"""用同目录的不同时间轴验证字幕、元数据和章节选择。"""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import bili_brief


class BriefTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.review = self.folder / "review"
        self.review.mkdir()
        self.out = self.folder / "bili"
        self.name = "TIME's [Q&A] 访谈"
        self.source = self.folder / (self.name + ".mp4")
        self.cut = self.folder / (self.name + "_cut.mp4")
        self.source.touch()
        self.cut.touch()
        self.info = self.folder / (self.name + ".info.json")
        self.info.write_text(json.dumps({
            "title": "访谈 | 完整版", "duration": 600, "channel": "访谈频道",
            "chapters": [{"start_time": 20, "title": "旧章节广告"}],
        }), encoding="utf-8")
        self.original_srt = self.review / (self.name + ".en.bilingual.srt")
        self.cut_srt = self.review / (self.name + ".en.bilingual.cut.srt")
        self.write_srt(self.original_srt, "原片广告")
        self.write_srt(self.cut_srt, "剪后访谈")

    @staticmethod
    def write_srt(path, text):
        path.write_text(f"1\n00:00:01,000 --> 00:00:05,000\nTest.\n{text}\n", encoding="utf-8")

    def brief(self, path, *args):
        with patch.object(sys, "argv", ["bili_brief.py", str(path), *args]), redirect_stdout(StringIO()):
            bili_brief.main()
        return [(self.out / name).read_text(encoding="utf-8") for name in ("brief.md", "transcript.txt")]

    def test_original_and_cut_are_separate(self):
        original, text = self.brief(self.folder)
        self.assertIn("旧章节广告", original)
        self.assertIn("原片广告", text)
        self.assertNotIn("剪后访谈", text)
        self.assertIn(self.source.name, original)
        with patch.object(bili_brief.subprocess, "run") as probe:
            probe.return_value.stdout = b"490.01"
            for target in (self.cut, self.folder):
                brief, text = self.brief(target, "--cut")
                self.assertIn("访谈频道", brief)
                self.assertIn("8:10", brief)
                self.assertIn(self.cut.name, brief)
                self.assertIn("review/" + self.cut_srt.name, brief)
                self.assertNotIn("旧章节广告", brief)
                self.assertIn("剪后访谈", text)
                self.assertNotIn("原片广告", text)
                self.assertIn(str(self.cut.resolve()), probe.call_args.args[0])

    def test_missing_cut_copy_cannot_overwrite_existing_brief(self):
        before = self.brief(self.folder)
        self.cut_srt.unlink()
        for target, args in [(self.cut, ()), (self.source, ("--cut",)), (self.cut, ("--cut",))]:
            with self.subTest(target=target), self.assertRaises(SystemExit):
                self.brief(target, *args)
        after = [(self.out / name).read_text(encoding="utf-8") for name in ("brief.md", "transcript.txt")]
        self.assertEqual(before, after)

    def test_legacy_cut_copy_without_probe_uses_annotated_estimate(self):
        self.cut_srt.rename(self.folder / (self.name + ".en-orig.bilingual.cut.srt"))
        with patch.object(bili_brief.subprocess, "run", side_effect=FileNotFoundError):
            brief, text = self.brief(self.folder, "--cut")
        self.assertIn("0:05（按末条字幕估算", brief)
        self.assertIn("剪后访谈", text)

    def test_explicit_video_prevents_cross_attribution(self):
        (self.folder / "A.mp4").touch()
        self.write_srt(self.review / "A.en.bilingual.srt", "另一个人的发言")
        (self.folder / "A.info.json").write_text('{"title":"其他视频","channel":"其他频道"}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.brief(self.folder)
        brief, text = self.brief(self.source)
        self.assertIn("访谈频道", brief)
        self.assertIn("原片广告", text)
        self.info.unlink()
        with patch.object(bili_brief.subprocess, "run", side_effect=FileNotFoundError):
            brief, _ = self.brief(self.source)
        self.assertNotIn("其他频道", brief)
        self.assertIn("未知", brief)

    def test_latin_only_translation_and_legacy_folder(self):
        self.source.unlink()
        self.cut.unlink()
        self.write_srt(self.original_srt, "AI")
        brief, text = self.brief(self.folder)
        self.assertIn("中英双语", brief)
        self.assertIn("AI  ||  Test.", text)
        self.assertIn("视频文件 | 未找到", brief)

    def test_original_title_can_end_in_cut(self):
        self.source.unlink()
        self.cut_srt.unlink()
        self.original_srt.rename(self.review / (self.cut.stem + ".en.bilingual.srt"))
        self.info.rename(self.folder / (self.cut.stem + ".info.json"))
        brief, text = self.brief(self.folder)
        self.assertIn("旧章节广告", brief)
        self.assertIn("原片广告", text)
        with self.assertRaises(SystemExit):
            self.brief(self.folder, "--cut")
