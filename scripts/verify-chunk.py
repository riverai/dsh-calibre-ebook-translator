#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify-chunk.py — 单块译文的结构/标点/格式合规校验（只读，不改任何文件）

比对 源文 / 草稿 / 审校稿 / 成品，输出 PASS/FAIL 清单。
专门为"英文→中文"翻译项目设计（en dash – → 中文破折号 —— 等）。
不包含任何语言判断能力（禁词检测等超出脚本范畴）。

用法（在工作区根目录下运行）：
    # 单块
    python verify-chunk.py -s storyscience -c 16
    python verify-chunk.py -s storyscience -c 16 --diff
    python verify-chunk.py -s storyscience -c 16 \
        -a "史蒂文·斯皮尔伯格,（Steven Spielberg）" -x "斯蒂芬,老姑娘"

    # 批量（扫描所有已译块）
    python verify-chunk.py -s storyscience --all
    python verify-chunk.py -s storyscience --all --diff

参数：
  -s/--slug          书目 slug（books/<slug>/ 下）
  -c/--chunk         块号（0 基，等于 MCP chunk_id）
  -r/--root          工作区根目录；缺省为脚本所在目录
  -a/--assert        逗号分隔的"必须出现"字符串（仅单块模式）
  -x/--assert-absent 逗号分隔的"必须不出现"字符串（仅单块模式）
  --diff             额外列出 草稿→成品 的逐行差异
  --all              批量模式：自动发现并扫描所有已译块

退出码：0 = 全部 PASS；1 = 有 FAIL

检查项（均为纯文本/字节级，无语言判断）：
  结构：行数 / 非空块数 / 逐行空行模式
  标点：en dash 数目 + 逐行位置对应（– → ——）
        引号方向可能颠倒（WARN：”汉“ 模式——可能是连词夹引语，也可能真颠倒）
  占位符：{{...}} 逐 ID 计数与逐行位置（漏一个/多一个/错位一律 FAIL）
  格式：无 ASCII 直引号 / 无全角斜杠 / 无字面 \n / 无 markdown
        无 BOM / 无 tab / 无行尾空格
        引号嵌套（内层须用全角单引号 ‘’）
  对照：草稿→成品改动行数 / 审校稿→成品逐字一致
  断言：应存在 / 应已删除（仅单块模式）

占位符检查为什么是 FAIL 而不是 WARN（2026-12-12）：
  占位符是 Calibre 转换器留下的锚点（图片/链接等不可译对象）。oz chunk-035 L45
  源文 7 个 {{id_...}}、草稿只有 6 个，漏了 {{id_00006}}——靠独立审校才抓出来，
  当时的 verify-chunk 完全没查。漏一个在成书后就是**硬伤**：该图片/链接会丢失
  或错位，而正文读起来完全正常，所以人和审校都极易漏掉。
  它不是文体选择，不存在"合理变体"，所以不需要人工裁定，直接判 FAIL。
  判定是**逐 ID 计数**而非只比总数：漏 {{id_00006}} 的同时某处重复了
  {{id_00000}}，总数恰好相等，只比总数会判 PASS。
  匹配用通用形态 {{...}} 而非写死 {{id_NNNNN}}：六本书普查 171 处全部是 id_ 形态，
  但写死会让转换器换前缀后**静默失效**（不报任何错），而静默失效正是本检查
  要防的那类事故。通用形态在六本书上零误伤。
  不设例外通道：.verify-exceptions 只豁免 en dash，给占位符开例外等于允许
  "这个块可以丢图"，与该文件的语义不符。
  源文与译文都没有占位符时不产生检查项，避免给每块白加一行 PASS 噪音。

WARN 的可见性（重要，防止调用方过滤输出时丢弃）：
  WARN（如"译文多出破折号，需人工裁定"）不改变退出码、不计入 FAIL，
  但会计数到块尾行与批量汇总行（"FAIL Y，WARN Z"）——即使只筛"批量汇总"
  也能看到 WARN 数。WARN>0 时必须逐条人工裁定后放行，不得无视。

