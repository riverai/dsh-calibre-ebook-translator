#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
protocol-lint.py — 协议合规性检查（只读，绝不修改任何文件）

═══ 它回答什么问题 ═══
"AI 有没有遵守自己的协议？"——现有工具各管一摊：
    verify-chunk.py      → 这个块的文件对不对（结构/标点/占位符）
    scan-consistency.py  → 跨块一致吗（术语/标题/数字/…）
    hash-ledger.py       → 过程走样了吗（重生成/链完整/清单落地）
    apply-edits --verify → 清单落地了吗
本脚本**不重复**以上任何一项，只检查"协议要求的动作有没有留下痕迹"：
报告有没有写、裁定表是不是七列、编号有没有跳、三件套块号是否吻合、账本阶段是否齐全。
它不碰内容，只碰痕迹的**有无**与**形状**。

═══ 三级判定（为什么必须分三级）═══
本项目的书跨度很大：oz 37 块有完整 reports + 账本，storyscience 74 块是 4 列裁定表，
statusgame 142 块还是更早的格式，nwtrs / storydeal / how-to-devalue 根本没有 reports.md
——它们是在 reports 机制加入之前翻译的。把"历史遗留"与"当前流程漏了"混为一谈，
lint 会对老书刷屏 FAIL，而真问题会被淹没。所以：

    FAIL  当前书内部自相矛盾 → 流程真的漏了，必须修
          例：reports.md 存在且覆盖大部分块，却独缺某几块；裁定表编号跳号；
              reports 里的块号在 translations 里根本不存在
    WARN  格式不合规，但可能是历史遗留 → 需人工判断
          例：裁定表不是七列；progress 缺某块；memory 缺「待裁定」段
    INFO  整本书缺某机制 → 多半是机制加入前译的，不算错
          例：无 reports.md / 无 hashes.tsv / 无 decisions.log

INFO 永远不计入退出码；WARN 不改退出码但必须人工裁定（与 verify-chunk 同一约定）。

═══ 两个刻意的设计决定 ═══
1. **段落边界按"每一次标题出现"切，不按"每块首次出现"切。**
   reports.md 里同一块可能出现两次（如 `## Chunk 015` 与之后的
   `## Chunk 015（补记：审校逐条裁定）`）。若只记首次出现，后一个补记段的表格会被
   错误归到"上一个标题"的名下——实测 storyscience chunk-016 因此被误报"缺号 19-22"，
   而那些行其实属于 chunk-015 的补记表。
2. **列数警告聚合。** 一本老书有 142 个 4 列表，逐条 WARN 会淹没真问题；
   聚合为"多少个表、各几列、涉及哪些块"，细节留给 --format detail。

═══ 不检查什么（避免重复）═══
    · 占位符未回填      → scan-consistency --pending（P）
    · 账本链完整        → hash-ledger verify（I5）
    · 清单条目未落地    → apply-edits --verify / 账本 I6
    · 术语/标题/数字漂移 → scan-consistency（A–M）
本脚本只碰"痕迹有没有、形状对不对"，不碰"内容对不对"。

═══ 用法 ═══
    python protocol-lint.py -s <slug>                    # 全书
    python protocol-lint.py -s <slug> -c 12              # 只看某块
    python protocol-lint.py -s <slug> --format detail    # 展开聚合项

