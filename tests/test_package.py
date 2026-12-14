"""用临时素材验证投稿包，不读写账号的真实稿件。"""

import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

from PIL import Image

from scripts.bili_cover import check_package, make_preview


HOME = "首页推荐-4x3.jpg"
SPACE = "个人空间-16x9.jpg"
PREVIEW = "五版封面对比.jpg"
CHAPTERS = "00:00:00 开场\n00:00:05 产品演示"


class PackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video = Path(tmp.name) / "人物专访"
        self.bili = self.video / "bili"
        self.covers = self.bili / "封面"
        self.covers.mkdir(parents=True)
        self.package = self.bili / "投稿包.md"
        self.chapter_file = self.bili / "章节.txt"
        for ext in ("mp4", "zh-Hans.srt", "en.cleaned.srt"):
            (self.video / f"TIME's Interview.{ext}").write_bytes(b"fixture")
        links = []
        for number in range(1, 6):
            name = f"{number:02d}-候选.jpg"
            Image.new("RGB", (64, 40), (40 * number, 0, 0)).save(self.covers / name)
            links.append(f"[{number:02d}](<封面/{name}>)")
        Image.new("RGB", (320, 40), "navy").save(self.covers / PREVIEW)
        self.draft = f"""# 投稿包 · 人物专访
[上传视频](<../TIME's Interview.mp4>)
[简体中文字幕](<../TIME's Interview.zh-Hans.srt>)
[英语字幕](<../TIME's Interview.en.cleaned.srt>)

## 封面
[五版封面对比](<封面/{PREVIEW}>)
{' '.join(links)}

## 标题
开发者怎样验证产品假设？
## 创作声明
转载
## 分区
科技
## 标签
`科技` `中英双语` `访谈` `人工智能` `产品` `AI` `开发者` `创业` `技术` `工程`
## 简介
工程师聊起团队如何验证产品假设。

本视频转载自 YouTube 频道 TIME《TIME's Interview》（2026 年 12 月 10 日）。
原视频：https://www.youtube.com/watch?v=abcDEF12345
## 置顶评论
你会怎样验证？
## 发布前检查
无
"""

    def check(self, text, stage="auto"):
        self.package.write_text(text, encoding="utf-8")
        check_package(self.video, stage=stage)

    def final(self):
        Image.new("RGB", (1600, 1200), "blue").save(self.covers / HOME)
        Image.new("RGB", (1920, 1080), "red").save(self.covers / SPACE)
        return self.draft.replace(
            "## 封面\n",
            "## 封面\n已选 [01 版《主题》](<封面/01-候选.jpg>)。\n"
            f"[首页推荐](<封面/{HOME}>)\n[个人空间](<封面/{SPACE}>)\n",
        )

    def chapters(self, text, lines=CHAPTERS):
        self.chapter_file.write_text(lines + "\n", encoding="utf-8")
        return text.replace(
            "## 置顶评论",
            f"## 章节文本\n[章节文件](<章节.txt>)\n```text\n{lines}\n```\n\n## 置顶评论",
        )

    def test_candidate_without_chapters_and_final_with_chapters(self):
        self.check(self.draft, "candidate")
        self.check(self.draft)
        finished = self.chapters(self.final())
        self.check(finished, "final")
        self.check(finished)

    def test_missing_file_or_misplaced_section(self):
        for original, replacement in (
            ("Interview.zh-Hans.srt", "Missing.zh-Hans.srt"),
            ("## 标题", "## 标签"),
            ("## 置顶评论", ""),
            ("## 分区\n科技\n## 标签", "## 标签\n科技\n## 分区"),
            (f"[五版封面对比](<封面/{PREVIEW}>)", ""),
            ("[05](<封面/05-候选.jpg>)", ""),
        ):
            with self.subTest(original=original), self.assertRaises(SystemExit):
                self.check(self.draft.replace(original, replacement), "candidate")

    def test_duplicate_and_corrupt_cover(self):
        fifth = self.covers / "05-候选.jpg"
        for data in ((self.covers / "01-候选.jpg").read_bytes(), b"corrupt"):
            fifth.write_bytes(data)
            with self.subTest(size=len(data)), self.assertRaises(SystemExit):
                self.check(self.draft)

    def test_incomplete_final(self):
        with self.assertRaises(SystemExit):
            self.check(self.draft, "final")
        Image.new("RGB", (1600, 1200)).save(self.covers / HOME)
        partial = self.draft.replace("## 封面", f"## 封面\n[首页推荐](封面/{HOME})")
        with self.assertRaises(SystemExit):
            self.check(partial)

    def test_final_must_link_both_uploads_and_identify_selection(self):
        finished = self.final()
        for line in ("已选 [01 版《主题》](<封面/01-候选.jpg>)。", f"[个人空间](<封面/{SPACE}>)"):
            with self.subTest(line=line), self.assertRaises(SystemExit):
                self.check(finished.replace(line, ""), "final")

    def test_selection_must_link_corresponding_number(self):
        finished = self.final()
        self.check(finished.replace("[01 版", "[01版"), "final")
        with self.assertRaises(SystemExit):
            self.check(finished.replace("[01 版", "[02 版"), "final")
        for wrong in ("封面/02-候选.jpg", "https://example.com/01.jpg"):
            with self.subTest(wrong=wrong), self.assertRaises(SystemExit):
                self.check(finished.replace("封面/01-候选.jpg>)。", f"{wrong}>)。[另见](<封面/01-候选.jpg>)"), "final")
        with self.assertRaises(SystemExit):
            self.check(finished, "candidate")

    def test_preview_must_be_followed_by_all_five_in_order(self):
        first = "[01](<封面/01-候选.jpg>)"
        second = "[02](<封面/02-候选.jpg>)"
        preview = f"[五版封面对比](<封面/{PREVIEW}>)"
        for stage, text in (("candidate", self.draft), ("final", self.final())):
            for invalid in (
                text.replace(first, ""),
                text.replace(f"{first} {second}", f"{second} {first}"),
                text.replace(f"{preview}\n{first}", f"{first}\n{preview}"),
            ):
                with self.subTest(stage=stage, text=invalid), self.assertRaises(SystemExit):
                    self.check(invalid, stage)

    def test_preview_tracks_replaced_or_reordered_images_without_editing_draft(self):
        self.check(self.draft, "candidate")  # 旧图无摘要，仍可核验
        original = self.package.read_bytes()
        make_preview(self.video)
        check_package(self.video, "candidate")
        first, second = self.covers / "01-候选.jpg", self.covers / "02-候选.jpg"
        for action in ("换图", "换序"):
            if action == "换图":
                Image.new("RGB", (64, 40), "lime").save(first)
            else:
                old_first = first.read_bytes()
                first.write_bytes(second.read_bytes())
                second.write_bytes(old_first)
            stale = (self.covers / PREVIEW).read_bytes()
            with self.subTest(action=action), self.assertRaisesRegex(SystemExit, "--make-preview"):
                check_package(self.video, "candidate")
            self.assertEqual((self.covers / PREVIEW).read_bytes(), stale)
            make_preview(self.video)
            check_package(self.video, "candidate")
            self.assertEqual(self.package.read_bytes(), original)

    def test_cut_subtitle_order_and_source(self):
        edited = self.draft.replace("Interview.mp4", "Interview_cut.mp4").replace(".srt>", ".cut.srt>")
        for suffix in ("_cut.mp4", ".zh-Hans.cut.srt", ".en.cleaned.cut.srt"):
            (self.video / ("TIME's Interview" + suffix)).write_bytes(b"cut")
        self.check(edited)
        (self.video / "Another.zh-Hans.cut.srt").write_bytes(b"unrelated")
        swapped = edited.replace("zh-Hans", "TEMP").replace("en.cleaned", "zh-Hans").replace("TEMP", "en.cleaned")
        for invalid in (
            swapped,
            edited.replace("TIME's Interview.zh-Hans", "Another.zh-Hans"),
            edited.replace(".cut.srt>", ".srt>"),
        ):
            with self.subTest(header=invalid.split("## 封面")[0]), self.assertRaises(SystemExit):
                self.check(invalid)

    def test_original_title_ending_in_cut_requires_a_matching_working_copy(self):
        title = "TIME's Interview_cut"
        for ext in ("mp4", "zh-Hans.srt", "en.cleaned.srt"):
            (self.video / f"{title}.{ext}").write_bytes(b"file")
        original = self.draft.replace("../TIME's Interview.", "../" + title + ".")
        with self.assertRaises(SystemExit):
            self.check(original)
        (self.video / (title + ".en.bilingual.srt")).write_bytes(b"copy")
        self.check(original)
        (self.video / (title + "_burned.mp4")).write_bytes(b"burn")
        self.check(original.replace("_cut.mp4", "_cut_burned.mp4"))

    def test_editorial_hints_only_warn_and_include_attribution_footer(self):
        intro = self.draft.replace("工程师聊起", "从 03:45 开始看。工程师聊起")
        intro = intro.replace("## 置顶评论", "中文翻译与字幕由本频道制作。\n## 置顶评论")
        warnings = StringIO()
        with redirect_stderr(warnings):
            self.check(intro)
        self.assertIn("导看", warnings.getvalue())
        self.assertIn("署名", warnings.getvalue())
        warnings = StringIO()
        with redirect_stderr(warnings):
            self.check(self.chapters(self.draft.replace("工程师聊起", "53 年后，工程师聊起")))
        self.assertEqual(warnings.getvalue(), "")

    def test_final_cannot_use_an_extra_directory(self):
        finished = self.final()
        subdir = self.covers / "定稿"
        subdir.mkdir()
        (self.covers / HOME).rename(subdir / HOME)
        with self.assertRaises(SystemExit):
            self.check(finished.replace(HOME, f"定稿/{HOME}"), "final")

    def test_upload_size_and_actual_encoding(self):
        finished = self.final()
        for size, fmt in (((1280, 720), "JPEG"), ((1920, 1080), "PNG")):
            Image.new("RGB", size).save(self.covers / SPACE, format=fmt)
            with self.subTest(size=size, fmt=fmt), self.assertRaises(SystemExit):
                self.check(finished, "final")

    def test_invalid_chapter_times_and_titles(self):
        for lines in (
            CHAPTERS.replace("00:00:00", "00:00:01").replace("00:00:05", "00:00:10"),
            CHAPTERS.replace("00:00:05", "00:00:04"),
            CHAPTERS.replace("00:00:05", "00:00:60"),
            CHAPTERS.replace("产品演示", "字" * 17),
            "00:00:00 开场",
        ):
            with self.subTest(lines=lines), self.assertRaises(SystemExit):
                self.check(self.chapters(self.draft, lines))

    def test_chapter_file_matches_markdown(self):
        text = self.chapters(self.draft)
        with self.assertRaises(SystemExit):
            self.check(text.replace("产品演示", "不同的章节"))
        with self.assertRaises(SystemExit):
            self.check(text.replace("[章节文件](<章节.txt>)", ""))
