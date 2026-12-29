#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply-edits.py — 精确编辑工具（唯一性断言 + 批量替换）

用途：给定一个目标文件和一份编辑清单（TSV），先对每条编辑做唯一性预检
     （旧串在文件中恰好出现 1 次），全部通过后批量替换并写回。
      避免使用 edit 工具时每次编辑后都需要 re-read 的开销和 token 浪费。

用法：
    python apply-edits.py <target_file> <edits_tsv>      # TSV 批量精确编辑（唯一性断言）
    python apply-edits.py <target_file> --fix-quotes     # ASCII 双引号 → 全角 “ ”
    python apply-edits.py <target_file> --verify <edits_tsv>   # 落地核对：只读，不改文件
    （--fix-quotes 只动 ASCII 双引号，保留英文撇号如 Swann's Way；引号嵌套请用 TSV 逐条处理）

⚠ 落地核对（--verify）——为什么必须有它（2026-12-12 新增）
    真实事故：oz chunk 020–024 共 **5 处采纳项未落地**（chunk 020「金帽子→金冠」2 处；
    chunk 022 的「掰回→扳回」「整回了原来的模样→恢复成原来的样子」「她自己重逢老友→
    她自己也因为和老朋友重逢」3 处）。根因链：
      1) chunk 022 收到 4 个版本的审校清单（10:00 初稿 / 10:19 修订 / 26 条最终 / 17 条最终）；
      2) 分批建了 4 个 TSV，其中 _edits022b.tsv 有 1 条 old 不匹配 → **整批回滚**；
      3) 重建时**只补了报错那一条，把同批另外 3 条丢掉了**；
      4) 而每批 apply 之后**没有对照原清单逐条清点**——这才是真正的大洞。
    注意第 4 点：**即使完全没有回滚，只要分成多批，就没有任何检查确认每一条都落地了**。
    step 9 之后跑的 verify-chunk.py 只查结构/标点/格式，它**不知道裁定清单里有什么**，
    所以"审校采纳了 17 条、实际只落地 12 条"这类缺口它永远看不见。
    --verify 就是补这个洞：对同一份 TSV 逐条判断"这条改动是否真的在文件里"，
    三个状态——LANDED / NOT LANDED（new 不存在）/ SUSPECT（new 在但 old 也还在）。
    用法：所有批次 apply 完之后，对每一份 TSV 跑一次 --verify，NOT LANDED 与 SUSPECT
    都必须清零。它是只读的，绝不修改文件。

编辑清单格式（TSV，制表符分隔，UTF-8）：
    旧串	新串	说明	[出现次序]
    旧串	新串	说明	[出现次序]
    ...

    · 每行一个编辑，用制表符（\\t）分隔
    · 空行和以 # 开头的行忽略
    · "说明"列仅用于日志输出，不参与匹配
    · 旧串和新串都可以包含中文、标点等任意 UTF-8 字符（不能含换行，TSV 按行切分）
    · 【第 4 列·可选】出现次序：
         留空      = 旧串必须恰好出现 1 次（默认，最严格）
         all       = 旧串出现几次就替换几次（用于"同一行在文件里重复出现、
                     且每一处都需要同样修改"的情形，如目录页重复列出同一章标题）
         数字 k    = 只替换第 k 次出现（用于同一短语在一行/一块里出现多次、
                     但**只想改第 k 处**的情形——oz chunk 035 L51 的修正即用
                     occurrence=2。它不是"罕见情形"：同短语多次出现时，k 是
                     唯一正解；且两条旧串有包含关系时，occurrence 不同即可
                     合法共存，不必拆批。详见下方『批内包含陷阱』）
      留空之外的取值会跳过"恰好 1 次"的唯一性要求，但会改用对应的计数要求校验；
      批内冲突预检也会相应放宽（相同旧串只要次序不同/含 all 即视为合法）。

