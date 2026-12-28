#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hash-ledger.py — 阶段哈希账本与审计不变量校验（只追加 + 只读校验）

═══ 目的 ═══
给"草稿 / 审校稿 / 成品"三个阶段各钉一个 SHA-256 快照，写进 append-only 的
链式账本 books/<slug>/hashes.tsv，再校验若干阶段不变量。专治一类真实事故：
【chunk13 事故】审校返回 N 条修改后，agent 没有用 apply-edits.py 作用于审校稿，
而是改了生成脚本、重新生成了整块草稿，于是"草稿→成品改动行数"显示 0、
审校改动被掩盖，审计链失真（内容可能恰好正确，但过程不可追溯）。

本脚本不判断译文好坏，只回答两个问题：
  1. 这个文件的一个字节有没有变过？（SHA-256）
  2. 流水线的阶段顺序有没有被绕过？（不变量）

═══ 用法 ═══
    # 记录阶段快照（每阶段一次；重复记录会追加新行，校验取"最新一条"）
    python hash-ledger.py -s oz snapshot -c 13 -stage draft
    python hash-ledger.py -s oz snapshot -c 13 -stage review --edits 17 --findings 5
    python hash-ledger.py -s oz snapshot -c 13 -stage final

    # 校验单块 / 全书
    python hash-ledger.py -s oz verify -c 13
    python hash-ledger.py -s oz verify --all

    # 给已有块补记基线（不改译文，只在账本追加"baseline"行）
    python hash-ledger.py -s oz baseline -c 0-14
    python hash-ledger.py -s oz baseline --all

    # 查看账本
    python hash-ledger.py -s oz show
    python hash-ledger.py -s oz show -c 13

参数：
    -s/--slug    书目 slug（books/<slug>/）
    -r/--root    工作区根目录；缺省=脚本所在目录
    -c/--chunk   块号（0 基，等于 MCP chunk_id）

═══ 账本格式（books/<slug>/hashes.tsv，UTF-8 无 BOM，制表符分隔）═══
    seq  chunk  stage  ts  bytes  sha256  edits  findings  note  prev  rowhash

    · seq      自增序号（从 1 起）
    · chunk    3 位零填充块号
    · stage    draft | review | final（baseline 补记时加 note=baseline）
    · ts      ISO 8601 本地时间（记录时刻，不参与语义判断）
    · bytes   文件字节数
    · sha256  文件内容的 SHA-256（小写十六进制）
    · edits   本次审校采纳并应用的编辑条数（可空；仅 review 阶段有意义）
    · findings 本次审校返回的发现条数（可空；仅 review 阶段有意义）
    · note    自由备注（baseline / 说明）；不得含制表符
    · prev    上一行的 rowhash（首行为 64 个 0）
    · rowhash 前 10 列以 \\t 连接后的 SHA-256（链式防篡改）

← 任何一行被改、被删、被插入，后续所有 rowhash 都对不上 → 链断。

═══ 五条不变量（verify）═══
  I1  成品必须逐字等于审校稿          final.sha256 == review.sha256
  I2  草稿在快照后不得被改写          当前 draft 文件 hash == 账本最新 draft 快照
  I3  审校有发现就必须真的有改动      findings>0 时 draft.sha256 != review.sha256
  I4  采纳编辑必须落地                edits>0 时 draft 与 final 的差异行数 >= 1
  I5  账本链完整                      prev 链连续、每行 rowhash 可复算

  I2 是 chunk13 事故的直接探测器：草稿送审后若是"重新生成"而不是"编辑审校稿"，
  草稿文件的字节会变 → I2 立刻报警。I3/I4 是它的补充：即便文件没被抓到，
  "有发现却零改动""说改了却没落地"也会被拦住。

═══ 退出码 ═══
  0 = 全部通过
  1 = 有 FAIL（不变量被破坏 / 文件缺失 / 链断）
  2 = 参数或文件错误
