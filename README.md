# bilibili-post

**中文**

给搬运到 B 站的视频写投稿信息：标题、标签、简介、封面文案、分区、创作声明、置顶评论，外加一份合规自查。发布一段时间后还能复盘哪种标题真有效。

接在 [bilingual-sub](../bilingual-sub) 后面用：它把视频、封面、双语字幕下到一个文件夹，这个 skill 拿那个文件夹写投稿包。

从相邻的字幕目录一次生成素材和投稿简报（Git Bash）

```bash
../bilingual-sub/bilingual_sub.sh "<URL>" --engine deepseek --post
```

`--post` 会在视频做好后自动生成 `bili/brief.md`，接着让模型按本 skill 的 SKILL.md 写标题、标签、简介。

## 用法

在对话里说「这条视频发 B 站，起个标题」，或者直接：

```bash
python -X utf8 scripts/bili_brief.py "<视频文件夹>"
# 剪后须明确选择剪辑版和已平移的双语工作稿
python -X utf8 scripts/bili_brief.py "<视频文件夹>/<标题>_cut.mp4" --cut
```

脚本产出 `bili/brief.md`（元数据、章节、人物、候选钩子段）和 `bili/transcript.txt`（全文双语字幕）。再按 [投稿流程](SKILL.md) 读取本地 `profile/账号定位.md` 和 `references/优秀投稿样本.md`，生成 `bili/投稿包.md`。首次使用可复制[账号模板](profile/账号定位.example.md)和[样本模板](references/优秀投稿样本.example.md)，去掉文件名中的 `.example`。续做时先读用户当前的稿件，保留已做的编辑。

## 为什么不直接问 AI 写标题

因为直接问会得到一堆看起来像样的空话。这里多做了三件事：

- **先读片再写**：从双语字幕里合并出完整语段，挑出带数字、反常识、冲突的段落当原料，不是对着标题瞎猜。
- **合规自查**：极限词、标题党词、站外引流、转载声明，投稿前过一遍，避免限流。
- **发布后复盘**：`发布记录.csv` 攒数据，`bili_review.py` 出中位数对比，结论保存在本机 `profile/本号实测.md`。

## 封面

01–04 使用 16:10 账号版式。05 保持原构图与原比例，原图无标题时用 `--use-original`。完整操作见[封面制作](references/covers.md)。

```bash
python scripts/bili_cover.py "<视频文件夹>" \
  --number 1 --hooks "它被低估了|不是爽剧" --label "《足球教练》"
```

左侧（或 `--panel` 指定的一侧）压一块深色面板，盖掉原外文标题，换上中文钩子。默认左侧；原文字在底部就用 `--panel bottom`。出图在 `bili/封面/`。

## 两阶段验收

同一视频的五张候选、五版对比图及用户选定后的两张上传图都直接放在 `bili/封面/`。按 [投稿流程](SKILL.md) 写栏目。简介只讲本期内容和出处，章节单列，核查过程留在内部。

```bash
# 01–05 齐备后生成五版封面对比.jpg。写好投稿包后验收
python scripts/bili_cover.py "<视频文件夹>" --make-preview
python scripts/bili_cover.py "<视频文件夹>" --check-package --stage candidate

# 仅在用户选定后执行。下例选中 03，输出首页推荐和个人空间两张图
python scripts/bili_cover.py "<视频文件夹>" --finalize 3
# 看过两张图并更新现稿封面区后核验
python scripts/bili_cover.py "<视频文件夹>" --check-package --stage final
```

验收只读。省略阶段时会根据已选记录或上传图识别阶段。历史稿可能使用旧栏目或尺寸，检查不会迁移文件。修改流程后在本目录运行 `python -m unittest discover -s tests -v`，测试在临时目录中生成素材。

## 复盘

```bash
python scripts/bili_review.py
```

读 `profile/发布记录.csv`，产出 `profile/复盘-<月份>.md`。首次使用时复制[空白表头](profile/发布记录.example.csv)到 `profile/发布记录.csv`，不要覆盖已有数据。

## 文件

```
bilibili-post/
├── SKILL.md                        主流程
├── scripts/
│   ├── bili_brief.py               视频文件夹 → 简报
│   ├── bili_cover.py               封面候选、对比图与分阶段验收
│   └── bili_review.py              发布记录 → 复盘报告
├── references/
│   ├── platform-rules.md           字段上限、转载规则、标题红线
│   ├── covers.md                   五版候选、两比例定稿与检查
│   ├── 优秀投稿样本.example.md       样本模板
│   └── title-patterns.md           六类钩子、句式库、本号实测
└── profile/
    ├── 账号定位.example.md          复制成 账号定位.md 再填
    └── 发布记录.example.csv         空白表头
```

## 依赖

Python 3.9+。简报和复盘使用标准库，剪后用 ffprobe 读取时长，无法读取时会注明估算依据。制作封面和验收需要支持 JPEG comment 的 Pillow（本机用 12.3.0），原图替字还需要 NumPy 和 OpenCV。视频、字幕和原图由 bilingual-sub 准备。

## 注意

- 搬运的稿件在 B 站必须选「转载」并填来源；自行翻译加字幕**不算自制**。
- 不编造授权、来源和数据。
- 平台字段上限会变，以投稿页当场提示为准。
- 账号档案、发布记录、认可样本、复盘数据、缓存和投稿包只保存在本机。迁移到其他机器时需单独带上这些资料。不要把数据填到 `.example` 模板里。

## 持续集成

面向 main 的拉取请求、推送到 main 和手动运行都会触发 [CI](.github/workflows/ci.yml)。它检查公开文件范围、说明中的脚本参数、Python 语法和离线测试。测试用临时目录里的模拟数据，不访问真实账号或素材库。提交前在本地运行 `python -X utf8 -m unittest discover -s tests -v`，推送前检查所有新增提交，不能只看最后一次修改。

## License

[MIT](LICENSE)。本许可只针对代码和文档，不涉及你搬运的视频内容。
