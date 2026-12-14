"""在临时目录从候选排到定稿。"""

import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from scripts import bili_cover as cover


class CoverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video = Path(tmp.name) / "Interview 访谈"
        self.video.mkdir()
        self.out = self.video / "bili" / "封面"
        self.src = self.video / "访谈.jpg"
        img = Image.new("RGB", (640, 360), "navy")
        draw = ImageDraw.Draw(img)
        draw.ellipse((440, 30, 600, 190), fill="orange")
        img.save(self.src)

    def cli(self, *args):
        argv = ["bili_cover.py", str(self.video), *args]
        with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
            cover.main()

    def test_original_png_is_converted_without_cropping(self):
        self.src.unlink()
        Image.new("RGB", (720, 480), "teal").save(self.src.with_suffix(".png"))
        self.cli("--use-original")
        cover.check_jpeg(self.out / "05-原封面.jpg", (720, 480))

    def test_number_collision_aborts_before_batch_write(self):
        self.out.mkdir(parents=True)
        saved = self.out / "02-用户版.jpg"
        saved.write_bytes(self.src.read_bytes())
        with self.assertRaisesRegex(SystemExit, "同号"):
            self.cli("--number", "1", "--hooks", "第一版|第二版")
        self.assertEqual(list(self.out.iterdir()), [saved])
        self.assertEqual(saved.read_bytes(), self.src.read_bytes())

    def test_selection_drives_two_sizes_without_changing_candidates(self):
        self.cli("--number", "1", "--hooks", "一笔订单|两条路线|成本谁付|芯片账本",
                 "--label", "工程师访谈", "--panel", "left")
        self.cli("--use-original")
        self.cli("--make-preview")
        drafts = cover.candidate_files(self.out)
        self.assertEqual(drafts[-1].read_bytes(), self.src.read_bytes())
        before = {p: p.read_bytes() for p in self.out.iterdir()}
        self.assertEqual(len(before), 6)
        self.cli("--finalize", "3")
        for name, size in cover.UPLOAD_SIZES.items():
            self.assertEqual(cover.check_jpeg(self.out / name, size), cover.final_marker(drafts[2]))
            with Image.open(self.out / name) as img:
                # 渐变从成片顶边开始，说明对每个比例重排了底图和文字。
                self.assertLess(max(abs(x - y) for x, y in zip(img.getpixel((10, 10)), cover.PANEL_COLOR)), 4)
        links = lambda p: f"[图](<封面/{p.name}>)"
        section = ("已选 [03 版](<封面/" + drafts[2].name + ">)\n" +
                   "\n".join(links(self.out / n) for n in cover.UPLOAD_SIZES) + "\n" +
                   links(self.out / cover.PREVIEW) + "\n" + "\n".join(map(links, drafts)))
        self.assertEqual(cover.check_covers(section, self.out, "final"), "final")
        self.cli("--finalize", "5")
        with self.assertRaisesRegex(SystemExit, "与已选"):
            cover.check_covers(section, self.out, "final")
        for name, size in cover.UPLOAD_SIZES.items():
            self.assertEqual(cover.check_jpeg(self.out / name, size), cover.final_marker(drafts[-1]))
        self.assertEqual({p: p.read_bytes() for p in before}, before)