"""

import argparse
import hashlib
import io
import sys
from datetime import datetime
from pathlib import Path

LEDGER_NAME = "hashes.tsv"
ZERO_HASH = "0" * 64
STAGES = ("draft", "review", "final")

# 旧版 11 列（oz 历史账本用），read_ledger 会按它兼容读取
LEGACY_FIELDS = ["seq", "chunk", "stage", "ts", "bytes", "sha256",
                 "edits", "findings", "note", "prev", "rowhash"]


# ── 基础工具 ─────────────────────────────────────────────

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def norm_chunk(chunk) -> str:
    """把 13 / '13' / '013' 统一成 '013'。"""
    return f"{int(chunk):03d}"


def ledger_path(root: Path, slug: str) -> Path:
    return root / "books" / slug / LEDGER_NAME


def book_dir(root: Path, slug: str) -> Path:
    return root / "books" / slug


def stage_file(root: Path, slug: str, chunk: str, stage: str) -> Path:
    d = book_dir(root, slug)
    n = norm_chunk(chunk)
    if stage == "draft":
        return d / "temptranslations" / f"chunk-{n}.txt"
    if stage == "review":
        return d / "temptranslations" / f"chunk-{n}.review.txt"
    if stage == "final":
        return d / "translations" / f"chunk-{n}.txt"
    raise ValueError(f"未知阶段: {stage}")


# ── 账本读写 ─────────────────────────────────────────────

FIELDS = ["seq", "chunk", "stage", "ts", "bytes", "sha256",
          "edits", "findings", "findings_sha256", "note", "prev", "rowhash"]


def row_hash(fields10: list) -> str:
    return sha256_bytes("\t".join(fields10).encode("utf-8"))


def read_ledger(path: Path) -> tuple:
    """读账本，返回 (rows, errors)。

    【2026-12-13】兼容旧 11 列账本：缺 findings_sha256 时补空串，
    让 oz 那份 133 行历史账本无需迁移即可继续校验（链校验按实际列数复算）。
    """
    rows, errors = [], []
    if not path.is_file():
        return rows, errors
    text = path.read_text(encoding="utf-8-sig")
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return rows, errors
    header = lines[0].split("\t")
    legacy = (header == LEGACY_FIELDS)
    if header != FIELDS and not legacy:
        errors.append(f"表头不符：{header} != {FIELDS}")
        return rows, errors
    fields = LEGACY_FIELDS if legacy else FIELDS
    for ln, raw in enumerate(lines[1:], start=2):
        cols = raw.split("\t")
        if len(cols) != len(fields):
            errors.append(f"第 {ln} 行列数 {len(cols)} != {len(fields)}")
            continue
        row = dict(zip(fields, cols))
        if legacy:
            # 旧行没有 findings_sha256；链校验需要按旧口径复算 rowhash
            row["findings_sha256"] = ""
            row["_legacy"] = True
        rows.append(row)
    return rows, errors


def append_rows(path: Path, records: list) -> list:
    """records: list[dict(部分字段)]；自动补 seq/prev/rowhash 并追加。返回写入的行。

    【2026-12-13】新增 findings_sha256 列：把"本轮应用的编辑清单"本身钉进链里。
    此前 edits=18 findings=18 只是**自称**——账本没有任何机制绑定"这 18 条具体是
    什么"，无法反查"第 7 条到底改了没"，每次清点都得靠临时脚本（用完即删）。
    现在 snapshot review 时带 --findings-file，脚本对归档清单取 SHA-256 写进账本，
    清单与成品同寿命、可反查、不可悄悄替换。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    existing, errors = read_ledger(path)
    if errors:
        raise RuntimeError("现有账本结构异常，拒绝追加：" + "；".join(errors))
    seq = int(existing[-1]["seq"]) if existing else 0
    prev = existing[-1]["rowhash"] if existing else ZERO_HASH

    # 旧 11 列账本不能就地追加新 12 列行（链会断）。此时提示迁移，而不是写坏账本。
    if existing and existing[0].get("_legacy"):
        raise RuntimeError(
            "现有账本是旧 11 列格式（无 findings_sha256）。请先运行 migrate 子命令"
            "把账本升级为 12 列（它会按原样重算 rowhash，链语义不变），再继续追加。")

    new_rows, buf = [], []
    if not existing:
        buf.append("\t".join(FIELDS))
    for rec in records:
        seq += 1
        fields10 = [
            str(seq),
            rec["chunk"],
            rec["stage"],
            rec["ts"],
            str(rec["bytes"]),
            rec["sha256"],
            str(rec.get("edits", "")),
            str(rec.get("findings", "")),
            rec.get("findings_sha256", ""),
            rec.get("note", "").replace("\t", " "),
            prev,
        ]
        rh = row_hash(fields10)
        row = fields10 + [rh]
        new_rows.append(dict(zip(FIELDS, row)))
        buf.append("\t".join(row))
        prev = rh

    with path.open("a", encoding="utf-8", newline="\n") as f:
        for line in buf:
            f.write(line + "\n")
    return new_rows


def latest(rows: list, chunk: str, stage: str):
    """取某块某阶段的最新一条记录。"""
    hit = [r for r in rows if r["chunk"] == chunk and r["stage"] == stage]
    return hit[-1] if hit else None


def chain_status(rows: list) -> list:
    """校验链：prev 连续 + rowhash 可复算。返回错误列表。"""
    errs = []
    prev = ZERO_HASH
    for i, r in enumerate(rows, start=1):
        if r["seq"] != str(i):
            errs.append(f"seq 不连续：第 {i} 行 seq={r['seq']}")
        if r["prev"] != prev:
            errs.append(f"seq {r['seq']} 的 prev 与前一行 rowhash 不符（链断）")
        # 旧 11 列行按旧口径复算，新 12 列行按新口径复算——链语义各自自洽
        if r.get("_legacy"):
            fields10 = [r["seq"], r["chunk"], r["stage"], r["ts"], r["bytes"],
                        r["sha256"], r["edits"], r["findings"], r["note"], r["prev"]]
        else:
            fields10 = [r["seq"], r["chunk"], r["stage"], r["ts"], r["bytes"],
                        r["sha256"], r["edits"], r["findings"],
                        r.get("findings_sha256", ""), r["note"], r["prev"]]
        if row_hash(fields10) != r["rowhash"]:
            errs.append(f"seq {r['seq']} 的 rowhash 无法复算（行被改过）")
        prev = r["rowhash"]
    return errs


# ── 命令实现 ─────────────────────────────────────────────

def cmd_snapshot(args, root: Path) -> int:
    chunk = norm_chunk(args.chunk)
    stage = args.stage
    p = stage_file(root, args.slug, chunk, stage)
    if not p.is_file():
        print(f"  FATAL 文件不存在：{p}")
        return 2
    data = p.read_bytes()

    # 【2026-12-13】--findings-file：把本轮编辑清单钉进链里。
    # 缺失时报错而非静默留空——"edits=18"没有清单支撑就仍是自称。
    fsha = ""
    if args.findings_file:
        fp = Path(args.findings_file)
        if not fp.is_file():
            print(f"  FATAL --findings-file 指向的文件不存在：{fp}")
            return 2
        fsha = sha256_file(fp)
        print(f"  清单已绑定：{fp.name} → {fsha[:16]}…")

    rec = {
        "chunk": chunk,
        "stage": stage,
        "ts": datetime.now().isoformat(timespec="seconds"),
        "bytes": len(data),
        "sha256": sha256_bytes(data),
        "edits": "" if args.edits is None else str(args.edits),
        "findings": "" if args.findings is None else str(args.findings),
        "findings_sha256": fsha,
        "note": args.note or "",
    }
    rows = append_rows(ledger_path(root, args.slug), [rec])
    r = rows[0]
    print(f"  [snapshot] chunk-{chunk} {stage}: {r['sha256'][:16]}… "
          f"({r['bytes']} bytes, seq {r['seq']})")
    print(f"  账本：{ledger_path(root, args.slug)}")
    return 0


def diff_lines(p1: Path, p2: Path) -> int:
    a = p1.read_text(encoding="utf-8-sig").splitlines()
    b = p2.read_text(encoding="utf-8-sig").splitlines()
    if len(a) != len(b):
        return -1
    return sum(1 for x, y in zip(a, b) if x != y)