已知限制（设计决策，非缺陷）：
  · 不做全角引号的行内配对/闭合检查。实测原因（74 块全量审计）：
    跨行引语的孤立闭引号（合法）、英文括注照录的英文引号（合法）、
    源文异常照录形态（如未闭合引号，已按源文保留）、三层嵌套
    “‘…“…”…’”（合法）——逐行配对模型对以上全部假阳性，故不做。
    方向颠倒检测（”汉“ 模式）以 WARN 级纳入（不是 FAIL）：
    合法假阳性为两段独立引语之间夹连词（如 ”或“ ”和“），真错误为
    同一对引语方向全反（如 ”旅人“ 应为 “旅人”），两者正则不可区分，故 WARN。
  · "无 ASCII 直引号"对英文括注内照录的英文原文双引号存在假阳性风险
    （本批未触发：英文引号已统一转全角或删除）。若未来触发，先确认
    该引号是否属"应保留的英文原文"，再决定例外或改写。
  · 注释页论文题名括注的英文单引号形态（‘…’ vs '…'）不检查——
    两种均属英文照录，体例统一属内容层面决策，超出脚本职责。

已批准例外（外部文件 books/<slug>/.verify-exceptions）：
  文学名句采用通行中译本时，其标点随译本，源文 en dash 可不对应。
  例外按"块号:行号"登记（行号为成品行号，1 基）。
  例外文件格式见下方 load_exceptions() 的注释。
  脚本不硬编码任何例外——每本书自己管理自己的例外，换书不改脚本。
