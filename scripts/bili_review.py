#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""比较本账号不同标题的播放量和互动率。

用法:
    python bili_review.py                       # 读 profile/发布记录.csv
    python bili_review.py --csv 别的.csv
    python bili_review.py --since 2026-09-01

产出: profile/复盘-<最新一条的月份>.md，同时打印到终端。
按指标显示可用样本数，少于 10 条时只列观察线索。
"""

import argparse
import csv
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

COLUMNS = ["日期", "标题", "题材", "钩子", "分区", "时长分钟",
           "播放", "点赞", "投币", "收藏", "评论", "粉丝增量"]


def num(value):
    """解析非负计数，缺项和无法识别的值不参与统计。"""
    if value is None:
        return None
    text = re.sub(r"[,\s，]", "", str(value))
    m = re.match(r"^(\d+(?:\.\d+)?)(万|w|W)?$", text)
    if not m:
        return None
    val = float(m.group(1))
    return val * 10000 if m.group(2) else val


def pct(rate):
    return f"{rate:.1%}" if rate is not None else "-"


def bucket(length):
    if length < 15:
        return "①<15字"
    if length <= 24:
        return "②15-24字"
    if length <= 34:
        return "③25-34字"
    return "④35字+"


def signals(title):
    out = []
    if re.search(r"\d", title):
        out.append("含数字")
    if "？" in title or "?" in title:
        out.append("含问号")
    if re.search(r"《.*?》", title):
        out.append("含作品名")
    if re.search(r"[你咱]", title):
        out.append("含你/咱")
    if any(w in title for w in ("为什么", "怎么", "如何")):
        out.append("疑问词")
    if any(w in title for w in ("其实", "根本", "真相", "骗", "错了", "代价")):
        out.append("反常识词")
    return out or ["无特征"]


def load(path):
    if not path.exists():
        sys.exit(f"找不到发布记录: {path}\n请按 profile/发布记录.example.csv 的表头新建本地记录。")
    text = path.read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    clean = []
    for r in rows:
        title = (r.get("标题") or "").strip()
        if not title:
            continue
        r = {k: (r.get(k) or "").strip() for k in COLUMNS}
        play = num(r["播放"])
        if not play:
            continue
        r["_play"] = play
        r["_like"] = num(r["点赞"])
        r["_coin"] = num(r["投币"])
        r["_fav"] = num(r["收藏"])
        r["_cmt"] = num(r["评论"])
        counts = (r["_like"], r["_coin"], r["_fav"])
        r["_triple"] = sum(counts) / play if None not in counts else None
        r["_cmt_rate"] = r["_cmt"] / play if r["_cmt"] is not None else None
        r["_signals"] = signals(title)
        clean.append(r)
    return clean


def stats(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    if not values:
        return 0, None, None
    return len(values), statistics.median(values), max(values)


def table(rows, group_key, label):
    groups = defaultdict(list)
    for r in rows:
        groups[group_key(r)].append(r)
    return group_table(groups, label)


def group_table(groups, label, heading="分组"):
    if len(groups) < 2:
        return []
    lines = [f"### 按{label}", "", f"| {heading} | 播放样本 | 播放中位数 | 三连率样本 | 三连率中位数 |",
             "|---|---|---|---|---|"]
    summaries = []
    for name, rs in groups.items():
        count, triple, _ = stats(rs, "_triple")
        play = statistics.median(r["_play"] for r in rs)
        line = f"| {name} | {len(rs)} | {play:,.0f} | {count} | {pct(triple)} |"
        summaries.append((triple if triple is not None else -1, line))
    lines.extend(line for _, line in sorted(summaries, key=lambda item: item[0], reverse=True))
    lines.append("")
    return lines


def main():
    here = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="B 站发布记录复盘")
    ap.add_argument("--csv", default=str(here / "profile" / "发布记录.csv"))
    ap.add_argument("--since", help="只看这个日期之后的记录，如 2026-09-01")
    ap.add_argument("--out", help="报告输出路径，默认 profile/复盘-<月份>.md")
    args = ap.parse_args()

    rows = load(Path(args.csv))
    if args.since:
        rows = [r for r in rows if r["日期"] >= args.since]
    if not rows:
        sys.exit("没有可分析的记录，需有标题且播放量大于 0。")

    rows.sort(key=lambda r: r["日期"])
    months = sorted({r["日期"][:7] for r in rows if len(r["日期"]) >= 7})
    out = Path(args.out) if args.out else here / "profile" / f"复盘-{months[-1] if months else '全部'}.md"

    lines = [f"# 投稿复盘（{len(rows)} 条，截至 {rows[-1]['日期'] or '未知日期'}）", ""]
    lines += ["| 指标 | 可用样本 | 中位数 | 最好的一条 |", "|---|---|---|---|"]
    best = max(rows, key=lambda r: r["_play"])
    play = statistics.median(r["_play"] for r in rows)
    lines.append(f"| 播放 | {len(rows)} | {play:,.0f} | {best['_play']:,.0f}《{best['标题']}》 |")
    for label, key in (("三连率", "_triple"), ("评论率", "_cmt_rate")):
        count, median, highest = stats(rows, key)
        lines.append(f"| {label} | {count} | {pct(median)} | {pct(highest)} |")
    lines += [
        "",
        "每条视频的三连率 =（点赞 + 投币 + 收藏）/ 播放，评论率 = 评论 / 播放。",
        "只统计有标题且播放量大于 0 的视频。计算某项比率所需的数据缺失或无效时，只跳过该项。互动数为 0 时照常统计，缺失值显示为 -。",
        "",
    ]

    lines += ["## 播放前 5", "", "| 播放 | 三连率 | 标题 | 分区 |", "|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: -r["_play"])[:5]:
        lines.append(f"| {r['_play']:,.0f} | {pct(r['_triple'])} | {r['标题']} | {r['分区']} |")
    lines += ["", "## 播放后 3", "", "| 播放 | 三连率 | 标题 | 分区 |", "|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["_play"])[:3]:
        lines.append(f"| {r['_play']:,.0f} | {pct(r['_triple'])} | {r['标题']} | {r['分区']} |")
    lines.append("")

    lines += table(rows, lambda r: r["题材"] or "未填", "题材")
    lines += table(rows, lambda r: r["钩子"] or "未填", "钩子类型")
    lines += table(rows, lambda r: bucket(len(r["标题"])), "标题字数")
    lines += table(rows, lambda r: r["分区"] or "未填", "分区")

    by_signal = defaultdict(list)
    for r in rows:
        for s in r["_signals"]:
            by_signal[s].append(r)
    lines += group_table(by_signal, "标题特征（一条标题可计入多组）", "特征")

    lines += ["## 怎么读这张表", ""]
    if len(rows) < 10:
        lines.append(f"- 本次只有 {len(rows)} 条记录，少于 10 条，分组差异只作线索。")
    else:
        lines.append("- 先核对各分组和指标的可用样本数。样本少于 10 条时，观察到的差异只作线索。")
    lines += [
        "- 优先比较题材和发布后观察时长相近的视频。分组差异也可能来自内容和推荐曝光，不能据此认定标题带来了变化。",
        "",
        f"数据文件：{Path(args.csv)}",
    ]

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\n已写入 {out}")


if __name__ == "__main__":
    main()