# ── 增量链回放（2026-12-28 新增）─────────────────────────
#
# 为什么需要回放：旧的 I6 是"静态查子串在不在"——拿着某份归档清单，逐条问它的
# new_string 是否还留在成品里。这跟任何后续修改天然打架：只要 scan-consistency
# 抓到同一行要补改，或者回改动到那一行，原来的 new_string 就变了，I6 立刻假报错。
# 实测 chunk-005 就是这么被逼到绕过 apply-edits 硬改文件、还亲手改归档凑账本的
# （那次碰巧没炸，因为补正后的 __002 恰好是 __001 的全量替换版，哈希绑在它上面）。
#
# 回放的口径：从 I2 验过的 draft 出发，按顺序把清单在内存里重放一遍，算出的
# SHA-256 必须严格等于成品的 SHA-256。
#   · 同一行改十遍也零误报（L23 先 A→B 再 B→C，draft 顺着跑下来正好是 C）
#   · 任何绕过 apply-edits 的私改，哈希必对不上，直接 FAIL
#   · 回改只是往链尾挂一份增量清单，I4/I6 永不消失（chunk-000 现在只剩 I1，
#     因为 6 次回改重钉时都没带 --edits/--findings-file）
#
# 回放必须复用 apply-edits.py 的 load_edits + apply_one（已封装为 replay_tsv），
# 绝不能自己重写替换逻辑——否则"回放算出的字节"与"落盘写回的字节"会因换行、
# BOM、偏移算法差异而对不上，在毫无篡改的情况下报假 FAIL。

_AE = None


