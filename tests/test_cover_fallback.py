"""候选确认后，原图被替换时不能用同名新图重排。"""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from scripts import bili_cover as cover


class CoverFallbackTest(unittest.TestCase):
    def test_replaced_source_preserves_chosen_candidate_in_both_uploads(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        out = root / "bili" / "封面"
        src = root / "访谈.jpg"
        Image.new("RGB", (640, 360), "navy").save(src)

        def cli(*args):
            with patch.object(sys, "argv", ["bili_cover.py", str(root), *args]), redirect_stdout(StringIO()):
                cover.main()

        cli("--number", "1", "--hooks", "一笔订单|两条路线|成本谁付|芯片账本",
            "--label", "工程师访谈", "--panel", "left")
        cli("--use-original")
        files = cover.candidate_files(out)
        before = [p.read_bytes() for p in files]
        # 同一路径，新内容。应转用第 3 版整图，禁止以新图重排。
        Image.new("RGB", (640, 360), "red").save(src)
        with patch.object(cover, "render", side_effect=AssertionError("误用同名新图")), \
             patch.object(cover, "fit_whole_cover", wraps=cover.fit_whole_cover) as fit:
            cli("--finalize", "3")
        self.assertCountEqual([call.args[1] for call in fit.call_args_list],
                              cover.UPLOAD_SIZES.values())
        with Image.open(files[2]) as selected:
            pixels = selected.convert("RGB").tobytes()
        for call in fit.call_args_list:
            self.assertEqual(call.args[0].tobytes(), pixels)
        for name, size in cover.UPLOAD_SIZES.items():
            self.assertEqual(cover.check_jpeg(out / name, size), cover.final_marker(files[2]))
        self.assertEqual([p.read_bytes() for p in files], before)
