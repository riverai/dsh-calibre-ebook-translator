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
    rev = snap["review"]
    if rev is not None:
        try:
            findings = int(rev["findings"]) if rev["findings"] else None
        except ValueError:
            findings = None
        try:
            edits = int(rev["edits"]) if rev["edits"] else None
        except ValueError:
            edits = None

        if findings is not None and findings > 0:
            dr, rv = snap["draft"], snap["review"]
            if dr is not None and dr["sha256"] == rv["sha256"]:
                fails.append(
                    f"I3 失败：chunk-{chunk} 审校报告 {findings} 条发现，"
                    f"但审校稿与草稿字节完全相同（改动未落地或草稿被重生成）")

        if edits is not None and edits > 0:
            if f_rev.is_file() and stage_file(root, slug, chunk, "draft").is_file():
                n = diff_lines(stage_file(root, slug, chunk, "draft"), f_fin)
                if n == 0:
                    fails.append(f"I4 失败：chunk-{chunk} 声称应用 {edits} 条编辑，但草稿→成品 0 行改动")
                elif n > 0:
                    infos.append(f"chunk-{chunk} I4 通过：草稿→成品改动 {n} 行（声称 {edits} 条编辑）")
                    if n > max(edits * 4, 40):
                        warns.append(f"chunk-{chunk} 改动行数 {n} 远多于声称编辑数 {edits}，请人工复核")
            elif not f_rev.is_file():
                fails.append(f"chunk-{chunk} 审校稿文件缺失，无法核对 I4")

        # ── I6：清单绑定（2026-12-13 新增）──
        # 账本记了 findings_sha256 时，去 edits-archive 找出哈希相符的清单，逐条核对
        # 落地情况。旧行没有这一列 → 跳过（向后兼容）。
        #
        # 为什么需要：I3 判"有发现却字节相同"、I4 判"差异行数≥1"，两者都太粗——
        # 审校 5 条只落 1 条，I3 通过（draft≠review）、I4 也通过（差异行数≥1）。
        # 这正是 oz chunk 020–024 的形态（26 条只落 23 条），结构上检不出来。
        # 有了归档清单就能逐条问"这条改了吗"，与 apply-edits.py --verify 同一判定。
        fsha = (rev or {}).get("findings_sha256", "")
        if fsha:
            archive_dir = d / "edits-archive"
            matched = None
            if archive_dir.is_dir():
                for cand in sorted(archive_dir.glob(f"chunk-{chunk}__*.tsv")):
                    if sha256_file(cand) == fsha:
                        matched = cand
                        break
            if matched is None:
                warns.append(
                    f"chunk-{chunk} 账本绑定了清单 {fsha[:12]}…，但在 edits-archive/ "
                    f"找不到哈希相符的文件（清单被改或已删除）——无法逐条核对")
            else:
                n_bad, detail = check_list_landed(f_fin, matched)
                if n_bad:
                    fails.append(
                        f"I6 失败：chunk-{chunk} 清单 {matched.name} 有 {n_bad} 条未落地"
                        f"（{detail}）——账本声称 edits={edits} 与实际不符")
                else:
                    infos.append(
                        f"chunk-{chunk} I6 通过：清单 {matched.name} 逐条核对全部落地")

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