"""

import argparse
import os
import re
import sys
from collections import Counter
from pathlib import Path


# ── 转换器占位符识别 ──────────────────────────────────────
# 匹配 `{{...}}`（内部 ≤40 字符、不含花括号），而不是写死 `{{id_NNNNN}}`。
#
# 为什么不写死 id_：六本书普查 171 处占位符**全部**是 {{id_NNNNN}}，看起来写死
# 也够用——但写死会让未来的新形态**静默漏检**，而"静默漏检"正是本检查要防的
# 那类事故。转换器只要换一个前缀（id_ → ref_ / img_），写死的版本就会全部
# 失效且不报任何错。通用形态的代价只是可能误伤正文里形如 {{x}} 的罕见写法
# （六本书零命中），换来的是不会静默失效。
PH_RE = re.compile(r"\{\{[^{}]{0,40}\}\}")


# ── 音节切分连字符误用识别（2026-12-13 新增）─────────────────
#
# 【真实事故：oz chunk-020 咒语】源文 L13/L17/L21 是
#     “Ep-pe, pep-pe, kak-ke!” / “Hil-lo, hol-lo, hel-lo!” / “Ziz-zy, zuz-zy, zik!”
# 音节间用 ASCII hyphen (U+002D) 切分；草稿译成了
#     “艾普—佩，佩普—佩，卡克—克！”
# 用了 8 个 U+2014（EM DASH）。**verify-chunk 16 项全 PASS、0 FAIL，完全没看见。**
#
# 为什么现有检查看不见：en dash 检查数的是源侧 U+2013 与译侧成对的 U+2014 U+2014。
# 这里源文是 U+002D（根本不参与）、译文是**落单的** U+2014（不成对，也数不到），
# 于是两侧计数都是 0，检查"通过"。这是结构性盲区，不是配置问题。
#
# 【为什么不能简单地"落单 U+2014 一律 FAIL"】
# 六本书实测：译文里落单的 U+2014 有 91 处，绝大多数是**合法**的中文连接号——
#   勇气—儿童小说 / 理想化—贬低—抛弃 / 平衡—扰乱—平衡 / 公元前356—前323年
# 一刀切会误伤 91 处，把真问题淹掉。
#
# 【判据为什么是这样】
# 真正的误用特征是"**音节切分被译成了破折号**"：源文一行里有多个短音节连字符
# （Ep-pe / zuz-zy），且源文该行**没有任何 en/em dash**（排除本身就是破折号的行），
# 而译文该行出现了**同样多个落单** U+2014。三条同时成立才判 FAIL：
#   · 源文该行 ≥2 个短音节连字符（两侧各 1-4 个拉丁字母）
#   · 源文该行无 U+2013 / U+2014（否则那是破折号对应，不是音节切分）
#   · 译文该行落单 U+2014 ≥2 个
# 验证：六本书 0 误伤；把 oz chunk-020 复原成事故现场后 L13/L17/L21 三行全部命中。
#
# 【为什么是 FAIL 而不是 WARN】
# 源文是 U+002D 就该译成 U+002D（或全角 U+FF0D），没有任何合法体例会把音节
# 切分译成破折号——破折号在中文里是插入语/转折标记，读起来完全不是那个意思。
# 不存在"合理变体"，所以不需要人工裁定。
SYL_RE = re.compile(r"\b[A-Za-z]{1,4}-[A-Za-z]{1,4}\b")
ODD_DASH_RE = re.compile(r"\u2014+")


def _fmt_ph(counter: "Counter") -> str:
    """把占位符计数渲染成一行紧凑文本，用于 FAIL 明细。"""
    if not counter:
        return "无"
    return " ".join("%s×%d" % (k, v) for k, v in sorted(counter.items()))


# ── 例外文件读取 ──────────────────────────────────────────
#
# 例外文件路径: books/<slug>/.verify-exceptions
# 每行格式:  块号:行号  原因
#   块号 = 3 位零填充（如 009）
#   行号 = 成品行号（1 基）
#   原因 = 空格后的任意文字（供人工审计）
# 以 # 开头的行为注释，空行忽略。
#
# 语义: 被登记的行**仅**从 en dash 数目/位置检查中豁免；
#       其他检查项（引号/BOM/tab/行尾空格等）仍正常检查。
#
# 登记原则（重要，防止滥用）:
#   · 仅当该行的 en dash 不对应属"已批准的翻译体例"时才登记（如文学名句用通行译本）。
#   · 不得用于掩盖译者真正擅加/遗漏的破折号——那是错误，不是例外。
#   · 每条例外必须有明确的人类可读原因。
#   · 【2026-12-13 新增】必须附**码位实测声明**，格式：
#         src=U+2014:1,U+2013:0,U+002D:0
#     脚本会拿它与源文该行的真实计数逐项比对——**声明与实测不符即 FAIL**。
#
# 【为什么需要这条（oz chunk-027 事故）】
#   chunk-027 草稿 L25 多写了一组"——"（源文只有 1 个 U+2014），当时却在
#   .verify-exceptions 里登记"源文该行 2 个 em dash"，用例外记录把错误盖住了。
#   最后是审校子代理做了事实核验（查源文文件 + MCP get_original 码位）才发现。
#   根因不是"AI 存心造假"，而是**例外登记全凭记忆、没有任何机器核验**：
#   登记那一刻没有强制它去看源文，事后也没有任何检查去复核这条例外。
#   这让验证**永久失效**——一条基于错误事实的例外，会让该行此后永远不再被检查。
#
# 【为什么是 FAIL 而不是 WARN】
#   例外是"关掉某行的检查"的开关，开关本身建立在错误事实上，等于这一行从此
#   裸奔。这与"占位符漏一个"同级——不是文体选择，是事实错误，不需人工裁定。
#
# 【向后兼容】
#   没有 src= 声明的旧例外**不会**被判 FAIL（否则 oz 那 36 条历史例外全部爆炸），
#   而是给一条聚合 WARN 提示补上实测声明。声明一旦写上，就立即受机器核验。
#
# 示例:
#   # chunk-009 L5: 马克思《共产党宣言》开篇
#   009:5  采用中央编译局通行中译本，标点随译本 src=U+2014:0,U+2013:1,U+002D:0
#
# 声明语法的机器可读形式: src=U+2014:<n>,U+2013:<n>,U+002D:<n>（可只写关心的码位）
CLAIM_RE = re.compile(r"src=((?:U\+[0-9A-Fa-f]{4}:\d+)(?:,U\+[0-9A-Fa-f]{4}:\d+)*)")


def parse_claim(reason: str) -> dict:
    """从例外原因里抽出码位声明 {码位整数: 声称计数}；没有声明返回 {}。"""
    m = CLAIM_RE.search(reason)
    if not m:
        return {}
    out = {}
    for item in m.group(1).split(","):
        cp, _, n = item.partition(":")
        try:
            out[int(cp[2:], 16)] = int(n)
        except ValueError:
            continue
    return out


def load_exceptions(book_dir: Path) -> dict[str, str]:
    """读取 books/<slug>/.verify-exceptions，返回 { 'NNN:L': '原因' }。"""
    exc_file = book_dir / ".verify-exceptions"
    if not exc_file.is_file():
        return {}
    result = {}
    for raw in exc_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # 格式: "NNN:L  原因" — 冒号后面第一个空格之前是 key，之后是 reason
        parts = line.split(None, 1)
        key = parts[0]
        reason = parts[1] if len(parts) > 1 else "(无原因)"
        result[key] = reason
    return result


# ── 工具函数 ──────────────────────────────────────────────

def read_lines(p: Path) -> list[str]:
    return p.read_text(encoding="utf-8").splitlines()


def read_bytes(p: Path) -> bytes:
    return p.read_bytes()


# ── 单块校验 ──────────────────────────────────────────────

def verify_chunk(root: Path, slug: str, chunk: int,
                 must: str = "", must_not: str = "",
                 show_diff: bool = False,
                 target: str = "final") -> tuple[int, int, int, int]:
    """
    校验单块，返回 (总项数, FAIL 数, WARN 数, 改动行数)。
    若文件缺失，返回 (-1, 1, 0, -1)。

    target:
      "final"  — 校验 translations/chunk-NNN.txt（成品，默认）
      "review" — 校验 temptranslations/chunk-NNN.review.txt（审校稿）
      "draft"  — 校验 temptranslations/chunk-NNN.txt（草稿）
    """
    d = root / "books" / slug
    # 从外部文件加载例外（每本书自管理，脚本不硬编码）
    all_exc = load_exceptions(d)
    nn = f"{chunk:03d}"
    src = d / "chunks" / f"chunk-{nn}.txt"
    drf = d / "temptranslations" / f"chunk-{nn}.txt"
    rev = d / "temptranslations" / f"chunk-{nn}.review.txt"
    fin = d / "translations" / f"chunk-{nn}.txt"

    # 根据 target 选择被校验文件
    tgt_map = {"final": fin, "review": rev, "draft": drf}
    tgt = tgt_map.get(target, fin)
    tgt_label = {"final": "成品", "review": "审校稿", "draft": "草稿"}.get(target, "成品")

    if not src.is_file() or not tgt.is_file():
        missing = [p for p in (src, tgt) if not p.is_file()]
        print(f"  FATAL chunk-{nn}: 缺少文件 {missing}")
        return -1, 1, 0, -1

    results = []
    warns = []   # WARN 明细（不计 FAIL、不改退出码，但计入尾行汇总）

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    s_lines = read_lines(src)
    f_lines = read_lines(tgt)
    f_raw = read_bytes(tgt)
    s_txt = src.read_text(encoding="utf-8")
    f_txt = tgt.read_text(encoding="utf-8")

    # ── 1) 行数 / 块数 ──
    s_non = sum(1 for x in s_lines if x.strip())
    f_non = sum(1 for x in f_lines if x.strip())
    check(f"行数一致 (src={len(s_lines)} / {tgt_label}={len(f_lines)})",
          len(s_lines) == len(f_lines), "源文与译文行数必须相等")
    check(f"非空块数一致 (src={s_non} / {tgt_label}={f_non})",
          s_non == f_non, "blocks 不等，MCP 界面会黄色高亮")

    # ── 2) 逐行空行模式 ──
    if len(s_lines) == len(f_lines):
        bad = [i + 1 for i, (a, b) in enumerate(zip(s_lines, f_lines))
               if bool(a.strip()) != bool(b.strip())]
        check("逐行空行模式一致", not bad,
              "不一致行: " + ",".join(map(str, bad)) if bad else "OK")

    # ── 3) en dash 检查（分 FAIL 与 WARN 两级）──
    # 逻辑：
    #   · 源文有 en dash 但译文没有 → FAIL（漏译了原文标点，真错）
    #   · 源文没有但译文有"——" → WARN（可能是合理使用，也可能是擅加，需人工裁定）
    #   · 数目恰好一致 → PASS
    #   例外行（KNOWN_EXCEPTIONS / .verify-exceptions）从两侧扣除。
    exc_lines = {int(k.split(":")[1]) for k in all_exc
                 if k.startswith(f"{nn}:")}

    # 数字–数字 型 en dash 为页码/范围连接号（如索引 "114–15"），非标点破折号，
    # 不计入 en dash 检查（通用规则，与 026/042 例外同理）。
    #
    # 【2026-12-17 口径修正】源文紧邻的连续 –– 算【1 个】破折号，对应译文 1 组 ——。
    #   英文没有"连打两个破折号表示两处停顿"的语法；–– 只是用两个 en dash 拼出一个
    #   全角 em dash（write-your-novel 的 itself––getting / and––more importantly––your）。
    #   中文一个 —— 本身就占两字宽，语义上就是 1 个破折号。
    #   实测：六本旧书共 3976 处单独 –，**没有一处**紧邻成对，故新口径对它们逐行
    #   完全等价（old_count == new_count，0 行不同）；只有新书 3 行含 ––（10 → 5）。
    #
    # 【为什么全块总数要改成"非例外行逐行求和"】
    #   旧代码在整串 s_txt 上 count 一次、再减去例外行整行 count。若某条例外行恰好
    #   含页码范围符（92–3, 94–100），范围符会被扣两次：全块先扣一次 NUM_DASH，
    #   例外行又按 raw count 整行扣一次。实测 storyscience 061:99 / 062:61 正是这种行
    #   ——旧口径算出 -12 / -18，被外层 max(0, ...) 钳成 0，所以这个 bug 一直没暴露。
    #   改成逐行求和后，全块总数与逐行位置检查用的是同一个函数，永远对齐。
    EN_DASH_RUN = re.compile(r"\u2013+")
    NUM_DASH = re.compile(r"\d\s*\u2013+\s*\d")

    def count_en_dash(s: str) -> int:
        """一行里的破折号个数：紧邻连续 –– 算 1 个，数字范围符（114–15）不算。

        NUM_DASH 也用 \\u2013+ 而非单个 –：万一出现 114––115 这种带双 en dash 的
        页码范围，两边才都会扣成 0；若只匹配单个 –，会算出 2-0=2 而误报漏译。
        """
        return max(0, len(EN_DASH_RUN.findall(s)) - len(NUM_DASH.findall(s)))

    s_dash = sum(count_en_dash(a) for i, a in enumerate(s_lines, 1)
                 if i not in exc_lines)
    f_dash = f_txt.count("\u2014\u2014") - sum(
        f_lines[i - 1].count("\u2014\u2014") for i in exc_lines if i <= len(f_lines))
    exc_note = f"（扣除例外 {len(exc_lines)} 行）" if exc_lines else ""

    # ── 3d) 例外登记的码位声明核验（2026-12-13 新增；见文件头 CLAIM_RE 处的完整论证）──
    # 例外是"关掉某行检查"的开关。开关若建立在错误事实上，该行从此裸奔——
    # oz chunk-027 就是这样被盖住的（登记"源文 2 个 em dash"，实测只有 1 个）。
    # 现在登记时必须写 src=U+2014:n,U+2013:n,U+002D:n，脚本拿它与源文该行
    # 真实计数逐项比对，不符即 FAIL。旧例外没有声明 → 聚合 WARN 提示补上。
    claim_bad = []
    claim_missing = 0
    for k, reason in all_exc.items():
        if not k.startswith(f"{nn}:"):
            continue
        try:
            ln = int(k.split(":")[1])
        except ValueError:
            continue
        if ln > len(s_lines):
            continue
        claim = parse_claim(reason)
        if not claim:
            claim_missing += 1
            continue
        src_line = s_lines[ln - 1]
        wrong = []
        for cp, claimed in claim.items():
            actual = src_line.count(chr(cp))
            if actual != claimed:
                wrong.append(f"U+{cp:04X} 声称 {claimed} 实测 {actual}")
        if wrong:
            claim_bad.append(f"L{ln}: " + "；".join(wrong))
    if claim_bad:
        check("例外登记的码位声明与源文实测一致", False,
              "例外基于错误事实，该行此后不再被检查（等于永久失效）："
              + " ".join(claim_bad)
              + " —— 请实读源文该行、重新数过再登记")
    if claim_missing:
        warns.append(
            f"chunk-{nn} 有 {claim_missing} 条例外未附码位实测声明"
            f"（格式 src=U+2014:n,U+2013:n,U+002D:n）——"
            f"无声明即无核验，登记时请实读源文该行后补上")

    if s_dash == f_dash:
        check(f"en dash 数目 (src={s_dash} / fin={f_dash}){exc_note}",
              True, "OK")
    elif s_dash > f_dash:
        # 源文有但译文没有 → FAIL
        check(f"en dash 数目 (src={s_dash} / fin={f_dash}){exc_note}",
              False, f"源文有 {s_dash} 个 –，译文仅 {f_dash} 处——，漏译")
    else:
        # 译文多了 → WARN（计入 warns，不改退出码，但进尾行汇总）
        warns.append(f"en dash 数目: 译文多出 {f_dash - s_dash} 处——（可能擅加，需人工裁定）")

    if len(s_lines) == len(f_lines):
        pos_fail = []
        pos_warn = []
        for i, (a, b) in enumerate(zip(s_lines, f_lines), 1):
            if i in exc_lines:
                continue
            ca = count_en_dash(a)          # 与全块总数同一函数，口径永远对齐
            cb = b.count("\u2014\u2014")
            if ca > cb:
                pos_fail.append(f"L{i}(src={ca}/fin={cb})")
            elif ca < cb:
                pos_warn.append(f"L{i}(src={ca}/fin={cb})")
        if pos_fail:
            check("en dash 位置", False, "漏译: " + " ".join(pos_fail))
        else:
            check("en dash 位置", True, "OK")
        if pos_warn:
            warns.append(f"en dash 位置: 译文多出 {' '.join(pos_warn)}（需人工裁定）")

    # ── 3b) 转换器占位符完整性（FAIL 级；2026-12-12 新增）──
    #
    # 触发事故：oz chunk-035 L45 源文有 7 个 {{id_...}}、草稿只有 6 个，漏了
    # {{id_00006}}——**靠独立审校抓出来的，verify-chunk 完全没查**。占位符是
    # Calibre 转换器留下的锚点（对应图片/链接等不可译对象），漏一个或错一个
    # 在成书后就是**硬伤**：该图片/链接会丢失或错位，而正文读起来完全正常，
    # 所以人和审校都极易漏掉。
    #
    # 为什么必须逐 ID 而不只比总数：漏 {{id_00006}} 的同时若某处重复了
    # {{id_00000}}，总数恰好相等，只比总数会判 PASS。逐 ID 计数才能覆盖
    # "漏一个 + 多一个"的对冲。
    #
    # 为什么是 FAIL 而不是 WARN：占位符不是文体选择，不存在"合理变体"——
    # 源文有 7 个锚点，译文就该有 7 个，且 ID 一一对应。没有任何合法的翻译
    # 决策会改变它，所以不需要人工裁定，直接判 FAIL。
    #
    # 为什么不设例外通道：.verify-exceptions 只豁免 en dash（见 load_exceptions）。
    # 给占位符开例外等于允许"这个块可以丢图"，与该文件的语义不符。
    s_ph = Counter(PH_RE.findall(s_txt))
    f_ph = Counter(PH_RE.findall(f_txt))
    if s_ph or f_ph:
        missing_ph = s_ph - f_ph          # 源文有、译文没有 → 漏译
        extra_ph = f_ph - s_ph            # 译文有、源文没有 → 擅加/错位
        if missing_ph or extra_ph:
            parts = []
            if missing_ph:
                parts.append("漏译 %s" % _fmt_ph(missing_ph))
            if extra_ph:
                parts.append("多出 %s" % _fmt_ph(extra_ph))
            check("占位符逐 ID 一致 (src=%d / %s=%d)" % (sum(s_ph.values()), tgt_label,
                                                       sum(f_ph.values())),
                  False, "；".join(parts))
        else:
            check("占位符逐 ID 一致 (src=%d / %s=%d)" % (sum(s_ph.values()), tgt_label,
                                                       sum(f_ph.values())),
                  True, "OK")
        # 逐行定位：总数对不上时，把出问题的行号也列出来，省得人工再翻
        if missing_ph or extra_ph:
            bad_lines = []
            if len(s_lines) == len(f_lines):
                for i, (a, b) in enumerate(zip(s_lines, f_lines), 1):
                    if Counter(PH_RE.findall(a)) != Counter(PH_RE.findall(b)):
                        bad_lines.append(i)
            if bad_lines:
                check("占位符逐行位置一致", False,
                      "不一致行: " + ",".join(map(str, bad_lines)))
            elif len(s_lines) != len(f_lines):
                # 行数本身就不等时（"行数一致"项已 FAIL），逐行定位无意义
                pass
    # 源文与译文都没有占位符时：不产生任何检查项——避免给每块白加一行 PASS 噪音。

    # ── 3c) 音节切分连字符误用（2026-12-13 新增；见文件头 SYL_RE 处的完整论证）──
    # 判据三条件同时成立才 FAIL：源文该行 ≥2 个短音节连字符 + 源文该行无 en/em dash
    # + 译文该行落单 U+2014 ≥2 个。六本书 0 误伤；oz chunk-020 事故现场三行全命中。
    # 译文无落单 U+2014 时不产生检查项——避免给每块白加一行 PASS 噪音。
    if len(s_lines) == len(f_lines):
        syl_bad = []
        for i, (a, b) in enumerate(zip(s_lines, f_lines), 1):
            n_syl = len(SYL_RE.findall(a))
            if n_syl < 2:
                continue
            if "\u2013" in a or "\u2014" in a:      # 源文本身是破折号/连接号，不算音节切分
                continue
            n_odd = sum(1 for m in ODD_DASH_RE.findall(b) if len(m) % 2)
            if n_odd >= 2:
                syl_bad.append(f"L{i}(音节切分 {n_syl} / 落单—{n_odd})")
        if syl_bad:
            check("音节切分连字符未被误译为破折号", False,
                  "源文用 ASCII 连字符切分音节，译文却用了落单的 U+2014："
                  + " ".join(syl_bad)
                  + " —— 音节切分须译作 ASCII 连字符 (U+002D) 或全角 U+FF0D，"
                    "破折号在中文里是插入语/转折标记，含义完全不同")

    # ── 4) 格式卫生 ──
    check("无 ASCII 直引号", '"' not in f_txt, "引号须为中文全角")
    check("无全角斜杠", "\uff0f" not in f_txt, "斜杠须为 ASCII /")
    check("无字面 \\n", "\\n" not in f_txt, "须为真实换行")
    check("无 markdown", not re.search(r'\*\*|\|', f_txt), "纯文本输出")

    # BOM
    has_bom = f_raw[:3] == b'\xef\xbb\xbf'
    check("无 UTF-8 BOM", not has_bom, "成品文件不应有 BOM")

    # tab
    n_tab = f_txt.count("\t")
    check("无 tab", n_tab == 0, f"出现 {n_tab} 处" if n_tab else "OK")

    # 行尾空格
    n_trail = sum(1 for line in f_lines if line != line.rstrip())
    check("无行尾空格", n_trail == 0, f"出现 {n_trail} 处" if n_trail else "OK")

    # 引号嵌套：内层须用全角单引号 ‘’（U+2018/U+2019），不得用 ASCII '
    # 检测模式：全角双引号内出现 ASCII 单引号
    nested_bad = re.findall(r'\u201c[^\u201d]*\u0027[^\u201d]*\u201d', f_txt)
    check("引号嵌套（内层须全角单引号）", not nested_bad,
          f"发现 {len(nested_bad)} 处全角双引号内含 ASCII 单引号" if nested_bad else "OK")

    # 引号方向可能的颠倒：”汉“ / ’汉‘ —— 闭引号后紧跟纯汉字再跟开引号。
    # 实战中 chunk-073 曾把 “旅人” 打成 ”旅人“（方向全反），审校抓出但脚本漏检。
    # 该模式也存在大量合法假阳性（两段独立引语之间夹连词，如 ”或“ ”和“ ”与“），
    # 故定为 WARN 而非 FAIL——人工裁定后放行。
    inv = re.findall(r'\u201d[\u4e00-\u9fff]+\u201c', f_txt) \
        + re.findall(r'\u2019[\u4e00-\u9fff]+\u2018', f_txt)
    if inv:
        warns.append(f"引号方向可能颠倒 {len(inv)} 处: {' '.join(inv[:3])}（可能是连词夹在两段引语间的合法形态，也可能是方向颠倒——须人工裁定）")

    # ── 5) 草稿 / 审校稿 ──
    changed = None
    if drf.is_file():
        d_lines = read_lines(drf)
        check(f"草稿与成品行数一致 (草稿={len(d_lines)})",
              len(d_lines) == len(f_lines), "精准编辑不增删行")
        if len(d_lines) == len(f_lines):
            pairs = [i for i, (a, b) in enumerate(zip(d_lines, f_lines)) if a != b]
            changed = len(pairs)
            check(f"草稿→成品改动行数 ({changed})", True, "")
            if show_diff and pairs:
                print(f"\n--- chunk-{nn} 草稿→成品差异 ---")
                for i in pairs:
                    print(f"  L{i+1}")
                    print(f"    草稿: {d_lines[i]}")
                    print(f"    成品: {f_lines[i]}")

    if rev.is_file():
        check("审校稿→成品逐字一致",
              rev.read_text(encoding="utf-8") == f_txt,
              "成品应由审校稿复制而来")

    # ── 6) 断言（仅单块模式有意义）──
    if must:
        for s in filter(None, (t.strip() for t in must.split(","))):
            check(f"应存在: {s}", s in f_txt)
    if must_not:
        for s in filter(None, (t.strip() for t in must_not.split(","))):
            check(f"应已删除: {s}", s not in f_txt)

    # ── 输出 ──
    fail = sum(1 for _, ok, _ in results if not ok)
    for name, ok, detail in results:
        tag = "PASS" if ok else "FAIL"
        print(f"  {tag}  {name}" + (f"  {detail}" if not ok else ""))
    for w in warns:
        print(f"  WARN  {w}")

    print(f"  chunk-{nn}: {len(results)} 项，PASS {len(results)-fail}，FAIL {fail}"
          + (f"，WARN {len(warns)}" if warns else "")
          + (f"，改动 {changed} 行" if changed is not None else ""))
    if warns:
        print(f"  提示: WARN 不计 FAIL，但必须逐条人工裁定后放行，不得无视。")
    return len(results), fail, len(warns), changed if changed is not None else -1


# ── 批量模式 ──────────────────────────────────────────────

def find_chunks(root: Path, slug: str, target: str = "final") -> list[int]:
    """自动发现所有已有目标文件的块号，返回排序后的列表。"""
    dir_map = {"final": "translations", "review": "temptranslations", "draft": "temptranslations"}
    subdir = dir_map.get(target, "translations")
    # review 文件名为 chunk-NNN.review.txt，需特殊匹配
    pattern = r'chunk-(\d{3})\.review\.txt$' if target == "review" else r'chunk-(\d{3})\.txt$'
    tdir = root / "books" / slug / subdir
    if not tdir.is_dir():
        return []
    nums = []
    for f in tdir.iterdir():
        m = re.match(pattern, f.name)
        if m:
            nums.append(int(m.group(1)))
    return sorted(nums)


# ── 主入口 ────────────────────────────────────────────────

def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(
        description="单块/批量译文合规校验（英译中专用）")
    ap.add_argument("-s", "--slug", required=True, help="书目 slug")
    chunk_group = ap.add_mutually_exclusive_group(required=True)
    chunk_group.add_argument("-c", "--chunk", type=int, help="单块块号")
    chunk_group.add_argument("--all", action="store_true", help="批量扫描所有已译块")
    ap.add_argument("-r", "--root", default=None, help="工作区根目录（缺省=脚本所在目录）")
    ap.add_argument("-a", "--assert", dest="must", default="", help="逗号分隔的'必须出现'串（仅单块）")
    ap.add_argument("-x", "--assert-absent", dest="must_not", default="", help="逗号分隔的'必须不出现'串（仅单块）")
    ap.add_argument("--diff", action="store_true", help="列出草稿→成品逐行差异")
    ap.add_argument("-t", "--target", default="final",
                    choices=["final", "review", "draft"],
                    help="校验哪个文件：final=成品(默认), review=审校稿, draft=草稿")
    ap.add_argument("--strict-warn", action="store_true",
                    help="存在 WARN 时也返回非零退出码。默认不改变退出码——"
                         "WARN 需要人工裁定，CI/原子命令不该替人做决定。"
                         "hash-ledger.py 的 commit-review / amend 默认以本开关调用它，"
                         "这样『擅加 ——』『引号方向异常』这类毛病在提交前就被拦住，"
                         "而不必去解析中文输出猜有没有 WARN。")
    args = ap.parse_args()

    root = Path(args.root) if args.root else Path(__file__).resolve().parent

    if args.all:
        chunks = find_chunks(root, args.slug, args.target)
        if not chunks:
            print(f"未找到 {args.slug} 的任何块（target={args.target}）")
            return 1
        print(f"===== 批量扫描: {args.slug}（{args.target}），共 {len(chunks)} 块 =====\n")
        total_fail = 0
        total_items = 0
        total_warn = 0
        for c in chunks:
            n, f, w, _ = verify_chunk(root, args.slug, c,
                                      must="", must_not="",
                                      show_diff=args.diff,
                                      target=args.target)
            if n < 0:
                total_fail += 1
            else:
                total_items += n
                total_fail += f
                total_warn += w
            print()
        print(f"===== 批量汇总: {len(chunks)} 块，{total_items} 项，"
              f"FAIL {total_fail}"
              + (f"，WARN {total_warn}（须逐条人工裁定，见各块明细）" if total_warn else "")
              + " =====")
        if total_fail:
            return 1
        if args.strict_warn and total_warn:
            print("  --strict-warn：存在未裁定的 WARN，按失败处理。")
            return 1
        return 0
    else:
        n, f, w, changed = verify_chunk(root, args.slug, args.chunk,
                                        must=args.must, must_not=args.must_not,
                                        show_diff=args.diff,
                                        target=args.target)
        if n < 0:
            return 1
        print(f"\n草稿→成品改动行数: {changed if changed >= 0 else 'N/A'}")
        if f:
            return 1
        if args.strict_warn and w:
            print(f"  --strict-warn：存在 {w} 条未裁定的 WARN，按失败处理。")
            return 1
        return 0


if __name__ == "__main__":
    sys.exit(main())