退出码：0 = 无 FAIL；1 = 有 FAIL；2 = 参数/目录错误。
"""

import argparse
import re
import sys
from pathlib import Path

CHUNK_RE = re.compile(r"^## Chunk (\d{3})")
# 裁定表识别：**第 2 列必须是「目标」**（`| # | 目标… |`）。
# 报告段里常混有别的表，而它们的"目标"字样可能出现在第 3 列：
#   · 「回改」表  `| # | 块:行 | 目标（不符处） | 结果 | 原因 |`
#   · 「硬规则」表 `| # | 规则 | 触发 |`
# 早先版本用 `^\|\s*#\s*\|` 匹配过宽，把这些表也当裁定表，
# 于是两套编号序列混算，实测 storyscience chunk-014/035/041 误报"重复号"。
# 现在要求第 2 列以「目标」开头，才算裁定表。
TABLE_HDR_RE = re.compile(r"^\|\s*#\s*\|\s*目标")
ROW_NUM_RE = re.compile(r"^\|\s*(\d+)\s*\|")
# 合并行：`| 19–27 | 其余采纳项 | … |` 表示"第 19 到 27 条合并成一行"。
# 这是裁定表里合法的表述方式（协议允许把同类项合并），绝不能当成"缺号 20–27"。
# 分隔符覆盖 en-dash / em-dash / 波浪号 / 半角连字符。
ROW_RANGE_RE = re.compile(r"^\|\s*(\d+)\s*[–—~～\-]\s*(\d+)\s*\|")

# reports 只覆盖一部分块时，多半是中途启用机制，不该按"流程漏了"论处。
# 低于此比例才算 FAIL（真正的缺口），高于则降为 WARN 并说明原因。
COVERAGE_FAIL_RATIO = 0.25

# 记录非 UTF-8 文件，供 main 统一告知（不静默跳过）
READ_NOTES = []


def read_lines(p: Path):
    """读文件为行列表；不存在返回 None。

    编码容错：books/ 下偶有非 UTF-8 文件（历史导出物、其它工具的中间产物）。
    lint 绝不能因为一个无关文件的编码问题而崩溃——那会让整本书的检查都跑不了。
    先按 UTF-8 读；失败则试 GBK（老环境常见）；仍失败则记入 READ_NOTES 并返回 None，
    由调用方按"缺失"处理，main 会把这件事报出来而不是悄悄吞掉。
    """
    if not p.is_file():
        return None
    try:
        return p.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError:
        pass
    try:
        lines = p.read_text(encoding="gbk").splitlines()
        READ_NOTES.append((p.name, "按 GBK 读取（非 UTF-8）"))
        return lines
    except Exception:
        READ_NOTES.append((p.name, "无法解码，相关检查已跳过"))
        return None


def all_sections(lines):
    """[(块号, 起始行索引)]，**每一次标题出现都算**（同一块可能有补记段）。"""
    out = []
    for i, line in enumerate(lines):
        m = CHUNK_RE.match(line.strip())
        if m:
            out.append((m.group(1), i))
    return out


# ── A. 报告结构 ────────────────────────────────────────────

def check_reports(d: Path, final_chunks, only_chunk, detail):
    """报告：段落覆盖 / 裁定表七列 / 编号连续。"""
    fails, warns, infos = [], [], []
    lines = read_lines(d / "reports.md")
    if lines is None:
        infos.append("无 reports.md —— 若本书在 reports 机制加入前翻译，属正常；"
                     "若在之后，说明报告从未归档")
        return fails, warns, infos

    secs = all_sections(lines)
    if not secs:
        warns.append("reports.md 存在但没有任何 '## Chunk NNN' 段落")
        return fails, warns, infos

    present = {c for c, _ in secs}

    # A1 每块是否都有报告段落
    missing = sorted(c for c in final_chunks if c not in present)
    if missing:
        ratio = len(missing) / max(len(final_chunks), 1)
        head = ", ".join(missing[:12]) + (" …" if len(missing) > 12 else "")
        if ratio > COVERAGE_FAIL_RATIO:
            warns.append(
                f"reports.md 只覆盖 {len(final_chunks) - len(missing)}/{len(final_chunks)} 块"
                f"（缺 {len(missing)} 块：{head}）——覆盖比例 {1 - ratio:.0%}，"
                f"多半是中途才启用 reports 机制；若是漏写，须补齐")
        else:
            fails.append(
                f"reports.md 缺 {len(missing)} 块的报告段落：{head}"
                f"（已覆盖 {len(final_chunks) - len(missing)}/{len(final_chunks)} 块，"
                f"这种零星缺口是流程漏写）")

    # A2/A3 逐段看裁定表
    starts = [s for _, s in secs]
    col_bad, no_table = {}, []
    for c, s in secs:
        if only_chunk and c != only_chunk:
            continue
        e = min((x for x in starts if x > s), default=len(lines))
        body = lines[s:e]
        hdrs = [i for i, l in enumerate(body) if TABLE_HDR_RE.match(l.strip())]
        if not hdrs:
            no_table.append(c)
            continue
        for hi in hdrs:
            ncol = len(body[hi].split("|")) - 2
            if ncol != 7:
                col_bad.setdefault(ncol, []).append(c)
            # 表的范围：从表头起，直到**第一行非表格行**为止。
            # 不能用"下一个裁定表头"作边界——裁定表后面常紧跟「回改」表
            # （如 storyscience chunk-014 的 `| # | 块:行 | 目标（不符处） |`），
            # 它不是裁定表，却会被扫进来让两套编号混算。
            end = hi + 1
            while end < len(body) and body[end].strip().startswith("|"):
                end += 1
            nums = []
            for l in body[hi + 1:end]:
                row = l.strip()
                mr = ROW_RANGE_RE.match(row)
                if mr:
                    # 合并行展开为区间内的每一个号
                    nums.extend(range(int(mr.group(1)), int(mr.group(2)) + 1))
                    continue
                m = ROW_NUM_RE.match(row)
                if m:
                    nums.append(int(m.group(1)))
            if nums:
                expect = list(range(1, max(nums) + 1))
                if nums != expect:
                    gap = [x for x in expect if x not in nums]
                    dup = sorted({x for x in nums if nums.count(x) > 1})
                    parts = []
                    if gap:
                        parts.append(f"缺号 {gap[:6]}")
                    if dup:
                        parts.append(f"重复号 {dup[:6]}")
                    if not parts:
                        parts.append("顺序错乱")
                    fails.append(f"reports.md chunk-{c} 裁定表编号不连续：{'；'.join(parts)}")

    if col_bad:
        total = sum(len(v) for v in col_bad.values())
        dist = "、".join(f"{k}列×{len(v)}" for k, v in sorted(col_bad.items()))
        chunks_hit = sorted({c for v in col_bad.values() for c in v})
        warns.append(
            f"{total} 个裁定表不是七列（{dist}）——协议要求七列："
            f"# / 目标(含行号) / 原文 / 原始译文 / 审校文 / 结果 / 理由。"
            f"涉及 {len(chunks_hit)} 块：{', '.join(chunks_hit[:10])}"
            + (" …" if len(chunks_hit) > 10 else ""))
        if detail:
            for k, v in sorted(col_bad.items()):
                warns.append(f"  · {k} 列：{', '.join(sorted(set(v))[:25])}"
                             + (" …" if len(set(v)) > 25 else ""))

    if no_table:
        uniq = sorted(set(no_table))
        warns.append(f"{len(uniq)} 块的报告段没有裁定表（无 '| # | …' 表头）："
                     f"{', '.join(uniq[:10])}" + (" …" if len(uniq) > 10 else ""))

    return fails, warns, infos


# ── B. 进度与记忆 ──────────────────────────────────────────

def check_progress(d: Path, final_chunks):
    fails, warns, infos = [], [], []
    lines = read_lines(d / "progress.md")
    if lines is None:
        infos.append("无 progress.md —— 进度从未记录")
        return fails, warns, infos
    present = {c for c, _ in all_sections(lines)}
    missing = sorted(c for c in final_chunks if c not in present)
    if missing:
        warns.append(f"progress.md 缺 {len(missing)} 块：{', '.join(missing[:12])}"
                     + (" …" if len(missing) > 12 else ""))
    return fails, warns, infos


def check_memory(d: Path):
    fails, warns, infos = [], [], []
    lines = read_lines(d / "memory.md")
    if lines is None:
        warns.append("无 memory.md —— 记忆胶囊从未建立")
        return fails, warns, infos
    heads = [l.strip() for l in lines if l.startswith("## ")]

    # 标题粘连（oz 实测 15 处）：`## Chunk NNN` 粘在上一段行尾，
    # 原因是追加时没在开头加换行。内容没丢（append-only 完好），但机器解析
    # 受损——**本 lint 自己就按 `^## Chunk` 匹配，粘连的块会被漏掉**，于是
    # "progress 缺块"这类告警可能出现误判。必须显式报出来。
    #
    # 只匹配**行首**的粘连：`### Chunk 000`（statusgame 的三级标题，粘在行尾）
    # 是该书自己的层级写法，不算缺陷；真正要抓的是"标题标记不在行首"，
    # 所以判据是「行内出现 `## Chunk` 且行首不是 `#`」。
    glued = [(i + 1, l) for i, l in enumerate(lines)
             if re.search(r"##\s*Chunk \d{3}", l) and not l.lstrip().startswith("#")]
    if glued:
        nums = sorted({m.group(1) for _, l in glued
                       if (m := re.search(r"##\s*Chunk (\d{3})", l))})
        warns.append(
            f"memory.md 有 {len(glued)} 处标题粘连（`## Chunk NNN` 粘在上一段行尾，"
            f"追加时漏了开头换行）：涉及 {len(nums)} 块 {', '.join(nums[:10])}"
            + (" …" if len(nums) > 10 else "")
            + "。内容未丢，但机器解析会漏掉这些块——包括本 lint 自己的段落统计")

    # 协议要求长期存在的段（允许各书用同义写法）
    required = {
        "用户指令": ("用户指令",),
        "回改": ("回改",),
        "待裁定": ("待裁定",),
    }
    for label, names in required.items():
        if not any(any(n in h for n in names) for h in heads):
            warns.append(f"memory.md 没有「## {label}」段"
                         + ("（未裁定事项无处登记）" if label == "待裁定" else ""))
    return fails, warns, infos


# ── C. 账本阶段 ────────────────────────────────────────────

def check_ledger(d: Path, final_chunks):
    fails, warns, infos = [], [], []
    lines = read_lines(d / "hashes.tsv")
    if lines is None:
        infos.append("无 hashes.tsv —— 过程审计未启用（机制加入前翻译的书记此为正常）")
        return fails, warns, infos
    rows = [l.split("\t") for l in lines[1:] if l.strip()]
    if not rows:
        warns.append("hashes.tsv 存在但没有数据行")
        return fails, warns, infos

    # 旧 11 列与新 12 列都兼容：stage 恒在第 3 列；note 位置随列数变化，靠"含 baseline"判断
    by = {}
    for r in rows:
        if len(r) < 3:
            continue
        by.setdefault(r[1], set()).add(r[2])

    missing_stage = []
    for c in final_chunks:
        st = by.get(c)
        if st is None:
            missing_stage.append((c, "无任何快照"))
        elif not {"draft", "review", "final"} <= st:
            missing_stage.append((c, "缺 " + ",".join(sorted({"draft", "review", "final"} - st))))
    if missing_stage:
        items = [f"{c}({why})" for c, why in missing_stage[:10]]
        warns.append(f"账本缺阶段快照 {len(missing_stage)} 块：{', '.join(items)}"
                     + (" …" if len(missing_stage) > 10 else ""))

    base_only = []
    for c in sorted(by):
        c_rows = [r for r in rows if len(r) > 1 and r[1] == c]
        # note 列的位置随账本格式变化：11 列旧格式（oz）note 在 r[8]，
        # 12 列新格式（含 findings_sha256）note 在 r[9]。
        # 早先写成 `r[8] if len(r) > 8 else r[9]` —— len(r) > 8 在两种格式下恒成立，
        # 于是永远走 r[8]：11 列碰巧正确，12 列取到的是 findings_sha256 而不是 note，
        # baseline 检测在新账本上静默失效。必须按列数判断，两种格式都对。
        notes = [r[9] if len(r) >= 12 else (r[8] if len(r) > 8 else "")
                 for r in c_rows]
        if c_rows and all("baseline" in n for n in notes):
            base_only.append(c)
    if base_only:
        infos.append(f"{len(base_only)} 块只有事后基线（I2 无防护力）：{', '.join(base_only[:10])}"
                     + (" …" if len(base_only) > 10 else ""))
    return fails, warns, infos


# ── D. 交叉一致 ────────────────────────────────────────────

def check_cross(d: Path, final_chunks):
    """reports / progress 里出现的块号，是否都在 translations 里真实存在。"""
    fails, warns, infos = [], [], []
    for name in ("reports.md", "progress.md"):
        lines = read_lines(d / name)
        if lines is None:
            continue
        ghost = sorted({c for c, _ in all_sections(lines) if c not in final_chunks})
        if ghost:
            fails.append(f"{name} 提到 {len(ghost)} 个不存在的块"
                         f"（translations/ 里没有）：{', '.join(ghost[:10])}"
                         + (" …" if len(ghost) > 10 else ""))
    return fails, warns, infos


# ── E. decisions.log ───────────────────────────────────────

def check_decisions(d: Path):
    """decisions.log：只检查存在与格式，不判断内容是否合理。"""
    fails, warns, infos = [], [], []
    lines = read_lines(d / "decisions.log")
    if lines is None:
        infos.append("无 decisions.log —— 「决定不做」的判断无处留痕"
                     "（N 候选为何不登记、审校为何驳回、重出草稿理由）")
        return fails, warns, infos
    bad, n = 0, 0
    for i, l in enumerate(lines, 1):
        s = l.strip()
        if not s or s.startswith("#"):
            continue
        n += 1
        if s.count("|") < 4:
            bad += 1
            if bad <= 3:
                warns.append(f"decisions.log 第 {i} 行字段不足 5 个"
                             f"（DATE | chunk | 类型 | 决定 | 理由）")
    if n == 0:
        warns.append("decisions.log 存在但没有记录")
    return fails, warns, infos


def _merge(*triples):
    """把多组 (fails, warns, infos) 合成一组。"""
    f, w, i = [], [], []
    for a, b, c in triples:
        f += a
        w += b
        i += c
    return f, w, i


# ── 主流程 ────────────────────────────────────────────────

def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="协议合规性检查（只读）")
    ap.add_argument("-s", "--slug", required=True, help="书目 slug")
    ap.add_argument("-r", "--root", default=None, help="工作区根目录")
    ap.add_argument("-c", "--chunk", default=None, help="只看某块（3 位块号）")
    ap.add_argument("--format", choices=["summary", "detail"], default="summary")
    args = ap.parse_args()

    root = Path(args.root) if args.root else Path(__file__).resolve().parent
    d = root / "books" / args.slug
    if not d.is_dir():
        print(f"错误: 书目目录不存在: {d}")
        return 2

    tdir = d / "translations"
    if not tdir.is_dir():
        print(f"错误: 没有 translations/ 目录: {tdir}")
        return 2
    final_chunks = {p.stem.split("-")[1] for p in tdir.glob("chunk-*.txt")
                    if p.stem.split("-")[1].isdigit()}
    if not final_chunks:
        print("错误: translations/ 下没有 chunk-NNN.txt")
        return 2
    only = args.chunk.zfill(3) if args.chunk else None
    detail = args.format == "detail"

    print(f"===== 协议合规检查 ｜ {args.slug} ｜ 成品 {len(final_chunks)} 块 =====")
    print("（只读；不重复 verify-chunk / scan-consistency / hash-ledger 的检查）\n")

    groups = [
        ("A 报告结构（段落 / 七列 / 编号连续）",
         lambda: check_reports(d, final_chunks, only, detail)),
        ("B 进度与记忆",
         lambda: _merge(check_progress(d, final_chunks), check_memory(d))),
        ("C 账本阶段", lambda: check_ledger(d, final_chunks)),
        ("D 交叉一致（块号是否真实存在）", lambda: check_cross(d, final_chunks)),
        ("E decisions.log", lambda: check_decisions(d)),
    ]

    total_f = total_w = total_i = 0
    for title, fn in groups:
        fails, warns, infos = fn()
        print(f"【{title}】")
        if not fails and not warns and not infos:
            print("  ✓ 无问题")
        for f in fails:
            print(f"  FAIL {f}")
        for w in warns:
            print(f"  WARN {w}")
        for i in infos:
            print(f"  INFO {i}")
        total_f += len(fails)
        total_w += len(warns)
        total_i += len(infos)
        print("")

    if READ_NOTES:
        print("【读取备注】")
        for name, note in READ_NOTES:
            print(f"  NOTE {name}: {note}")
        print("")

    print("=" * 62)
    print(f"汇总：FAIL {total_f}，WARN {total_w}，INFO {total_i}")
    print("FAIL = 当前书内部自相矛盾，流程真漏了，必须修。")
    print("WARN = 格式不合规，可能是历史遗留，须人工裁定（与 verify-chunk 同一约定）。")
    print("INFO = 整本书缺某机制，多半是机制加入前译的，不算错。")
    print("=" * 62)
    return 1 if total_f else 0


if __name__ == "__main__":
    sys.exit(main())