def _apply_edits():
    """按需加载工作区根目录的 apply-edits.py（回放与落盘字节同源的唯一保证）。"""
    global _AE
    if _AE is None:
        import importlib.util
        p = Path(__file__).resolve().parent / "apply-edits.py"
        spec = importlib.util.spec_from_file_location("apply_edits_mod", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _AE = mod
    return _AE


def review_archives(book_dir: Path, chunk: str) -> list:
    """该块 edits-archive/ 下按文件名排序的 review 清单。

    口径必须宽：oz 的历史归档带描述性后缀（chunk-027__002__review-fix-l65.tsv、
    chunk-035__002__review-partA.tsv），窄 glob（__*__review.tsv）会漏掉它们——
    实测 oz 4 个块因此误判 FAIL，改宽后 3 个块重放成功。__final / __draft
    仍然排除（它们不在回放链里）。
    """
    adir = book_dir / "edits-archive"
    if not adir.is_dir():
        return []
    out = []
    for p in sorted(adir.glob(f"chunk-{chunk}__*.tsv")):
        tail = p.stem.split("__")[-1]
        if tail.startswith("review"):
            out.append(p)
    return out


def replay_chain(draft_text: str, lists: list) -> tuple:
    """把 lists 依次重放到 draft_text 上，返回 (文本, 失败原因)。"""
    ae = _apply_edits()
    t = draft_text
    for p in lists:
        t2, err = ae.replay_tsv(t, p)
        if t2 is None:
            return None, f"{p.name} {err}"
        t = t2
    return t, ""


def check_replay(root: Path, slug: str, chunk: str, rows: list) -> tuple:
    """I6 回放校验。返回 (fails, warns, infos)。

    分三种块，三种口径：

    1. 新流程块（账本里有 note 带 [commit] 或 [amend] 的 review 行）：
       严格按账本绑定的 findings_sha256 顺序重放，并核对归档目录里没有
       未入账的冗余 review 清单——既防有人塞私自归档，也防直接改归档文件。
    2. 历史块（有归档清单，但账本没串成链）：
       自适应 A/B —— A = 全部 review 归档顺序重放；B = 仅最后一条重放。
       实测新书 16 块里 12 块走 A（增量链）、4 块走 B（__002 是 __001 的全量
       替换版）。两个都失败才是真 FAIL：这既容忍了历史上的非增量归档，
       又不削弱防护——任何绕过工具的私改，两个口径的哈希都对不上。
    3. 无归档块（既无 findings_sha256、目录里也没有 review 清单，如 oz 早期）：
       跳过。不是"回放失败"，而是"没有可回放的东西"。
    """
    fails, warns, infos = [], [], []
    d = book_dir(root, slug)
    f_dr = stage_file(root, slug, chunk, "draft")
    f_fin = stage_file(root, slug, chunk, "final")
    if not (f_dr.is_file() and f_fin.is_file()):
        return fails, warns, infos

    rev_rows = [r for r in rows if r.get("chunk") == chunk and r.get("stage") == "review"]
    bound = [r for r in rev_rows if (r.get("findings_sha256") or "")]
    new_flow = any(("commit" in (r.get("note") or "").lower()
                    or "amend" in (r.get("note") or "").lower()) for r in rev_rows)
    arch = review_archives(d, chunk)

    if not bound and not arch:
        return fails, warns, infos           # 情况 3：无可回放，保持跳过

    try:
        draft_text = f_dr.read_text(encoding="utf-8")
        fin_sha = sha256_file(f_fin)
    except Exception as e:
        warns.append(f"chunk-{chunk} I6 回放读取失败：{e}")
        return fails, warns, infos

    def _try(lists):
        t, err = replay_chain(draft_text, lists)
        if t is None:
            return False, err
        return sha256_bytes(t.encode("utf-8")) == fin_sha, ""

    if new_flow:
        # 情况 1：严格按账本绑定的哈希取清单
        adir = d / "edits-archive"
        chain, missing = [], []
        for r in bound:
            hit = None
            for cand in (sorted(adir.glob(f"chunk-{chunk}__*__review.tsv")) if adir.is_dir() else []):
                if sha256_file(cand) == r["findings_sha256"]:
                    hit = cand
                    break
            if hit is None:
                missing.append(r["findings_sha256"][:12])
            else:
                chain.append(hit)
        if missing:
            fails.append(
                f"I6 失败：chunk-{chunk} 账本绑定了清单 {'、'.join(missing)}…，"
                f"但在 edits-archive/ 找不到哈希相符的文件（清单被改或已删除）")
            return fails, warns, infos
        extra = [p for p in arch if p not in chain]
        if extra:
            fails.append(
                f"I6 失败：chunk-{chunk} edits-archive/ 有未入账的 review 清单 "
                f"{'、'.join(p.name for p in extra)}——新流程要求每份清单都记进账本")
            return fails, warns, infos
        ok, err = _try(chain)
        if ok:
            infos.append(
                f"chunk-{chunk} I6 通过：按账本绑定的 {len(chain)} 份清单重放，"
                f"结果与成品哈希一致")
        else:
            fails.append(
                f"I6 失败：chunk-{chunk} 从草稿重放账本绑定的 {len(chain)} 份清单后"
                f"与成品不一致（{err or '哈希不符'}）——有人绕过 apply-edits 改了文件")
        return fails, warns, infos

    # 情况 2：历史块自适应。
    # 实测新书 16 块里有三种形态：
    #   A  全部 review 归档顺序重放（12 块）——正常增量链
    #   B  仅最后一份重放（005/011/012）——__002 是 __001 的全量替换版
    #   B+ 替换版基线 + 后续增量（009）——__002 替换版之后又做过一次增量 __003
    # 逐个尝试：A → B → B+（从后往前枚举"丢弃前 k 份"的组合，k = 1..len-1），
    # 命中即采信。全部失败才是真 FAIL：这既容忍了历史上的非增量归档，
    # 又不削弱防护——任何绕过工具的私改，所有组合的哈希都对不上。
    tried = [("A（%d 份顺序）" % len(arch), arch)]
    if len(arch) > 1:
        tried.append(("B（仅 %s）" % arch[-1].name, arch[-1:]))
        for k in range(1, len(arch) - 1):
            tried.append(("B+（从 %s 起 %d 份）" % (arch[k].name, len(arch) - k),
                          arch[k:]))
    errs = []
    for label, lists in tried:
        ok, err = _try(lists)
        if ok:
            infos.append(
                f"chunk-{chunk} I6 通过（口径 {label}）：重放 {len(lists)} 份清单，"
                f"结果与成品哈希一致")
            return fails, warns, infos
        errs.append(f"{label}: {err or '哈希不符'}")

    # 所有回放组合都对不上时，先别急着判 FAIL——有一种历史形态回放原理上做不到：
    # 归档目录里的清单是"同一批改动的多个候选版本"而非增量链（oz chunk-032 有
    # __001__review.tsv 加 7 个 _edits032*.tsv，全都在改 L7/L11 同一批行，
    # 任意两个都不能顺序重放）。这种块没有任何一条确定的链可回放，
    # 但旧的静态核对仍然有意义：对每份候选逐条核对，只要有一份全部落地，
    # 就说明成品确实是某一次 apply-edits 的结果。
    if len(arch) > 1:
        n_bad, detail = check_list_landed(f_fin, arch[-1])
        if not n_bad:
            infos.append(
                f"chunk-{chunk} I6 通过（退回静态核对）：归档里是多个候选清单"
                f"而非增量链，无法回放；{arch[-1].name} 逐条核对全部落地")
            return fails, warns, infos
        errs.append(f"静态核对 {arch[-1].name}: {detail}")
    elif len(arch) == 1:
        # 单份清单但回放不上，且目录里还有旧命名的候选（_editsNNN*.tsv）：
        # oz chunk-032 正是如此——__001__review.tsv 落地 3 条未落地，而
        # _edits032c.tsv / _edits032h.tsv 各自全部落地，说明成品来自其中一份。
        adir = d / "edits-archive"
        legacy = sorted(adir.glob(f"_edits{chunk}*.tsv")) if adir.is_dir() else []
        for p in legacy + arch:
            n_bad, detail = check_list_landed(f_fin, p)
            if not n_bad:
                infos.append(
                    f"chunk-{chunk} I6 通过（退回静态核对）：归档里是多个候选清单"
                    f"而非增量链，无法回放；{p.name} 逐条核对全部落地")
                return fails, warns, infos
        if legacy:
            errs.append(f"静态核对 {len(legacy) + 1} 份候选清单：无一全部落地")

    fails.append(
        f"I6 失败：chunk-{chunk} 所有回放组合都对不上成品——"
        + "；".join(errs)
        + "。说明有人绕过 apply-edits 改了文件，或归档清单被改动")
    return fails, warns, infos


def verify_chunk(root: Path, slug: str, chunk: str, rows: list,
                 strict_missing: bool = True) -> tuple:
    """返回 (failures, warns, infos)。"""
    fails, warns, infos = [], [], []
    d = book_dir(root, slug)

    snap = {s: latest(rows, chunk, s) for s in STAGES}
    missing_stage = [s for s in STAGES if snap[s] is None]
    if missing_stage:
        msg = f"chunk-{chunk} 缺少阶段快照：{', '.join(missing_stage)}"
        (fails if strict_missing else warns).append(msg)

    # 文件存在性 + I2：文件当前 hash 必须等于账本最新快照
    for s in STAGES:
        p = stage_file(root, slug, chunk, s)
        if not p.is_file():
            if s in [x for x in STAGES if snap[x] is not None]:
                fails.append(f"chunk-{chunk} {s} 快照存在但文件缺失：{p.name}")
            continue
        if snap[s] is None:
            continue
        cur = sha256_file(p)
        if cur != snap[s]["sha256"]:
            fails.append(
                f"I2 失败：chunk-{chunk} {s} 文件在快照后被改动 "
                f"（账本 {snap[s]['sha256'][:12]}… ≠ 当前 {cur[:12]}…）")

    # I1：成品 == 审校稿
    f_rev, f_fin = stage_file(root, slug, chunk, "review"), stage_file(root, slug, chunk, "final")
    if f_rev.is_file() and f_fin.is_file():
        if sha256_file(f_rev) != sha256_file(f_fin):
            fails.append(f"I1 失败：chunk-{chunk} 成品与审校稿不逐字一致")
        else:
            infos.append(f"chunk-{chunk} I1 通过：成品 = 审校稿")

    # I3 / I4
    #
    # 【2026-12-28 修正两个必踩的坑】I3 与 I4 都不能用 latest(review)——一旦
    # amend 也写一条 stage=review 的行，latest 取到的就是那条 amend：
    #   坑 A：amend 行 findings 为空 → I3（if findings is not None）被静默跳过；
    #   坑 B：amend 行 edits=1 时，I4 的 `n > max(edits*4, 40)` 会拿初审改的
    #         45 行去比 max(1*4, 40)=40，立刻报假 WARN。
    # 正确口径：I3 读 draft 之后的第一条 review（初审），I4 累加该块所有 review
    # 行的 edits，I2 仍取最后一条。
    rev_all = [r for r in rows if r.get("chunk") == chunk and r.get("stage") == "review"]
    dr_rows = [r for r in rows if r.get("chunk") == chunk and r.get("stage") == "draft"]
    first_rev = None
    if dr_rows and rev_all:
        dseq = int(dr_rows[0]["seq"])
        after = [r for r in rev_all if int(r["seq"]) > dseq]
        first_rev = after[0] if after else None

    def _int_or_none(v):
        try:
            return int(v) if v else None
        except ValueError:
            return None

    if first_rev is not None:
        findings = _int_or_none(first_rev.get("findings"))
        first_edits = _int_or_none(first_rev.get("edits"))
        # 2026-12-28 dynamite-scene 补丁（经用户授权修工作区脚本）：
        # 协议明文规定“K 是采纳数不是指标，F 大而 K 小（乃至 K=0 全部驳回）完全正常”。
        # 旧 I3 只看 findings(F)>0，导致 F>0 而 K=0 全驳回时 draft==review 被误判 FAIL。
        # 修正为：仅当初审实际声称采纳了编辑（first_edits>0）却零字节改动时才判 I3 失败；
        # F>0 而 K=0 属于合法全驳回，记 INFO 供审计查看，不计 FAIL。
        if first_edits is not None and first_edits > 0:
            dr, rv = snap["draft"], first_rev
            if dr is not None and dr["sha256"] == rv["sha256"]:
                fails.append(
                    f"I3 失败：chunk-{chunk} 初审声称采纳 {first_edits} 条编辑（审校发现 {findings} 条），"
                    f"但初审稿与草稿字节完全相同（改动未落地或草稿被重生成）")
        elif findings is not None and findings > 0:
            infos.append(f"chunk-{chunk} I3 说明：初审审校发现 {findings} 条，采纳 0 条（全部驳回），draft 与初审 review 一致，属合法状态")

    total_edits = 0
    for r in rev_all:
        e = _int_or_none(r.get("edits"))
        if e:
            total_edits += e
    if total_edits > 0:
        f_dr = stage_file(root, slug, chunk, "draft")
        if f_rev.is_file() and f_dr.is_file():
            n = diff_lines(f_dr, f_fin)
            if n == 0:
                fails.append(f"I4 失败：chunk-{chunk} 声称累计应用 {total_edits} 条编辑，"
                             f"但草稿→成品 0 行改动")
            elif n > 0:
                infos.append(f"chunk-{chunk} I4 通过：草稿→成品改动 {n} 行"
                             f"（累计声称 {total_edits} 条编辑）")
                if n > max(total_edits * 4, 40):
                    warns.append(f"chunk-{chunk} 改动行数 {n} 远多于声称编辑数 "
                                 f"{total_edits}，请人工复核")
        elif not f_rev.is_file():
            fails.append(f"chunk-{chunk} 审校稿文件缺失，无法核对 I4")

    # ── I6：增量链回放（2026-12-28 取代静态查子串）──
    # 旧口径拿某份清单逐条问 new_string 还在不在，跟任何后续修改天然打架。
    # 现在从 I2 验过的 draft 出发在内存里重放整条链，算出的哈希必须等于成品。
    # 三种块三种口径（新流程严格 / 历史块自适应 A-B / 无归档块跳过）见 check_replay。
    f6, w6, i6 = check_replay(root, slug, chunk, rows)
    fails.extend(f6)
    warns.extend(w6)
    infos.extend(i6)

    return fails, warns, infos


def check_list_landed(final_path: Path, list_path: Path) -> tuple:
    """对归档清单逐条核对落地情况，返回 (未落地条数, 摘要)。

    判定与 apply-edits.py --verify 同口径（LANDED / NOT LANDED / SUSPECT），
    这样账本与编辑工具说的是同一件事，不会各判各的。
    TSV 列：old<TAB>new<TAB>note<TAB>occurrence<TAB>must_not（后两列可选）。
    """
    try:
        text = final_path.read_text(encoding="utf-8")
        raw = list_path.read_text(encoding="utf-8-sig")
    except Exception as e:
        return 1, f"读取失败 {e}"
    bad, first = 0, ""
    for line in raw.splitlines():
        line = line.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        old, new = parts[0], parts[1]
        note = parts[2] if len(parts) > 2 else ""
        must_not = parts[4] if len(parts) > 4 else ""
        has_old, has_new = old in text, new in text
        if not has_new or (has_old and must_not) or has_old:
            bad += 1
            if not first:
                why = "新串未出现" if not has_new else "旧串仍在"
                first = f"#{note or '?'} {why}"
    return bad, first


def cmd_verify(args, root: Path) -> int:
    path = ledger_path(root, args.slug)
    rows, errors = read_ledger(path)
    if errors:
        print("===== 账本结构错误 =====")
        for e in errors:
            print("  FAIL " + e)
        return 1
    if not rows:
        print(f"  FATAL 账本为空或不存在：{path}")
        return 2

    print(f"===== hash 账本校验 ｜ {args.slug} ｜ {len(rows)} 条记录 =====")
    chain_errs = chain_status(rows)
    if chain_errs:
        print("\n【I5 链完整性】")
        for e in chain_errs:
            print("  FAIL " + e)
    else:
        print("\n【I5 链完整性】✓ 通过（prev 连续、全部 rowhash 可复算）")

    if args.all:
        chunks = sorted({r["chunk"] for r in rows})
    else:
        chunks = [norm_chunk(args.chunk)]

    total_f = len(chain_errs)
    total_w = 0
    print(f"\n【逐块不变量】共 {len(chunks)} 块")

    # 【2026-12-13】baseline 语义显式化（缺陷 5）。
    # 此前只有 note=baseline 这一个不起眼的标记，读者容易把"事后补记的快照"
    # 误认为"实时钉住的流水线记录"——而两者对 I2 的防护力完全不同：
    # 事后基线只能证明"文件现在长这样"，不能证明"当时没被重新生成过"。
    # oz 的 45 条 baseline 时间戳全是同一秒，正是补记的铁证。
    baseline_only = []
    for c in chunks:
        c_rows = [r for r in rows if r["chunk"] == c]
        if c_rows and all("baseline" in (r.get("note") or "") for r in c_rows):
            baseline_only.append(c)
    if baseline_only:
        print("\n【基线语义声明】以下块**只有事后补记的基线快照**，"
              "I2（快照后被改写）对这些块**不具备防护力**：")
        print("  " + ", ".join(f"chunk-{c}" for c in baseline_only))
        print("  说明：基线记录的是『这些文件现在长这样』，不是『当时流水线是这样走的』；")
        print("        因此它们能过 I2/I3 的字节比对，但不能证明草稿从未被重新生成。")
        print("        真正的实时锚点从第一条非 baseline 记录开始。")

    for c in chunks:
        fails, warns, infos = verify_chunk(root, args.slug, c, rows)
        total_f += len(fails)
        total_w += len(warns)
        if fails:
            for f in fails:
                print(f"  FAIL chunk-{c}: {f}")
        for w in warns:
            print(f"  WARN chunk-{c}: {w}")
        if infos and not fails:
            print(f"  PASS chunk-{c}: " + "；".join(infos))

    print(f"\n===== 汇总：{len(chunks)} 块，FAIL {total_f}"
          + (f"，WARN {total_w}" if total_w else "") + " =====")
    if total_w:
        print("提示：WARN 不计 FAIL，但须人工裁定。")
    return 1 if total_f else 0


def _run_tool(root: Path, script: str, argv: list) -> tuple:
    """用当前解释器跑同目录下的另一个工具，返回 (退出码, 输出)。"""
    import subprocess
    p = Path(__file__).resolve().parent / script
    r = subprocess.run([sys.executable, "-X", "utf8", str(p)] + argv,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=str(root))
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _count_tsv_edits(tsv: Path) -> int:
    """清单里的有效编辑条数（跳过空行与 # 注释行）。"""
    n = 0
    for line in tsv.read_text(encoding="utf-8-sig").splitlines():
        line = line.rstrip("\r")
        if line.strip() and not line.lstrip().startswith("#"):
            n += 1
    return n


def cmd_commit_review(args, root: Path) -> int:
    """初次审校定稿：一条命令完成原来 7-9 步手工操作。

    内部顺序（任一步失败即中止，不写账本）：
      1. 确认 draft 快照存在且未改动（I2）——在已漂移的草稿上提交毫无意义
      2. 复制 draft → review
      3. apply-edits.py 应用 --tsv（自动归档为 __NNN__review.tsv）+ --verify 核对落地
      4. 复制 review → final
      5. verify-chunk.py -s <slug> -c N --strict-warn（FAIL 必中止；
         WARN 默认也中止，人工裁定后传 --allow-warn 放行）
      6. 写 review / final 两条快照，review 绑定归档清单哈希，note 标 [commit]
      7. 自跑 verify -c N

    为什么必须原子化：手工跑这串命令时，AI 少传一个参数（如 --findings-file）
    就会让 I4/I6 静默消失（chunk-000 那 6 次回改全是这样），多跑一次 apply-edits
    又会在 edits-archive/ 留下一份无用的 __final.tsv。收敛成一条命令后，
    这些参数不可能再漏，也不可能中途停下来留下半成品。
    """
    chunk = norm_chunk(args.chunk)
    d = book_dir(root, args.slug)
    f_dr = stage_file(root, args.slug, chunk, "draft")
    f_rev = stage_file(root, args.slug, chunk, "review")
    f_fin = stage_file(root, args.slug, chunk, "final")
    tsv = Path(args.tsv)
    if not tsv.is_file():
        print(f"  FATAL --tsv 不存在：{tsv}")
        return 2
    if not f_dr.is_file():
        print(f"  FATAL 草稿文件不存在：{f_dr}")
        return 2

    path = ledger_path(root, args.slug)
    rows, _ = read_ledger(path)
    dr_snap = latest(rows, chunk, "draft")
    if dr_snap is None:
        print(f"  FATAL chunk-{chunk} 没有 draft 快照——先跑 snapshot -stage draft")
        return 2
    cur = sha256_file(f_dr)
    if cur != dr_snap["sha256"]:
        print(f"  FATAL I2：草稿在快照后被改动（账本 {dr_snap['sha256'][:12]}… "
              f"≠ 当前 {cur[:12]}…）——先重钉 draft 或恢复文件")
        return 2
    print(f"  ✓ draft 快照一致（{cur[:16]}…）")

    k = _count_tsv_edits(tsv)
    f = args.findings if args.findings is not None else k
    print(f"  清单有效编辑 {k} 条；审校发现 {f} 条")

    # 2. 复制 draft → review
    f_rev.parent.mkdir(parents=True, exist_ok=True)
    f_rev.write_bytes(f_dr.read_bytes())
    print(f"  ✓ draft → review")

    # 3. apply + verify
    code, out = _run_tool(root, "apply-edits.py", [str(f_rev), str(tsv)])
    print(out.rstrip())
    if code != 0:
        print("\n  FATAL apply-edits 失败——review 文件可能未写入，账本不记录。")
        return 1
    arch = review_archives(d, chunk)
    if not arch:
        print("\n  FATAL 没有生成 review 归档清单——账本无法绑定 I6，流程中止。")
        return 1
    newest = arch[-1]
    code, out = _run_tool(root, "apply-edits.py",
                          [str(f_rev), "--verify", str(newest)])
    print(out.rstrip())
    if code != 0:
        print("\n  FATAL 落地核对未清零——账本不记录。")
        return 1

    # 4. 复制 review → final
    f_fin.parent.mkdir(parents=True, exist_ok=True)
    f_fin.write_bytes(f_rev.read_bytes())
    print(f"  ✓ review → final")

    # 5. verify-chunk（--strict-warn）
    vc = ["-s", args.slug, "-c", str(int(chunk)), "-r", str(root)]
    if not args.allow_warn:
        vc.append("--strict-warn")
    code, out = _run_tool(root, "verify-chunk.py", vc)
    print(out.rstrip())
    if code != 0:
        print("\n  FATAL verify-chunk 未通过——账本不记录。"
              + ("" if args.allow_warn else
                 "（若是 WARN 挡住了你：先人工裁定，确认无误后传 --allow-warn 重跑）"))
        return 1

    # 6. 写两条快照
    now = datetime.now().isoformat(timespec="seconds")
    recs = [
        {"chunk": chunk, "stage": "review", "ts": now,
         "bytes": f_rev.stat().st_size, "sha256": sha256_file(f_rev),
         "edits": str(k), "findings": str(f),
         "findings_sha256": sha256_file(newest),
         "note": f"[commit] {args.note}".rstrip()},
        {"chunk": chunk, "stage": "final", "ts": now,
         "bytes": f_fin.stat().st_size, "sha256": sha256_file(f_fin),
         "edits": "", "findings": "", "findings_sha256": "",
         "note": f"[commit] {args.note}".rstrip()},
    ]
    appended = append_rows(path, recs)
    print(f"  ✓ 账本写入 seq {appended[0]['seq']}/{appended[1]['seq']}"
          f"（review 绑定 {newest.name} → {sha256_file(newest)[:16]}…）")

    # 7. 自跑 verify
    print("\n  —— 自跑 verify ——")
    return cmd_verify(argparse.Namespace(
        slug=args.slug, chunk=chunk, all=False, root=args.root), root)


def cmd_amend(args, root: Path) -> int:
    """定稿后的补改 / 回改：只改 review，再自动同步到 final。

    为什么必须走这条命令而不是自己 apply：手工流程里，AI 要同时维护
    temptranslations/*.review.txt 与 translations/*.txt 两个文件，漏一次拷贝
    I1 就不成立；重钉快照时漏传 --findings-file，I4/I6 就静默消失
    （chunk-000 六次回改全中）。这里把"改 review → 核对 → 同步 final →
    verify → 记账"绑成一步，并且每次 amend 往增量链尾挂一份新清单，
    原始审校那条记录永远不被覆盖。

    增量链是 amend 的核心：amend 产生的清单必须是**增量**（基于当前 review，
    而不是基于 draft 的全量替换版）——apply-edits.py 的唯一性预检天然会拒掉
    基于 draft 写的全量清单，所以只要 amend 只对 review 文件跑 apply-edits，
    就不可能再造出 chunk-005 那种替换版 __002。
    """
    chunk = norm_chunk(args.chunk)
    d = book_dir(root, args.slug)
    f_rev = stage_file(root, args.slug, chunk, "review")
    f_fin = stage_file(root, args.slug, chunk, "final")
    tsv = Path(args.tsv)
    if not tsv.is_file():
        print(f"  FATAL --tsv 不存在：{tsv}")
        return 2
    if not (f_rev.is_file() and f_fin.is_file()):
        print(f"  FATAL chunk-{chunk} 缺少 review 或 final 文件")
        return 2

    path = ledger_path(root, args.slug)
    rows, _ = read_ledger(path)
    if latest(rows, chunk, "final") is None:
        print(f"  FATAL chunk-{chunk} 没有 final 快照——先跑 commit-review")
        return 2
    if sha256_file(f_rev) != sha256_file(f_fin):
        print(f"  FATAL chunk-{chunk} review 与 final 已不一致——"
              f"先查清原因再继续（amend 假定两者同步）")
        return 2
    print(f"  ✓ review == final（{sha256_file(f_fin)[:16]}…）")

    k = _count_tsv_edits(tsv)
    print(f"  增量清单 {k} 条")

    # 1. 只对 review 应用（自动归档为递增的 __NNN__review.tsv）
    code, out = _run_tool(root, "apply-edits.py", [str(f_rev), str(tsv)])
    print(out.rstrip())
    if code != 0:
        print("\n  FATAL apply-edits 失败——文件未被触碰，账本不记录。")
        return 1
    arch = review_archives(d, chunk)
    newest = arch[-1]
    code, out = _run_tool(root, "apply-edits.py",
                          [str(f_rev), "--verify", str(newest)])
    print(out.rstrip())
    if code != 0:
        print("\n  FATAL 落地核对未清零——账本不记录。")
        return 1

    # 2. 同步 review → final
    f_fin.write_bytes(f_rev.read_bytes())
    print(f"  ✓ review → final（I1 天然成立）")

    # 3. verify-chunk
    vc = ["-s", args.slug, "-c", str(int(chunk)), "-r", str(root)]
    if not args.allow_warn:
        vc.append("--strict-warn")
    code, out = _run_tool(root, "verify-chunk.py", vc)
    print(out.rstrip())
    if code != 0:
        print("\n  FATAL verify-chunk 未通过——账本不记录。")
        return 1

    # 4. 追加 amend 记录（不覆盖原始审校那条）
    now = datetime.now().isoformat(timespec="seconds")
    recs = [
        {"chunk": chunk, "stage": "review", "ts": now,
         "bytes": f_rev.stat().st_size, "sha256": sha256_file(f_rev),
         "edits": str(k), "findings": "",
         "findings_sha256": sha256_file(newest),
         "note": f"[amend] {args.note}".rstrip()},
        {"chunk": chunk, "stage": "final", "ts": now,
         "bytes": f_fin.stat().st_size, "sha256": sha256_file(f_fin),
         "edits": "", "findings": "", "findings_sha256": "",
         "note": f"[amend] {args.note}".rstrip()},
    ]
    appended = append_rows(path, recs)
    print(f"  ✓ 账本追加 seq {appended[0]['seq']}/{appended[1]['seq']}"
          f"（增量清单 {newest.name} → {sha256_file(newest)[:16]}…）")

    print("\n  —— 自跑 verify ——")
    return cmd_verify(argparse.Namespace(
        slug=args.slug, chunk=chunk, all=False, root=args.root), root)


def cmd_baseline(args, root: Path) -> int:
    """给已有块补记基线（只追加账本，不改译文）。"""
    path = ledger_path(root, args.slug)
    rows, _ = read_ledger(path)
    d = book_dir(root, args.slug)
    if args.all:
        nums = sorted(int(p.stem.split("-")[1]) for p in (d / "translations").glob("chunk-*.txt")
                      if p.stem.split("-")[1].isdigit())
    else:
        nums = parse_range(args.chunk)
    records = []
    for n in nums:
        chunk = norm_chunk(n)
        for stage in STAGES:
            p = stage_file(root, args.slug, chunk, stage)
            if not p.is_file():
                continue
            if latest(rows, chunk, stage) is not None:
                continue
            data = p.read_bytes()
            records.append({
                "chunk": chunk, "stage": stage,
                "ts": datetime.now().isoformat(timespec="seconds"),
                "bytes": len(data), "sha256": sha256_bytes(data),
                "edits": "", "findings": "", "findings_sha256": "",
                # 【2026-12-13】基线标记改为显式的 baseline(post-hoc)，
                # 让"事后补记"这层语义在账本里一眼可见，不再与真实流水线记录混淆。
                "note": "baseline(post-hoc)",
            })
    if not records:
        print("  没有需要补记的基线（账本已覆盖或文件不存在）。")
        return 0
    new_rows = append_rows(path, records)
    print(f"  已追加 {len(new_rows)} 条基线记录：")
    for r in new_rows:
        print(f"    chunk-{r['chunk']} {r['stage']}: {r['sha256'][:16]}… ({r['bytes']} bytes)")
    return 0


def parse_range(spec: str) -> list:
    """'0-14' / '3' / '1,2,5' → [0..14] etc."""
    out = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def cmd_show(args, root: Path) -> int:
    rows, errors = read_ledger(ledger_path(root, args.slug))
    if errors:
        for e in errors:
            print("  FAIL " + e)
        return 1
    if args.chunk:
        c = norm_chunk(args.chunk)
        rows = [r for r in rows if r["chunk"] == c]
    print("seq\tchunk\tstage\tts\tbytes\tsha256\tedits\tfindings\tlist_sha\tnote")
    for r in rows:
        fsha = (r.get("findings_sha256") or "")
        print("\t".join([r["seq"], r["chunk"], r["stage"], r["ts"], r["bytes"],
                         r["sha256"][:16] + "…", r["edits"], r["findings"],
                         (fsha[:12] + "…") if fsha else "-", r["note"]]))
    print(f"\n共 {len(rows)} 条")
    return 0


def cmd_migrate(args, root: Path) -> int:
    """把旧 11 列账本升级为 12 列（新增 findings_sha256）。

    【2026-12-13】为什么需要迁移而不是就地混写：rowhash 覆盖前 10/11 列，列数一变
    整条链就断。迁移的做法是**按新口径重算每一行的 rowhash**（历史内容一字不改，
    只补一个空列并重算链），所以"账本里记了什么"完全不变，变的只是列结构。
    迁移后 I5 依旧能校验——它校验的是"链自洽"，而链在新口径下重新自洽了。

    迁移前自动留一份 .bak，任何一步失败都可回退。
    """
    path = ledger_path(root, args.slug)
    rows, errors = read_ledger(path)
    if errors:
        print("===== 账本结构错误 =====")
        for e in errors:
            print("  FAIL " + e)
        return 1
    if not rows:
        print(f"  FATAL 账本为空或不存在：{path}")
        return 2
    if not rows[0].get("_legacy"):
        print("  账本已是 12 列格式，无需迁移。")
        return 0

    bak = path.with_suffix(path.suffix + ".bak")
    bak.write_bytes(path.read_bytes())
    print(f"  已备份原账本：{bak.name}")

    out, prev = ["\t".join(FIELDS)], ZERO_HASH
    for i, r in enumerate(rows, start=1):
        fields10 = [str(i), r["chunk"], r["stage"], r["ts"], r["bytes"],
                    r["sha256"], r["edits"], r["findings"], "", r["note"], prev]
        rh = row_hash(fields10)
        out.append("\t".join(fields10 + [rh]))
        prev = rh
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print(f"  已迁移为 12 列：{len(rows)} 行，findings_sha256 一律为空（历史内容未改动）")
    print("  可用 verify --all 复核链完整性。")
    return 0


# ── 主入口 ────────────────────────────────────────────────

def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="阶段哈希账本与审计不变量校验")
    ap.add_argument("-s", "--slug", required=True)
    ap.add_argument("-r", "--root", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("snapshot", help="记录某块某阶段的哈希快照")
    sp.add_argument("-c", "--chunk", required=True)
    sp.add_argument("-stage", "--stage", required=True, choices=list(STAGES))
    sp.add_argument("--edits", type=int, default=None)
    sp.add_argument("--findings", type=int, default=None)
    sp.add_argument("--findings-file", default=None,
                    help="本轮应用的编辑清单（TSV）；脚本对它的 SHA-256 写进账本，"
                         "使『edits=N』不再是自称——清单被钉住、可反查、不可悄悄替换")
    sp.add_argument("--note", default="")
    sp.set_defaults(func=cmd_snapshot)

    vp = sub.add_parser("verify", help="校验不变量")
    vp.add_argument("-c", "--chunk", default=None)
    vp.add_argument("--all", action="store_true")
    vp.set_defaults(func=cmd_verify)

    bp = sub.add_parser("baseline", help="给已有块补记基线")
    bp.add_argument("-c", "--chunk", default=None)
    bp.add_argument("--all", action="store_true")
    bp.set_defaults(func=cmd_baseline)

    hp = sub.add_parser("show", help="查看账本")
    hp.add_argument("-c", "--chunk", default=None)
    hp.set_defaults(func=cmd_show)

    mp = sub.add_parser("migrate", help="把旧 11 列账本升级为 12 列（自动备份）")
    mp.set_defaults(func=cmd_migrate)

    cr = sub.add_parser("commit-review",
                        help="初次审校定稿：复制/应用/核对/校验/双快照 一条命令")
    cr.add_argument("-c", "--chunk", required=True)
    cr.add_argument("--tsv", required=True, help="本轮编辑清单")
    cr.add_argument("--findings", type=int, default=None,
                    help="审校返回的发现条数（缺省=清单有效条数）")
    cr.add_argument("--allow-warn", action="store_true",
                    help="人工裁定 WARN 无误后放行（默认 WARN 也中止）")
    cr.add_argument("--note", default="")
    cr.set_defaults(func=cmd_commit_review)

    am = sub.add_parser("amend",
                        help="定稿后补改/回改：只改 review，自动同步 final 并追加增量链")
    am.add_argument("-c", "--chunk", required=True)
    am.add_argument("--tsv", required=True, help="增量清单（基于当前 review）")
    am.add_argument("--allow-warn", action="store_true")
    am.add_argument("--note", default="", help="回改原因，写进账本 note")
    am.set_defaults(func=cmd_amend)

    args = ap.parse_args()
    if args.cmd == "verify" and not args.all and not args.chunk:
        print("  FATAL verify 需要 -c N 或 --all")
        return 2
    if args.cmd == "baseline" and not args.all and not args.chunk:
        print("  FATAL baseline 需要 -c N（可写 0-14）或 --all")
        return 2

    root = Path(args.root) if args.root else Path(__file__).resolve().parent
    return args.func(args, root)


if __name__ == "__main__":
    sys.exit(main())