安全机制：
    1) 唯一性预检：每条旧串在目标文件中必须恰好出现 1 次，否则拒绝全部修改
    2) 【批内冲突预检】批内两条旧串完全相同、或一条是另一条的子串 → 拒绝整批。
       理由见下方『同批顺序陷阱』与『批内包含陷阱』——都是本项目踩过的真实坑。
    3) 应用时**逐条断言**：每条替换前再核一次"旧串恰好出现 1 次"，不满足立即中止，
       全程只在内存中进行，未通过则不写文件。杜绝"静默变成空操作却报告已应用"。
    4) 预检通过后才应用替换，写回文件
    5) 写回后自动回读，打印改动行数，供人工确认
    6) 如果任何一条预检失败，**不做任何修改**（整批回滚），以非零退出码结束

⚠ 同批顺序陷阱（本项目实战教训，构造 TSV 前必读）：
    预检是拿【原始文本】为基准、对每条独立计数的，所以两条 old_string 相同的编辑
    会双双报 OK；但应用是顺序进行的——第一条把该区域改写后，第二条的 old_string
    已不复存在，`str.replace` 会**静默返回原文本**（不报错）。
    结果：编辑清单显示"已应用"，实际却是空操作，成品只落地了一半。
    真实事故：2026-11-11 在 statusgame 上，chunk 074/131/135/137 共 6 条编辑被吞，
    其中 chunk-135 L5 的"排名与淘汰→评级淘汰"整条消失，直到全书扫描才被发现。
    典型触发写法（生成 TSV 的辅助脚本里很常见）：
        rep(5, "小A", "小A改")      # 两条 old_string 都是"第 5 行整行" → 必吞一条
        rep(5, "小B", "小B改")
    【正确做法】同一行有多处要改时，先把它们串成一次替换，只产出**一条**编辑：
        old = lines[i-1]
        new = old.replace("小A","小A改").replace("小B","小B改")
    （本工具现在会在预检阶段直接拦住这种清单，不再让它悄悄吞掉编辑。）

⚠ 批内包含陷阱（第二类，2026-12-13 补记——代码早已覆盖，此处只补文档）：
    上面那类是"两条 old 完全相同"，还有第二类：**一条 old 是另一条 old 的子串**。
    例：#7 的 old 取整行 `L7  《奥兹国奇遇记》的作者是莱曼·弗兰克·鲍姆。`，
    #11 的 old 只取 `《奥兹国奇遇记》`——后者是前者的子串。应用 #7 之后，#11 的 old
    在该处已消失；若 #11 只想改**别处**的同名短语，它仍能命中，但若目标就在 #7 改写
    的范围内，就成了静默空操作。真实场景：oz chunk 035 正是这个形态，预检正确拦下
    （FATAL: BATCH ROLLED BACK，文件未被触碰），随后按纪律拆成两批（A 批 16 条 +
    B 批 1 条）全部落地。
    【两种解法，按场景选】
      1) 两条改的是**同一处**（一个想改整行、一个想改其中的词）→ 合并成【一条】整行
         编辑，new 用链式 replace 串起所有改动。
      2) 两条改的是**不同处**，只是短语恰好有包含关系 → 拆成两批先后应用；或给其中
         一条加第 4 列 occurrence（all / k）显式指定位置——两条 old 有包含关系但
         occurrence **不同且都非空**时，批内预检视为合法，不再拒绝。
    【occurrence=k 的实战价值】同一短语在一行或一块里出现多次、**只想改第 k 处**时，
    k 是唯一正解（oz chunk 035 L51 的修正即用 occurrence=2）。它同时能让两条有包含
    关系的编辑合法共存，不必拆批。

