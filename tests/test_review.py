"""复盘只读临时 CSV，报告也写入临时目录。"""

import csv
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import bili_review


class ReviewTests(unittest.TestCase):
    def report(self, rows, *options):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "记录.csv"
            out = Path(tmp) / "报告.md"
            with source.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["日期", "标题", "题材", "播放", "点赞", "投币", "收藏", "评论"])
                writer.writerows(rows)
            before = source.read_bytes()
            argv = ["bili_review.py", "--csv", str(source), "--out", str(out), *options]
            with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                bili_review.main()
            self.assertEqual(source.read_bytes(), before)
            return out.read_text(encoding="utf-8")

    def test_missing_fields_do_not_mask_other_metrics_or_zeroes(self):
        report = self.report([
            ("2026-12-01", "第一期", "科技", 100, 0, 0, 0, 0),
            ("2026-12-02", "第二期", "科技", 100, 5, 3, 2, ""),
            ("2026-12-03", "怎么做？", "商业", 200, 20, "", 10, 8),
            ("2026-12-04", "访谈", "商业", 400, "待核", 10, 20, "-"),
            ("2026-12-05", "没有播放", "科技", 0, 0, 0, 0, 0),
            ("2026-12-06", "未知播放", "科技", "", 0, 0, 0, 0),
        ])
        self.assertIn("| 播放 | 4 | 150 | 400《访谈》 |", report)
        self.assertIn("| 三连率 | 2 | 5.0% | 10.0% |", report)
        self.assertIn("| 评论率 | 2 | 2.0% | 4.0% |", report)
        self.assertIn("| 科技 | 2 | 100 | 2 | 5.0% |", report)
        self.assertIn("| 商业 | 2 | 300 | 0 | - |", report)
        self.assertIn("| 含问号 | 1 | 200 | 0 | - |", report)
        self.assertIn("| 400 | - | 访谈 |", report)
        self.assertIn("| 100 | 0.0% | 第一期 |", report)

    def test_all_rates_missing_and_date_filter(self):
        report = self.report([
            ("2026-11-30", "早期", "科技", 100, 1, 0, 0, 1),
            ("2026-12-01", "发布会", "科技", "1.2万", "", "", "", ""),
        ], "--since", "2026-12-01")
        self.assertIn("| 播放 | 1 | 12,000 | 12,000《发布会》 |", report)
        self.assertIn("| 三连率 | 0 | - | - |", report)
        self.assertIn("| 评论率 | 0 | - | - |", report)

    def test_small_sample_threshold_applies_after_filtering(self):
        rows = [(f"2026-12-{i:02}", f"访谈 {i}", "商业", 100, 1, 0, 0, 0) for i in range(1, 11)]
        nine = self.report(rows, "--since", "2026-12-02")
        self.assertIn("只有 9 条记录，少于 10 条", nine)
        ten = self.report(rows)
        self.assertIn("| 三连率 | 10 | 1.0% | 1.0% |", ten)
        self.assertNotIn("只有 10 条记录", ten)
        for report in (nine, ten):
            self.assertNotIn("优先用高分组", report)