⚠ 引号形态陷阱（本项目实战教训，构造 TSV 前必读）：
    肉眼相同形态的引号，字节上可能不同：
        "  U+0022  ASCII 直双引号        “ ”  U+201C/U+201D  全角双引号（有开/关方向）
        '  U+0027  ASCII 直单引号/撇号   ‘ ’  U+2018/U+2019  全角单引号
    常见触发场景：
    ① 对目标文件跑过 --fix-quotes 之后，文件里的 ASCII 双引号已变全角；
       若凭记忆（而非实读文件）构造 TSV 旧串，预检必然 count=0。
    ② 嵌套引号串（如 “‘…“…”…’”）中，全角双引号有开/关方向之分
       （“ 左开 / ” 右关），手打极易方向颠倒。
    ③ 用某些工具写 TSV 时文件头可能被加上 UTF-8 BOM（EF BB BF），
       导致第一行旧串永远匹配失败。
    本工具会自动剥除 BOM 与行尾 \r，但无法自动纠正引号形态。
    【可靠做法】构造含引号的 TSV 时：
    - 先用 read 工具实读目标文件，从读取结果中逐字节复制旧串；或
    - 用 Python 按 Unicode 码位构造（chr(0x201C) 等），勿凭记忆手打。
    预检失败（整批回滚）时的处理纪律：
    - 退出码=1；输出末尾有 FATAL 行，不可忽略；
    - 拆分重试时必须对照原裁定清单【逐条清点】，禁止只补报错行
      （实战中曾因只补报错行漏掉 10 条，导致成品短暂回退为旧文本）。

适用场景（翻译工作流）：
    · 在 temptranslations/chunk-NNN.review.txt 上批量应用审校采纳的修复
    · 在 translations/chunk-NNN.txt 上做回改
    · 任何需要"只改该改的行，其余逐字不变"的精确编辑场景

退出码：
    0 = 全部成功
    1 = 预检失败（未修改文件；stdout 末尾输出 FATAL: BATCH ROLLED BACK）
    2 = 参数错误 / 文件缺失
"""
import sys
from pathlib import Path


def load_edits(tsv_path: Path) -> list[tuple[str, str, str]]:
    """读取 TSV 编辑清单，返回 [(旧串, 新串, 说明, 出现次序, must_not), ...]。

    自动剥除 UTF-8 BOM（用 utf-8-sig 读取）与行尾 \\r（CRLF 残留），
    否则首行旧串 / 各行末列会带隐藏字节，导致预检必然 count=0。

    【2026-12-13 新增第 5 列 must_not（可选）】
    落地核对时光看"新串在不在"不够：一条 old 若在文件里出现多次（当时用了 all/k，
    或后期被别处改回），只查 new 会误判为已落地。must_not 让调用方显式声明
    "这个旧写法在成品里必须已经消失"，--verify 据此把 SUSPECT（靠猜）升级为
    NOT LANDED（确定）。这正是 oz 时代 check025.py 逐条清点的做法——每条采纳项
    配一对 (must, must_not)，当时靠临时脚本、每次重写、用完即删；现在固化进工具。
    """
    raw_text = tsv_path.read_text(encoding="utf-8-sig")  # utf-8-sig 自动去 BOM
    edits = []
    for raw in raw_text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            print(f"  警告: 跳过格式不正确的行（列数<2）: {line[:60]}...", file=sys.stderr)
            continue
        old = parts[0]
        new = parts[1]
        note = parts[2].rstrip("\r") if len(parts) > 2 else ""
        occ = parts[3].strip().lower() if len(parts) > 3 else ""
        # 第 5 列 must_not：留空 = 不检查（向后兼容旧 TSV）
        must_not = parts[4].rstrip("\r") if len(parts) > 4 else ""
        if occ and occ != "all":
            try:
                occ = str(int(occ))
            except ValueError:
                print(f"  警告: 第 4 列（出现次序）无法识别，改按默认处理: {occ!r}",
                      file=sys.stderr)
                occ = ""
        edits.append((old, new, note, occ, must_not))
    return edits


def find_all(text: str, sub: str) -> list:
    """返回 sub 在 text 中所有不重叠出现的起始偏移。"""
    out, start = [], 0
    while True:
        i = text.find(sub, start)
        if i < 0:
            return out
        out.append(i)
        start = i + len(sub)


def apply_one(text: str, old: str, new: str, occ: str) -> tuple:
    """按出现次序应用一条编辑，返回 (新文本, 实际替换次数)。

    occ=="" → 只替换唯一那一处；"all" → 全部；数字 → 只替换第 k 处。
    用偏移拼接而非 str.replace，避免 order-of-application 造成的索引漂移。

    【2026-12-28】本函数与 load_edits() 是 hash-ledger.py 内存回放的**唯一入口**：
    回放必须复用它们，而不是自己重写一遍替换逻辑——否则"回放算出的字节"与
    "落盘写回的字节"会因细节差异（换行、BOM、偏移算法）而对不上，
    回放校验就会在毫无篡改的情况下报假 FAIL。
    落盘口径见 main()：读 target.read_text(encoding="utf-8")，
    写 target.write_text(t, encoding="utf-8", newline="")。
    """
    offs = find_all(text, old)
    if occ == "all":
        return text.replace(old, new), len(offs)
    k = int(occ) if occ else 1          # 留空 = 唯一那一处（预检已保证恰好 1 次）
    i = offs[k - 1]
    return text[:i] + new + text[i + len(old):], 1


def replay_tsv(text: str, tsv_path: Path) -> tuple:
    """把一份 TSV 在内存里重放到 text 上，返回 (新文本, 失败原因)。

    与落盘流程同源（load_edits + apply_one），因此"重放结果"与"实际写回"字节一致。
    预检口径与 main() 相同：occ=="" 要求恰好 1 处，"all" 要求至少 1 处，
    数字 k 要求至少 k 处；任何一条不满足就中止并返回原因（不修改 text）。
    供 hash-ledger.py 的增量链回放调用。
    """
    edits = load_edits(tsv_path)
    t = text
    for i, (old, new, note, occ, _mn) in enumerate(edits, 1):
        cnt = t.count(old)
        if occ == "":
            need_ok, expect = (cnt == 1), "1 次"
        elif occ == "all":
            need_ok, expect = (cnt >= 1), "至少 1 次"
        else:
            need_ok, expect = (cnt >= int(occ)), f"至少 {occ} 次"
        if not need_ok:
            return None, f"#{i}({note}) 旧串出现 {cnt} 次，预期 {expect}"
        t, _ = apply_one(t, old, new, occ)
    return t, ""


def fix_quotes(text: str) -> tuple[str, int, int]:
    """把 ASCII 双引号按‘开/关’交替转为全角 “ ”，返回 (新文本, 转换数, 剩余数)。

    说明：只处理 ASCII 双引号 (U+0022)。ASCII 单引号不做全局转换
    （英文书名/所有格如 Swann's Way 须保留 ASCII 撇号）；引号嵌套场景
    请用 TSV 逐条精确处理。
    """
    out_lines = []
    n = 0
    for ln in text.split("\n"):
        buf, opener = [], True
        for ch in ln:
            if ch == "\u0022":
                buf.append("\u201c" if opener else "\u201d")
                opener = not opener
                n += 1
            else:
                buf.append(ch)
        out_lines.append("".join(buf))
    new = "\n".join(out_lines)
    return new, n, new.count("\u0022")


def archive_tsv(target: Path, tsv_path: Path, allow_final: bool = False) -> Path | None:
    """把成功应用的 TSV 归档到 books/<slug>/edits-archive/，返回归档路径。

    归档名规则（沿用 oz 已有的命名体例）：
        chunk-NNN__<序号>__review.tsv

    【2026-12-28 收紧】只归档 review 阶段的清单——draft 与 final 都不再归档。
    实测 write-your-novel 硬盘上已经堆出 12 个 `chunk-000__NNN__final.tsv`
    和若干 `__draft.tsv`：那些清单对回放毫无意义（回放只吃 review 链），
    却让 edits-archive/ 变成噪音，也让人分不清哪一份才是真正的审校清单。
    - draft（temptranslations/chunk-NNN.txt）：草稿期自修，之后才生成 draft 快照，
      归档它只是留下一个当时就被覆盖的中间态。
    - final（translations/chunk-NNN.txt）：定稿后的一切修改应走 hash-ledger.py amend，
      它只对 review 文件跑 apply-edits 再复制到 final，所以不该出现 __final.tsv。
      直接对 translations/ 跑本脚本仍被允许（回改的既有流程依赖它），但默认
      **不归档**并给出警告；确实需要时传 --archive-final 放行。

    找不到 books/<slug>/ 结构时（非标准布局）静默跳过——归档是增强，不是硬门槛，
    绝不能因为它失败而让一次成功的编辑报失败。
    """
    try:
        import re as _re
        m = _re.match(r"chunk-(\d{3})(\.review)?\.txt$", target.name)
        if not m:
            return None
        chunk, is_review = m.group(1), bool(m.group(2))
        # 从目标路径反推 slug：.../books/<slug>/<subdir>/chunk-NNN...
        parts = target.resolve().parts
        if "books" not in parts:
            return None
        bi = len(parts) - 1 - parts[::-1].index("books")
        if bi + 1 >= len(parts):
            return None
        slug = parts[bi + 1]
        if slug in ("chunks", "temptranslations", "translations"):
            return None
        is_final = (not is_review) and ("translations" in parts[bi + 2:bi + 3])
        if is_final and not allow_final:
            print("  ⚠ 直接对 translations/ 跑 apply-edits：本次清单**不归档**。")
            print("    定稿后的修改应统一走 hash-ledger.py amend（它只改 review，")
            print("    再自动复制到 final），否则 edits-archive/ 会堆出无用的 __final.tsv，")
            print("    而回放链只吃 __review.tsv。确需归档请显式传 --archive-final。")
            return None
        if not is_review and not is_final:
            print("  （草稿期自修：清单不归档——草稿快照在它之后才生成，"
                  "归档一个当时就被覆盖的中间态没有意义）")
            return None
        stage = "review"
        adir = target.resolve().parents[1] / "edits-archive"
        adir.mkdir(parents=True, exist_ok=True)
        existing = sorted(adir.glob(f"chunk-{chunk}__*__{stage}.tsv"))
        seq = len(existing) + 1
        dest = adir / f"chunk-{chunk}__{seq:03d}__{stage}.tsv"
        dest.write_bytes(tsv_path.read_bytes())
        return dest
    except Exception as e:                      # 归档失败绝不影响编辑本身
        print(f"  （归档跳过：{e}）")
        return None


def verify_landed(target: Path, tsv_path: Path) -> int:
    """落地核对（只读）：逐条判断 TSV 里的改动是否真的出现在目标文件里。

    判定（按可靠性排序）：
      LANDED      new 存在，且（old 已消失 或 该条未声明 must_not）  → 确定落地
      NOT LANDED  new 不存在                                          → **漏了**，必须重提
      SUSPECT     new 存在，但 old 也还在                             → 落地不彻底，须人工看
    【2026-12-13】第 5 列 must_not 让 SUSPECT 升级为 NOT LANDED：
      若一条明确声明了 must_not（"这个旧写法必须已经消失"）而 old 仍在，
      就不必再靠人工判断"是不是别处还有同名字符串"——直接判 NOT LANDED。
      这把 oz 时代 check025.py 的逐条 (must, must_not) 清点固化进了工具：
      当时每块都要重写一遍临时脚本、用完即删，没有任何归档。

    为什么不能只判 new 在不在：一条 old 若在文件里出现多次（apply 当时用了 all/k，
    或后期又被别处改回），只查 new 会误判为落地。old 仍在就是不可靠信号。

    返回值：NOT LANDED + SUSPECT 的条数（0 = 全部落地）。
    """
    t = target.read_text(encoding="utf-8")
    edits = load_edits(tsv_path)
    print(f"=== 落地核对：{target.name} ← {tsv_path.name}（只读）===")
    if not edits:
        print("  编辑清单为空，无可核对。")
        return 0
    n_ok = n_missing = n_suspect = 0
    for i, (old, new, note, _occ, must_not) in enumerate(edits, 1):
        has_old = old in t
        has_new = new in t
        declared = bool(must_not)          # 第 5 列非空 = 调用方明确要求旧写法消失
        # 2026-12-28 dynamite-scene 补丁（apply-edits 能力升级，已记入 memory）：
        # 显式指定数字次序 occ="k"（部分替换第 k 处）时，其余处的 old 按设计本就该保留；
        # 旧逻辑无视 _occ 一律因 has_old 报 SUSPECT，导致“整行恰好是另一行长句子串”时
        # 任何取自该行的非空 old_string 都永远无法通过 --verify（chunk-000 L175 实测）。
        # 对数字次序替换，只要 has_new 为真且未触发 must_not，即判 LANDED。
        is_indexed_partial = _occ.strip().isdigit()
        if not has_new:
            status, n_missing = "NOT LANDED", n_missing + 1
        elif is_indexed_partial and not declared:
            status, n_ok = "LANDED    ", n_ok + 1
        elif has_old and declared:
            # 声明了 must_not 却仍存在 → 不是"可能"，是确定没落地干净
            status, n_missing = "NOT LANDED", n_missing + 1
        elif has_old:
            status, n_suspect = "SUSPECT   ", n_suspect + 1
        else:
            status, n_ok = "LANDED    ", n_ok + 1
        if status != "LANDED    ":
            print(f"  [{status}] #{i} {note}")
            if not has_new:
                print(f"             期望出现的新串未找到: {new[:60]}")
            elif declared:
                print(f"             第 5 列 must_not 声明该旧写法必须消失，但它仍在: {old[:60]}")
                print(f"             （确定未落地干净——不是\"别处同名\"，须重提或补改）")
            else:
                print(f"             旧串仍在文件中: {old[:60]}")
                print(f"             （落地不彻底：可能只改了一处，或别处仍留着旧写法；")
                print(f"               若确定该旧写法应全部消失，请在第 5 列写 must_not 以消除歧义）")
    print(f"\n  合计 {len(edits)} 条：LANDED {n_ok}，NOT LANDED {n_missing}，SUSPECT {n_suspect}")
    if n_missing or n_suspect:
        print("  ⚠ 未清零。必须对照【原裁定清单】逐条重提——不是只补报错那一条。")
        print("    整批回滚后重提尤其危险：同批里没报错的编辑可能已随回滚一起消失。")
        print("    （oz chunk 020–024 的 5 处漏改就是这样发生的：1 条报错 → 只补 1 条，")
        print("      同批另外 3 条被丢掉，而事后没有任何检查发现。）")
    else:
        print("  ✓ 全部落地。")
    return n_missing + n_suspect


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # 用法 1: python apply-edits.py <target_file> <edits_tsv> [--archive-final]
    # 用法 2: python apply-edits.py <target_file> --fix-quotes
    # 用法 3: python apply-edits.py <target_file> --verify <edits_tsv>
    if len(sys.argv) == 4 and sys.argv[2] == "--verify":
        target = Path(sys.argv[1])
        tsv = Path(sys.argv[3])
        if not target.is_file():
            print(f"错误: 目标文件不存在: {target}")
            return 2
        if not tsv.is_file():
            print(f"错误: 编辑清单不存在: {tsv}")
            return 2
        return 0 if verify_landed(target, tsv) == 0 else 1

    allow_final = False
    argv = [a for a in sys.argv[1:] if a != "--archive-final"]
    if len(argv) != len(sys.argv[1:]):
        allow_final = True
    sys.argv = [sys.argv[0]] + argv

    if len(sys.argv) != 3:
        print("用法:")
        print("  python apply-edits.py <target_file> <edits_tsv>")
        print("  python apply-edits.py <target_file> <edits_tsv> --archive-final")
        print("  python apply-edits.py <target_file> --fix-quotes")
        print("  python apply-edits.py <target_file> --verify <edits_tsv>")
        print("说明：只有 review 阶段的清单会被归档；直接对 translations/ 跑默认不归档。")
        return 2

    target = Path(sys.argv[1])
    arg2 = sys.argv[2]

    if not target.is_file():
        print(f"错误: 目标文件不存在: {target}")
        return 2

    # ── 模式：ASCII 双引号 → 全角 ──
    if arg2 == "--fix-quotes":
        t = target.read_text(encoding="utf-8")
        before = t.count("\u0022")
        if before == 0:
            print(f"{target.name}: 无 ASCII 双引号，无需处理。")
            return 0
        new, n, left = fix_quotes(t)
        print(f"=== 引号转换：{target.name} ===")
        print(f"  转换前 ASCII 双引号: {before}")
        print(f"  已转换: {n}    转换后剩余: {left}")
        if left:
            print("  警告: 仍有 ASCII 双引号残留（引号不成对？），请人工核对。")
        target.write_text(new, encoding="utf-8", newline="")
        lines = target.read_text(encoding="utf-8").splitlines()
        print(f"  已写回，行数={len(lines)}")
        return 0

    # ── 模式：TSV 批量精确编辑 ──
    tsv = Path(arg2)
    if not tsv.is_file():
        print(f"错误: 编辑清单不存在: {tsv}")
        return 2

    edits = load_edits(tsv)
    if not edits:
        # 2026-12-28 dynamite-scene 补丁（经用户授权修工作区脚本）：
        # K=0（审校发现全部驳回）时此前直接 return 0，不执行末尾 archive_tsv，
        # 导致 hash-ledger.py commit-review 找不到 review 归档清单而 FATAL 中止。
        # 空清单本身合法（不改文件），但 review 阶段仍需归档一份 0 编辑清单供 I6 绑定回放
        # （replay_tsv 对空清单原样返回原文，字节一致）。draft/final 阶段归档函数自身会跳过。
        print("编辑清单为空，无修改（仍执行 review 阶段归档以便账本绑定）。")
        target.read_text(encoding="utf-8")  # 确认目标可读
        archived = archive_tsv(target, tsv, allow_final=allow_final)
        if archived:
            print(f"  已归档清单：{archived}")
        return 0

    t = target.read_text(encoding="utf-8")

    # ── 唯一性预检 ──
    print("=== 唯一性预检 ===")
    ok = True
    n_missing = 0   # count=0：旧串不存在（多为引号形态/编码不匹配）
    n_dupe = 0      # count>1：旧串不唯一（需加长锚点）
    for i, (old, new, note, occ, _must_not) in enumerate(edits, 1):
        n = t.count(old)
        if occ == "":
            if n == 1:
                flag = "OK"
            elif n == 0:
                flag = "!!! count=0 旧串不存在"
                n_missing += 1
                ok = False
            else:
                flag = f"!!! count={n} 旧串不唯一（可加第 4 列 all/k 指定次序）"
                n_dupe += 1
                ok = False
        elif occ == "all":
            if n >= 1:
                flag = f"OK(全部 {n} 处)"
            else:
                flag = "!!! count=0 旧串不存在"
                n_missing += 1
                ok = False
        else:
            k = int(occ)
            if n >= k:
                flag = f"OK(第 {k}/{n} 处)"
            else:
                flag = f"!!! 要求第 {k} 处，但只找到 {n} 处"
                n_missing += 1
                ok = False
        print(f"  [{flag}] #{i} {note}")

    # ── 批内冲突预检（防止同批顺序陷阱静默吞掉编辑）──
    exact_dupes, overlaps = [], []
    for i in range(len(edits)):
        for j in range(i + 1, len(edits)):
            oi, oj = edits[i][0], edits[j][0]
            ci, cj = edits[i][3], edits[j][3]
            if oi == oj:
                # 第 4 列（all / k）能区分时视为合法，其余情况仍是静默吞编辑的隐患
                distinguishable = (ci != cj and ci != "" and cj != "")
                if not distinguishable:
                    exact_dupes.append((i + 1, j + 1, oi))
            elif oi in oj or oj in oi:
                short, long_ = (i + 1, j + 1) if len(oi) <= len(oj) else (j + 1, i + 1)
                overlaps.append((short, long_,
                                 oi if len(oi) <= len(oj) else oj))
    if exact_dupes or overlaps:
        print("\n=== 批内冲突预检 ===")
        for a, b, s in exact_dupes:
            print(f"  [!!! 批内重复] #{a} 与 #{b} 的旧串完全相同: {s[:50]}...")
        for a, b, s in overlaps:
            print(f"  [!!! 批内包含] #{a} 的旧串是 #{b} 旧串的子串: {s[:50]}...")
        print("  原因：预检按原始文本逐条计数（都通过），但应用是顺序的——")
        print("        先应用的那条会改写区域，后一条的旧串便不复存在，")
        print("        str.replace 静默返回原文本，编辑被吞却仍报告'已应用'。")
        print("  修法：同一行/同一区域的多处修改请串成【一条】编辑"
              "（old 取整行，new 为链式 replace 的结果）。")
        ok = False

    if not ok:
        print("\n预检未通过，未做任何修改（整批回滚，文件未被触碰）。")
        if n_missing:
            print(f"  · {n_missing} 条旧串 count=0：多半是引号形态（\" vs “” / ' vs ‘’）"
                  f"或隐藏字节不匹配——请实读目标文件逐字节复制旧串，"
                  f"或用 chr(0x201C) 等码位构造（详见文件头『引号形态陷阱』）。")
        if n_dupe:
            print(f"  · {n_dupe} 条旧串不唯一：请在旧串中加入前后文加长锚点。")
        if exact_dupes or overlaps:
            print(f"  · 批内冲突 {len(exact_dupes) + len(overlaps)} 组："
                  f"合并为整行单条编辑后重试（详见文件头『同批顺序陷阱』）。")
        print("\nFATAL: BATCH ROLLED BACK — 重试时必须对照原清单逐条清点，"
              "禁止只补报错行（易漏改，详见文件头说明）。")
        return 1

    # ── 应用替换（逐条断言，绝不静默空操作）──
    print("\n=== 应用修改 ===")
    total_reps = 0
    for i, (old, new, note, occ, _must_not) in enumerate(edits, 1):
        cnt = t.count(old)
        if occ == "":
            need_ok = (cnt == 1)
            expect = "1 次"
        elif occ == "all":
            need_ok = (cnt >= 1)
            expect = "至少 1 次"
        else:
            need_ok = (cnt >= int(occ))
            expect = f"至少 {occ} 次"
        if not need_ok:
            print(f"  !!! 中止：第 #{i} 条在应用阶段旧串出现 {cnt} 次"
                  f"（预期{expect}）——已被前序编辑改动，文件未写入。")
            print("\nFATAL: BATCH ABORTED — 文件未被触碰；"
                  "请把互相影响的多处修改合并为整行单条编辑，"
                  "或用第 4 列（all / 次序）显式指定。")
            return 1
        t, reps = apply_one(t, old, new, occ)
        total_reps += reps
        print(f"  已应用: {note}" + (f"（替换 {reps} 处）" if reps != 1 else ""))
    print(f"  合计替换 {total_reps} 处")

    target.write_text(t, encoding="utf-8", newline="")

    # ── 回读确认 ──
    lines = target.read_text(encoding="utf-8").splitlines()
    print(f"\n已写回 {target.name}，行数={len(lines)}")

    # ── 自动归档 TSV（2026-12-13 新增）──
    # 为什么必须自动：oz 时代每块都要临时写 checkNNN.py 做逐条清点、TSV 用完即删，
    # 没有任何归档——账本里那句 "edits=18 findings=18" 因此只是自称，无法反查
    # "第 7 条到底改了没"。归档让清单与成品同寿命，账本才可能用哈希把它钉住
    # （见 hash-ledger.py 的 findings_sha256 列）。
    archived = archive_tsv(target, tsv, allow_final=allow_final)
    if archived:
        print(f"  已归档清单：{archived}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
