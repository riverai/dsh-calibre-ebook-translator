#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scan-consistency.py — 跨块一致性扫描器（v2.1）

════════════════════════════════════════════════════════════════════════
设计原则（读这一节比读代码重要）
════════════════════════════════════════════════════════════════════════

【原则 1】术语漂移只能用"位置对位"问责，不能用"词表黑名单"排查。

  本项目有一条硬不变量：**源文行 ↔ 译文行 一一对应**。它由 verify-chunk.py
  强制保证（行数一致 ＋ 逐行空行模式一致 ＋ 非空块数一致）。因此可以做到：

      源文 chunk-NNN 第 L 行发现术语 X
        → 检查译文 chunk-NNN 第 L 行
        → 是否出现 X 的【规范译法】或任一【候选译法】？
        → 都没有 = 该位置不合口径

  v1 只能发现"已被抓过一次并记进旧译栏"的错误，对新漂移完全无感；v2 按位置问责。

【原则 2】"漂移"的本质是【不一致】，所以判定要分两层。

  朴素做法（"该行没出现规范译法就报漂移"）会淹死在噪音里：同一个英文词往往
  既是锁定术语、又是日常词（success / time / face / work / band …），
  而且术语表的一格常是"暂拟写法"，正文后来换了别的说法。所以：

    · 第一层（Tier 1｜位置漂移，须裁定）
        只对【高辨识度】术语启用逐位置问责：多词短语、含大写的专名/类别名、
        或罕用长词。且必须满足"**同一术语有位置合规、有位置不合规**"——
        这才是货真价实的不一致。全合规或全不合规都不进这层。

    · 第二层（Tier 2｜术语表口径与正文不符，供人工核对）
        其余情况按【术语】汇总一行（不再逐位置刷屏）：说明该术语在源文出现
        N 次，而译文从头到尾没有采用表里的写法。这通常是两种情况之一：
          (a) 术语表那一格写的是暂拟译法，正文后来统一成了另一个说法；
          (b) 正文确实全程偏离口径（系统性漂移）。
        两种都该由人来定：改表，或改正文。

  这样 Tier 1 短而准（该动手的地方），Tier 2 短而全（该对表的地方）。

【原则 3】日/英常见词、专名大小写、复数、书名级变体，都要专门处理。
  见下方 build_src_regex / accept_spec / 覆盖豁免(waiver) 的注释。

【原则 4】提醒词不是"禁词"，默认【不启用】。
  每本书语感不同，一份通用提醒词表只会把整套扫描退化成"少数几个词的检查"。
  默认表已移除（保留为下方注释示例）。要用就 --watch-words 传该书专属表。

【原则 5】只产出漂移报告，绝不自动改文件。是否回改由人或 agent 裁定。

════════════════════════════════════════════════════════════════════════
检查项
════════════════════════════════════════════════════════════════════════
  A. 术语对位（Tier 1 位置漂移 ＋ Tier 2 表与正文不符）
  B. 勿用残留（辅助）  备注里"勿用:X"出现在译文任意位置 → 报告
        保留 B 的理由：A 的判定是"译文行是否包含规范译法"，而"包含"有天然
        盲区——规范译法是「莫」时，错误写法「莫乌」也包含「莫」，A 判为合规。
        B 正好补这个洞。A+B 互补，不可互相替代。
  C. 提醒词（可选，默认关闭）
  D. 术语发现（--discover）：找复现高但术语表没有的英文短语（治本——漂移的
     根因往往是"这个术语压根没入表，所以从来没被检查过"）
  E. 审校稿/成品分歧（--stage both）
  F. 候选/包含关系冲突（--collisions；常规运行顺带报 A 类）
       对位判定靠"译文行是否**包含**规范译法"，所以当【规范译法是某个错误写法
       或被另一条规则认定为合规的写法的子串】时，对位检查**必然失效**：
           规范「鹈鹕」 vs 实际「鹈鹕图书」 → 含「鹈鹕」 → 判合规（真事）
           规范「莫」   vs 实际「莫乌」     → 含「莫」  → 判合规（真事）
       机器判不了这类，只能把可疑组合列给人看。四桶：
         A｜自相矛盾（必须修）：同一行的【候选】与【勿用】互相包含
              —— 等于同时宣布"可以这么写"与"不可以这么写"，是登记失误。
              （注意：规范⊂候选 是正当的"长短并存"；规范⊂勿用 是有意的弃用，
                两者都不是矛盾，故不计入 A。）
         B｜跨行包含遮蔽（须复核）：短译法是另一术语行的更长译法的子串。
         C｜同行长短并存（提示·通常正当）
         D｜勿用超串警示（提示）：勿用值是规范译法的超串（勿用检查会命中
              规范译法内部，如「电讯报」⊂《每日电讯报》）；本脚本已内置子串过滤。
  G. 重复行一致性（--repeated；常规运行中默认开启，--no-repeated 关闭）
       不依赖术语表——专补"覆盖依赖"这个天花板。
       原理：**整行完全相同**的源文，出现在不同块时译文理应完全相同。这条不变量
       是白送的，不需要术语表、不需要判断译法对错，机器就能查。
       处理的正是 A–F 全部看不见的一类：**目录条目 vs 正文标题**（目录常在前置块里
       被列两遍，正文各章另有独立标题行，两边独立翻译、无人对齐）；也覆盖重复的
       栏目名、页眉页脚、重复引语。
       真实事故：statusgame 这一类共 6 处，A–F 全部看不见；另四本书分别有 2／30／55／95 组。
       ⚠ 但 G 本身只覆盖其中的**整行完全相同**子类（statusgame 里是 4 处：栏目名×3 ＋ 地址×1）。
       章标题那 2 处 **G 看不见**——目录行是「Chapter 22: Status Generating Machines」，
       正文行是「Status Generating Machines」，整行并不相同（前缀不同），故组不成一组
       （实测：前者整行出现 2 次且译法一致，后者整行只出现 1 次、无对照物）。
       要覆盖章标题这类，需要**规范化前置词**后再比对（剥掉 `Chapter N:` / `Part X:` /
       数字编号 / 罗马数字），即下面的 H 检查。切勿把"G 通过"当成"标题已对齐"。
       两处被遮蔽的原因值得记住——**宽容的接受规则会制造盲区**：
         · 「地位生成机」⊂「地位生成机器」 → 包含判定放行（盲区）
         · 「公平，不公平」登记为逗号复合式 → 正文「公平与不公平」两个部件都在，放行
       例外：用**竖线形式**登记（源文行含空格）：
         * | Notes and Sources | 目录与正文体例不同，属有意为之
  H. 标题规范化比对（--hik；常规运行中默认开启，--no-hik 关闭）
       专治 G 的盲区。G 要求整行完全相同，而目录行是「Chapter 22: Status Generating
       Machines」、正文标题是「Status Generating Machines」——**整行并不相同，G 比不了**
       （实测：前者整行出现 2 次且译法一致，后者只出现 1 次，没有对照物）。
       H 的做法：**源文侧与译文侧都剥掉结构前缀**（源文 Chapter N: / Part X: / "1)" /
       "100." / 罗马数字（分隔符 . ) : 都认）/ 第N章：；译文 第二十二章： / "1." / （一）），再比译文核。
        ⚠ 罗马数字前缀的分隔符**必须含冒号**（2026-12-12 修复）：oz 全书 24 章目录行一律是
        `XVII: Title` 形式，漏掉冒号会让目录行与正文行分成两个 key，H 对这类跨块不一致完全沉默
        （实测漏掉时 24 章只比对出 6 组）。**分隔符后必须跟至少一个空白**——这一条挡住
        `I'm` / `I'll` / `I've` / `L'Oreal` 这类"罗马字母 + 撇号"的正文行（四本书共 13 行）。
       已验证：目录行与正文行能并成同一组键，且修正前会报、修正后不报。
       与 G 互补不重复：H 主动跳过"整行完全相同"的组，那部分归 G。
       （--hik 一次跑 H+I+K 三项；三项都不依赖术语表。）
  I. 未翻译残留（--hik）
       判定：源文行是**英文散文**（剔除 URL 后 ≥3 个小写词、长度≥40）而译文**一个汉字都没有**
             = 整行漏译；译文有汉字但夹 **≥8 个连续英文词** = 行内残留。
       为什么用"小写词"界定散文：公司名/地址是 Title Case（HarperCollins Publishers
       Australia Pty. Ltd. 无小写词），会被自然排除，不必维护白名单。
       为什么先剔除 URL 与括号跨度：`www.npr.org/transcripts/…` 会被当成含小写词的散文；
       而「《女诫》（The Book of Etiquette and Conduct for Women and Girls）」这种
       **括注原文是协议明文允许的形式**，不是残留。两条都是实测踩出来的误报。
       这是唯一能对"译全了没有"给出逐行证据的检查——协议第 1 条底线此前没有任何机器网。
  K. 标识符原样保留（--hik）
       源文行的 URL / DOI / ISBN / 引文年份 / 邮编，必须逐字（或等值）出现在译文。
       ISBN 只比数字：译文规范写法是全角冒号「ISBN：9780008354633」，拿含半角冒号的
       整串去比会误报（实测）。引文年份只取**括号内**的 `(Name, YYYY)` 形式，避免把
       正文里的年代表述误伤。
       实测价值：how-to-devalue 查出 16 处 URL、9 处 DOI 在译文中消失。
  J. 数字一致性（--jlm；默认开启，--no-jlm 关闭）
       源文的量（带单位的数字、3 位以上数字）必须仍出现在译文。
       ★ 本项目最关键的一条实测事实：中文译文里数字**大量写成中文数字**——
         the 1970s → 二十世纪七八十年代；3.6 billion → 三十六亿；
         126,000 → 十二万六千；£693k → 69.3万；70 per cent → 七成；
         两万七千（不是二万七千）。**纯数字比对会满屏误报**（首版 73 处，几乎全是误报）。
       因此本检查会把每个数字展开成"所有合法写法"的候选集：绝对值的中文分解
       （350 million → 三亿五千万）、以万/亿为单位的阿拉伯写法（12.6万、3.5亿）、
       原文量词写法（3.6 billion → 36亿）、百分之N/七成/半数、世纪与年代
       （the 1500s → 十六世纪，the 1980s → 八十年代）、以及"两/二"互换。
       收尾后 statusgame 命中 **0**（迭代过程 73 → 43 → 10 → 1 → 0）；
       章号/页码/图号/ISBN 前缀自动跳过；7 位以上数字视为编号（归 K）。
  L. 交叉引用一致性（--jlm）
       "see Chapter 12" → 必须出现「第12章」或「第十二章」**两种写法都认**；
       p./pp. 页码、Kindle 位置（loc./location）只要求数字保留。
  M. 行内容量异常（--jlm；阈值可用 --volume-low/--volume-high 调）
       单行长度比（译文字数/源文字数）**极端**离群 = 疑似漏译/增译。
       ⚠ 这是本工具里**最弱**的一项，依据是数据而非猜测：实测五本书长度比 p5≈0.26、
       中位数 0.31–0.41、**p95≈0.58–1.04**——"译文和源文差不多长"是**常态**，
       所以按中位数倍数设阈值必然误报（实测 179/115/118 条）。改用绝对极端阈值后
       命中 0–2 条。脚本每次都会打印本书的分布（p5/中位/p95/最大/最小），
       供人工判断是否需要临时调紧做一次细看。
   P. 目录期「待定」占位符回填进度（--pending；常规运行与 --quick 都会顺带报告）
        背景：五本书实测扫出 **182 组**"目录早译、正文标题晚译、无人对齐"的重复行
        不一致（how-to-devalue 95 / nwtrs 55 / storyscience 30 / storydeal 2；
        statusgame 那 6 组已修完归零）。根因不是忘了对齐，而是**目录期根本不该做
        决策**——标题是凝练的名词短语，没有上下文时无从判断 CLIMAX 该译"高潮"
        （叙事术语）还是"顶点"（日常）。
        协议因此改为：目录期上下文不足时译成「编号 〔待定〕（原文）」，把决策推迟
        到正文期再回填。本项列出所有尚未回填的占位符，**全书完成前必须为 0**。
        ⚠ 故意**不计入退出码**：翻译途中它本来就该非零，gating 会逼着 AI 在目录期
        "为了清零"而硬译，等于把原缺陷原样装回来。
        G / H 遇到含占位符的组会**整体跳过**（分歧是预期状态），否则机制上线即
        自锁——两者都参与退出码计算。
        格式为何是「〔待定〕（原文）」：〔待定〕是汉字 → I1 不报整行未译；英文放进
        全角括号 → I2 判定前会剥掉括号跨度，不报行内残留（目录长标题英文词数
        轻松 ≥8）；保留原词便于回填时精确定位；行结构不变故不影响对齐与 MCP blocks。

════════════════════════════════════════════════════════════════════════
例外登记：books/<slug>/.scan-exceptions
════════════════════════════════════════════════════════════════════════
      NNN:L  原文   理由      # 只豁免该块该行的该术语
      NNN    原文   理由      # 豁免该块内该术语的所有位置
      *      原文   理由      # 全书豁免该术语

  # 开头为注释。示例：
      037 dominance 此处 dominance hierarchy=支配等级，非支配型游戏

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
  python scan-consistency.py -s statusgame                    # 全书体检
  python scan-consistency.py -s statusgame --stage both        # 含审校稿/成品分歧
  python scan-consistency.py -s statusgame --term dominance    # 单术语追踪
  python scan-consistency.py -s statusgame --tier1 virtuosi    # 把某词提到一层
  python scan-consistency.py -s statusgame --format detail     # 看上下文
  python scan-consistency.py -s statusgame --watch-words w.tsv # 附加提醒词
  python scan-consistency.py -s statusgame --discover          # 术语发现

退出码：0 = 通过；2 = 有 Tier 1 漂移或勿用残留（--exit-zero 强制 0）；
        1 = 参数/文件错误。Tier 2 不计入退出码，但会在报告中出现。
"""

import argparse
import bisect
import json
import re
import sys
from pathlib import Path

# ────────────────────────────────────────────────────────────────────────
# 提醒词示例（【默认不启用】）
#
# v1 曾把这张表硬编码为"通用提醒词"，已按原则 4 停用，仅留作写法示例。
# 想用就复制一份到 books/<slug>/_watch.tsv（每行一个词）并 --watch-words 传入。
# 切记：这是【提示】，不是【禁词】；命中不等于错误，只等于"请看一眼"。
#
#   "栖居", "栖身", "身居", "毋宁说", "诸般", "怒不可遏", "势能",
#   "掠食者", "对立人物", "脑壳", "快感", "幸福繁荣", "茁壮成长",
#
DEFAULT_WATCH_WORDS: list = []

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN_RE = re.compile(r"[A-Za-z]")
SEP_RE = re.compile(r"[\s\u2010-\u2015\-]+")            # 空白 / 各种连字符
BOOKMARK_TRIM = "《》〈〉「」『』“”\"'‘’ \t"

# ────────────────────────────────────────────────────────────────────────
# 【2026-12-12 新增】目录期「待定」占位符
# ────────────────────────────────────────────────────────────────────────
#
# 触发原因（真实缺陷）：五本书扫出 182 组"目录早译、正文标题晚译、无人对齐"的
# 重复行不一致（how-to-devalue 95 / nwtrs 55 / storyscience 30 / storydeal 2）。
# 根因不是"忘了对齐"，而是**目录期根本不该做决策**：标题是高度凝练的名词短语，
# 没有上下文时无从判断 CLIMAX 该译"高潮"（叙事术语）还是"顶点"（日常）；目录
# 行还带编号前缀，格式也没有参照。目录本身几乎不承载信息（读者不会只读目录），
# 正文标题才是真正被读到的。
#
# 所以协议改为：目录期遇到标题类短语，若上下文不足以定稿，就译成占位符
#
#     100. 〔待定〕（IDENTIFY THE CLIMAX）
#
# 把决策强制推迟到正文期（那时有完整上下文、风格已定、术语表已成型），再回填。
#
# 【为什么格式必须是「〔待定〕（原文）」】
#   · 〔待定〕是汉字 → I1（整行未译：源文是散文而译文无汉字）不会误报。
#   · 英文原词必须放进**全角括号**：I2（行内残留：译文有汉字但夹 ≥8 连续英文词）
#     判定前会先剥掉括号跨度（见 PAREN_SPAN，协议本就允许"《中文名》（Original）"
#     这种括注原文）。目录里有长标题（如 Brummelman, E., Thomaes, S., Nelemans,
#     S. A., Castro, B. O., Overbeek,）英文词数轻松超过 8，**不括注就会每块误报**。
#   · 保留英文原词 → 后期回填能精确定位，不用重新查源文。
#   · 行数、行结构不变 → verify-chunk 的对齐与 MCP blocks 不受影响。
#
# 【本脚本要做三件事，缺一不可】
#   1. G / H 遇到含占位符的组**整体跳过**——目录行是占位符、正文行是正式译文，
#      必然判为"译文不唯一"，而这正是**预期状态**。若不跳过，机制上线即自锁
#      （G/H 都参与退出码计算，exit 2 会卡住管线）。
#   2. 新增 pending_report：列出所有未回填的占位符。全书完成前必须为 0。
#   3. 该报告**不 gate 退出码**——翻译途中它本来就该非零，gating 会逼着 AI
#      在目录期"为了清零"而硬译，等于把缺陷原样装回来。
#
# 【收尾的兜底】即使 AI 误判了"这行像目录条目"，G/H 仍会在正文期把它抓出来
# （占位符回填后若与别处不一致照报）。扫描机制就是这层保险。
PENDING_MARK = "〔待定〕"
PENDING_RE = re.compile(r"〔待定〕")


def has_pending(line: str) -> bool:
    """这一行译文里是否还留着「〔待定〕」占位符。"""
    return bool(PENDING_RE.search(line or ""))

# 术语发现模式用 + 常用词判定用：高频英文功能/日常词
COMMON_WORDS = {
    "the", "and", "of", "to", "in", "a", "an", "that", "is", "was", "were", "for",
    "on", "with", "as", "at", "by", "or", "be", "been", "are", "it", "its", "this",
    "these", "those", "from", "but", "not", "no", "we", "our", "us", "they", "their",
    "them", "he", "she", "his", "her", "him", "you", "your", "i", "my", "me", "who",
    "whom", "which", "what", "when", "where", "why", "how", "than", "then", "there",
    "here", "so", "such", "if", "into", "out", "up", "down", "over", "under", "again",
    "more", "most", "much", "many", "some", "any", "all", "each", "every", "both",
    "few", "other", "others", "same", "only", "own", "also", "too", "very", "can",
    "could", "would", "should", "may", "might", "must", "will", "shall", "do", "does",
    "did", "done", "have", "has", "had", "having", "get", "got", "make", "made",
    "like", "just", "even", "still", "yet", "about", "because", "while", "after",
    "before", "between", "during", "through", "against", "upon", "within", "without",
    "one", "two", "three", "first", "second", "third", "new", "old", "good", "bad",
    "big", "small", "long", "short", "high", "low", "see", "seen", "say", "said",
    "says", "know", "known", "think", "thought", "come", "came", "go", "went", "take",
    "took", "give", "gave", "find", "found", "tell", "told", "use", "used", "using",
    "way", "ways", "thing", "things", "time", "times", "people", "person", "man",
    "men", "woman", "women", "children", "child", "life", "world", "part", "place",
    "group", "groups", "state", "states", "case", "cases", "fact", "facts", "point",
    "end", "back", "well", "now", "face", "work", "works", "band", "bands", "war",
    "war", "body", "mind", "hand", "head", "home", "house", "name", "side", "line",
    "chapter", "note", "notes", "page", "pages", "ibid", "kindle", "location",
    "university", "press", "journal", "review", "vol", "pp", "ed", "eds", "edn",
    "per", "cent", "course", "coming", "company", "part", "kind", "sort",
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
}


# ────────────────────────────────────────────────────────────────────────
# glossary.md 解析
# ────────────────────────────────────────────────────────────────────────

# 【2026-12-12 新增】备注里的「废弃:」标记。
#
# 触发原因：实际运行中发现 AI 会把日常词汇（success / time / face / calling /
# vehicle …）误登记进术语表。这类词留在表里，A 会逐位置问责、Tier 2 会常年挂着
# "表与正文不符"。撤出它们的正确做法是**废弃**而不是删行——详见
# glossary-append.py 里 cmd_deprecate 的设计说明（删行会让 --discover 反复推荐、
# 丢失裁定痕迹、违背 append-only）。
#
# 本脚本要做两件**方向相反**的事，必须分清：
#   · 检查端（A/B/E/F/N 的对位与冲突）→ 废弃行【整体剔除】，等同于不存在。
#   · 发现端（D 的 --discover、N 的索引覆盖度）→ 废弃行的原文【仍算"已收录"】，
#     否则一个被明确裁定"不该入表"的词会一轮轮被推荐回来，废弃就白做了。
# 因此 parse_glossary 返回在用行，另有一个 parse_deprecated_originals 只取原文。
DEPRECATED_RE = re.compile(r"废弃[:：]")


def is_deprecated(note: str) -> bool:
    """备注是否带「废弃:」标记（半角/全角冒号都认——全角是历史遗留写法）。"""
    return bool(DEPRECATED_RE.search(note or ""))


def _glossary_rows(glossary_path: Path):
    """逐行产出 (原文, 译文, 类别, 首现块, 备注)。

    解析要点（都来自真实事故）：
      · 只按**未转义**的竖线切分——Markdown 里 `\\|` 是单元内的字面竖线，不是列分隔符。
        早期用 split("|") 会把合法行误判成列数异常。
      · 若某行被误插入的竖线撑到 5 列以上，**把余下的重新拼回备注**，
        而不是取前 5 列了事——后者会静默丢掉备注尾部（候选/勿用信息可能就在里面）。
    """
    if not glossary_path.is_file():
        return
    for raw in glossary_path.read_text(encoding="utf-8-sig").splitlines():
        if not raw.startswith("|"):
            continue
        if set(raw.strip()) <= set("|-: "):
            continue
        parts = [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", raw)]
        if parts and parts[0] == "":
            parts = parts[1:]
        if parts and parts[-1] == "":
            parts = parts[:-1]
        if len(parts) < 5:
            continue
        original, approved, category, first = parts[0], parts[1], parts[2], parts[3]
        note = "；".join(p for p in parts[4:] if p)   # >5 列：余下拼回备注
        if not original or not approved:
            continue
        if original in ("原文",) or set(original) <= set("-: "):
            continue
        if approved == "译文":
            continue
        yield original, approved, category, first, note


def parse_candidates(note: str) -> list:
    """从备注提取"候选:X（理由）/候选:X、Y"中的可选译法（触发其一即合法）。"""
    out = []
    for m in re.finditer(r"候选[:：]\s*([^；;|]+)", note):
        chunk = re.sub(r"[（(][^）)]*[）)]", "", m.group(1))
        if "→" in chunk:
            chunk = chunk.split("→")[-1]
        for piece in re.split(r"[、／/]", chunk):
            piece = piece.strip()
            if piece and piece not in out:
                out.append(piece)
    return out


def parse_forbidden(note: str, approved: str) -> list:
    """从备注提取"勿用:X"（兼容 勿用:X（理由） / 勿用:X→Y）。"""
    out = []
    for m in re.finditer(r"勿用[:：]\s*([^；;|]+)", note):
        val = re.sub(r"[（(][^）)]*[）)]", "", m.group(1))
        if "→" in val:
            val = val.split("→")[0]
        val = val.strip(BOOKMARK_TRIM).split("，")[0].split(",")[0].strip()
        if val and val != approved and val != "—" and val not in out:
            out.append(val)
    return out


class Term:
    __slots__ = ("original", "approved", "category", "first", "note",
                 "candidates", "forbidden", "simple", "composite",
                 "regex", "needle", "specific", "case_sensitive")

    def __init__(self, original, approved, category, first, note):
        self.original = original
        self.approved = approved
        self.category = category
        self.first = first
        self.note = note
        self.candidates = parse_candidates(note)
        self.forbidden = parse_forbidden(note, approved)
        self.simple, self.composite = accept_spec(approved, self.candidates)
        self.regex = build_src_regex(original)
        self.needle = quick_needle(original)
        self.case_sensitive = any(c.isupper() for c in original)
        self.specific = is_specific(original)


def parse_glossary(glossary_path: Path) -> list:
    """在用术语（A/B/E/F/N 的对位与冲突都用它）。

    【2026-12-12】备注带「废弃:」的行在此**整体剔除**——等同不存在。
    废弃是"撤出检查口径"而非"删除"，所以行还在文件里，只是这里不读它。
    """
    return [Term(*r) for r in _glossary_rows(glossary_path)
            if not is_deprecated(r[4])]


def parse_deprecated_originals(glossary_path: Path) -> set:
    """已废弃术语的**原文**集合（只给发现端用）。

    【2026-12-12】为什么发现端不能跟着剔除：--discover 的职责是"找源文反复出现
    但不在术语表里的短语"，而一个被明确裁定"不该入表"的日常词正好符合这个描述。
    若不在这里把废弃词的原文算作"已收录"，它会一轮轮被推荐回来，AI 很可能
    又把它加回去——废弃就白做了。同理 N（索引覆盖度）的差集也会反复点名它。
    """
    out = set()
    for original, _approved, _cat, _first, note in _glossary_rows(glossary_path):
        if is_deprecated(note) and original:
            out.add(original)
    return out


# ────────────────────────────────────────────────────────────────────────
# 译法归一化：规范译法 + 候选译法 → 可接受的字面集合
# ────────────────────────────────────────────────────────────────────────

def strip_bookmarks(s: str) -> str:
    return s.strip().strip(BOOKMARK_TRIM).strip()


def strip_parens(s: str) -> str:
    s = re.sub(r"（[^）]*）", "", s)
    s = re.sub(r"\([^)]*\)", "", s)
    return s.strip()


def latin_runs(s: str) -> list:
    return re.findall(r"[A-Za-z][A-Za-z0-9.\-’']*(?:\s+[A-Za-z][A-Za-z0-9.\-’']*)*", s)


def split_alternatives(cell: str) -> list:
    for sep in (" 或 ", "或者"):
        if sep in cell:
            cell = cell.split(sep)[0]
    return [p.strip() for p in re.split(r"[；;／]", cell) if p.strip()]


def accept_spec(approved: str, candidates: list):
    """把术语表一行折算成"译文行只要满足其中之一即算合规"的规格。

    返回 (simple, composite)：
      simple    —— 字面集合，出现任意一个即合规
      composite —— 字面组，每组内所有片段都出现才合规（处理带逗号的标题格）

    规则（有意保守：宁可漏判"合规"，也不误放"漂移"）：
      · 取整格字面，去掉《》「」这类书名/引号包装；
      · 若整格形如「中文（Latin）」，额外接受其中的中文部分；
        —— 但**不接受括号里的 Latin**。否则 Republic of Letters 整格是
           「文人共和国（Respublica Literaria）」时，译文行只要还留着
           Respublica Literaria 就算合规，而真正该出现的中文却没出现。
      · 只有当整格是"中文＋Latin 混排"（如「Vice 杂志」）时，才把其中的
        Latin 词串也算作可接受写法（该行本来就打算保留原文）。
      · 整格含逗号（如「公平，不公平」）时，额外登记为 composite：
        各段都出现即可，顺序不限、连接词不限（"公平与不公平" 也合规）。
    """
    simple, composite = set(), []

    def add_cell(cell: str):
        cell = cell.strip()
        if not cell:
            return
        for alt in split_alternatives(cell):
            bm = strip_bookmarks(alt)
            if not bm:
                continue
            simple.add(bm)
            nop = strip_parens(bm)
            if nop and nop != bm:
                simple.add(nop)
            base = nop or bm
            if LATIN_RE.search(base) and CJK_RE.search(base):
                for run in latin_runs(base):
                    if len(run) >= 2:
                        simple.add(run)
            # 族名词尾"人"：表格常写「因纽特人」，正文却用「因纽特」作定语
            # （"一个因纽特家庭"）。故对「X人」额外接受其词干「X」。
            if len(bm) >= 3 and bm.endswith("人"):
                simple.add(bm[:-1])
            parts = [p.strip() for p in re.split(r"[，,]", bm) if p.strip()]
            if len(parts) > 1:
                composite.append(tuple(parts))

    add_cell(approved)
    for c in candidates:
        add_cell(c)
    return simple, composite


def satisfied(line: str, term: Term) -> bool:
    low = line.lower()
    if any(f.lower() in low for f in term.simple):
        return True
    for parts in term.composite:
        if all(p.lower() in low for p in parts):
            return True
    return False


# ────────────────────────────────────────────────────────────────────────
# 源文检索
# ────────────────────────────────────────────────────────────────────────

def plural_suffix(last_word: str) -> str:
    w = last_word.lower()
    if w.endswith(("s", "x", "z", "ch", "sh")):
        return r"(?:es)?"
    if w.endswith("y"):
        return r"(?:ies|s)?"
    return r"(?:s)?"


def build_src_regex(term: str):
    """把术语原文编成正则。

    · 纯 Latin：
        词边界        → war 不命中 warning，age 不命中 agenda
        复数容错      → status→statuses，game→games（"wares" 这类误配已排除）
        连字符容错    → rank and yank 命中 rank-and-yank
      【大小写】若原文含大写字母（专名/类别名），一律【大小写敏感】匹配，
        并【不再容错复数】——否则 "Time"（《时代》杂志）会命中 "time"、
        "Sunday Times"，这是 v2.0 最大的噪音源。
    · 含 CJK：按字面匹配。
    """
    t = term.strip()
    if not t:
        return None
    if LATIN_RE.search(t) and not CJK_RE.search(t):
        words = [p for p in SEP_RE.split(t) if p]
        if not words:
            return None
        pat = SEP_RE.pattern.join(re.escape(w) for w in words)
        case_sensitive = any(c.isupper() for c in t)
        sfx = "" if case_sensitive else plural_suffix(words[-1])
        tail = r"(?:[\u2019']s|" + sfx + r")?" if sfx else r"(?:[\u2019']s)?"
        flags = 0 if case_sensitive else re.IGNORECASE
        return re.compile(r"(?<![A-Za-z0-9])" + pat + tail + r"(?![A-Za-z0-9])", flags)
    return re.compile(re.escape(t))


def quick_needle(term: str) -> str:
    """廉价预筛：用术语首个词做子串判断，避免对全库跑 874×142 次正则。"""
    words = [p for p in SEP_RE.split(term.strip()) if p]
    return (words[0] if words else term).lower()


def is_specific(original: str) -> bool:
    """是否属于"高辨识度"术语（有资格进入 Tier 1 逐位置问责）。

    高辨识度 = 多词短语 ／ 含大写的专名或类别名 ／ 罕用长词（如 virtuosi）。
    单字日常词（success/time/face/work/band/coalition…）一律不逐位置问责——
    它们既是锁定术语又是日常词，逐位置问责只会制造噪音。
    """
    t = original.strip()
    if not t:
        return False
    if re.search(r"[\s\u2010-\u2015\-]", t):
        return True
    if any(c.isupper() for c in t):
        return True
    if t.lower() in COMMON_WORDS:
        return False
    return len(t) >= 7


class LineIndex:
    __slots__ = ("starts",)

    def __init__(self, text: str):
        self.starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                self.starts.append(i + 1)

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)


# ────────────────────────────────────────────────────────────────────────
# 例外登记
# ────────────────────────────────────────────────────────────────────────

class Exceptions:
    def __init__(self, path: Path):
        self.by_line, self.by_chunk, self.by_book = set(), set(), set()
        self.count = 0
        if not path.is_file():
            return
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            if "|" in s:
                # 竖线分隔写法，用于「原文含空格」的术语：
                #   NNN:L | Ti and Do | 理由
                fields = [f.strip() for f in s.split("|")]
                if len(fields) < 2 or not fields[0] or not fields[1]:
                    continue
                spec, original = fields[0], fields[1].lower()
            else:
                # 空白分隔写法（兼容 .verify-exceptions 习惯）：
                #   NNN:L 原文 理由   —— 此时"原文"不能含空格
                tokens = s.split(None, 2)
                if len(tokens) < 2:
                    continue
                spec, original = tokens[0], tokens[1].lower()
            self.count += 1
            if spec == "*":
                self.by_book.add(original)
            elif ":" in spec:
                try:
                    ch, ln = spec.split(":", 1)
                    self.by_line.add((int(ch), int(ln), original))
                except ValueError:
                    pass
            else:
                try:
                    self.by_chunk.add((int(spec), original))
                except ValueError:
                    pass

    def covers(self, chunk: int, line: int, original: str) -> bool:
        o = original.lower()
        return (o in self.by_book or (chunk, o) in self.by_chunk
                or (chunk, line, o) in self.by_line)


def load_watch_words(tsv_path: Path) -> list:
    if not tsv_path.is_file():
        return []
    return [l.strip() for l in tsv_path.read_text(encoding="utf-8-sig").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def load_term_pairs(json_path: Path):
    if not json_path.is_file():
        return {}
    return json.loads(json_path.read_text(encoding="utf-8-sig"))


# ────────────────────────────────────────────────────────────────────────
# 主扫描
# ────────────────────────────────────────────────────────────────────────

def resolve_stage(book_dir: Path, stage: str):
    if stage == "review":
        return book_dir / "temptranslations", "chunk-%03d.review.txt"
    return book_dir / "translations", "chunk-%03d.txt"


def scan(book_dir: Path, terms: list, chunk_nums: list, stage: str,
         watch_words: list, extra_pairs: dict, exc: Exceptions,
         want_glossary: bool, want_forbidden: bool, want_watch: bool,
         promote: set):
    trans_dir, tmpl = resolve_stage(book_dir, stage)
    src_dir = book_dir / "chunks"

    tier1 = []
    tier2_agg = {}          # 原文 → 全书汇总（Tier 2 必须跨块聚合，不能按块刷屏）
    forbidden_hits, watch_hits = [], []
    parity_bad, missing = [], []
    stats = {"positions": 0, "terms_present": 0, "pending_skipped": 0}

    for t in terms:
        if t.original.lower() in promote:
            t.specific = True

    for n in chunk_nums:
        src_file = src_dir / ("chunk-%03d.txt" % n)
        dst_file = trans_dir / (tmpl % n)
        if not src_file.is_file() or not dst_file.is_file():
            missing.append(n)
            continue

        # 用 splitlines()：与 verify-chunk / Get-Content 的口径一致。
        # （v2.0 误用 split("\n")，把尾部换行算成一行，导致大量块被误判为
        #   "对位不可靠"而跳过检查。）
        src_lines = src_file.read_text(encoding="utf-8-sig").splitlines()
        dst_lines = dst_file.read_text(encoding="utf-8-sig").splitlines()

        # ── 对位前提守卫（原则 1 的地基） ──
        ok = (len(src_lines) == len(dst_lines) and
              [bool(l.strip()) for l in src_lines] == [bool(l.strip()) for l in dst_lines])
        if not ok:
            parity_bad.append((n, len(src_lines), len(dst_lines)))
            continue                      # 对位前提不成立 → 跳过逐位置问责

        src_text = "\n".join(src_lines)
        src_lower = src_text.lower()
        src_idx = LineIndex(src_text)

        if want_glossary:
            per_term = []                 # [(term, [(L, waived, matched_span)])]
            all_matches = []              # [(term, start, end)]
            for t in terms:
                if not t.regex or not t.simple:
                    continue
                if t.needle not in src_lower:
                    continue
                ms = [(m.start(), m.end()) for m in t.regex.finditer(src_text)]
                if not ms:
                    continue
                stats["terms_present"] += 1
                all_matches.extend((t, s, e) for s, e in ms)
                per_term.append((t, [(src_idx.line(s), s, e) for s, e in ms]))

            # ── 覆盖豁免(waiver) ──
            # 若某处同时命中"短术语"和"更长术语"（success 与 success game），
            # 则短术语在该位置【不再问责】——更长的术语已经替它把口径定死了。
            # 这样 "success games" 只需满足 success game→能力型游戏，
            # 不会被裸词 Success 再判一次。
            for t, occ in per_term:
                tlow = t.original.lower()
                for i, (L, s, e) in enumerate(occ):
                    for t2, s2, e2 in all_matches:
                        if t2 is t or len(t2.original) <= len(t.original):
                            continue
                        if tlow not in t2.original.lower():
                            continue
                        if s < e2 and s2 < e:
                            occ[i] = (L, s, e, True)
                            break

            for t, occ in per_term:
                unmet_pos, met, seen_lines = 0, 0, set()
                unmet_rows = []
                for item in occ:
                    L = item[0]
                    waived = len(item) > 3 and item[3]
                    line_txt = dst_lines[L - 1] if L - 1 < len(dst_lines) else ""
                    # 【2026-12-17】占位符行整体跳过——与 G/H 同一口径。
                    # 目录期的占位符行按协议必须保留英文原文（"编号 〔待定〕（原文）"），
                    # 术语表里的词在这一行"没被译出"是预期状态，不是漂移。
                    # 此前 A 没跳，于是每本书的目录块都会被报出一批假 Tier 1，
                    # 逼着 AI 去登记 .scan-exceptions（write-your-novel chunk-000
                    # 实测 4 条）——而例外登记本身又需要写码位声明、每次都要核验。
                    # 漏跳的原因很朴素：占位符机制是后加的，G/H 补了跳过，A 忘了。
                    # 计数不进 stats["positions"]：跳过的位置没有"问责"这回事，
                    # 报"逐一问责 N 处"时把跳过的算进去会让人以为检查变弱了。
                    if has_pending(line_txt):
                        stats["pending_skipped"] += 1
                        continue
                    stats["positions"] += 1
                    if waived or satisfied(line_txt, t) or exc.covers(n, L, t.original):
                        met += 1
                        continue
                    unmet_pos += 1
                    if L in seen_lines:
                        continue          # 同一行命中多次只报一次（去重）
                    seen_lines.add(L)
                    unmet_rows.append({
                        "chunk": n, "line": L, "original": t.original,
                        "approved": t.approved, "category": t.category,
                        "candidates": t.candidates,
                        "target": line_txt.strip(),
                        "src": src_lines[L - 1].strip() if L - 1 < len(src_lines) else "",
                    })
                if unmet_pos == 0:
                    continue
                if t.specific and met > 0:
                    # Tier 1：同一术语有位置合规、有位置不合规 = 真不一致
                    tier1.extend(unmet_rows)
                else:
                    # Tier 2：按术语【全书】聚合一行（不再按块刷屏）
                    agg = tier2_agg.setdefault(t.original, {
                        "original": t.original, "approved": t.approved,
                        "category": t.category, "candidates": t.candidates,
                        "specific": t.specific,
                        "unmet": 0, "met": 0, "total": 0, "examples": [],
                    })
                    agg["unmet"] += unmet_pos
                    agg["met"] += met
                    agg["total"] += unmet_pos + met
                    room = 3 - len(agg["examples"])
                    if room > 0:
                        agg["examples"].extend(unmet_rows[:room])

        # ── B. 勿用残留 ──
        if want_forbidden:
            pairs = []
            okforms = {}          # 原文 → 该术语所有"合规字面"，用于排除子串误报
            for t in terms:
                for f in t.forbidden:
                    pairs.append((f, t.original, t.approved))
                okforms.setdefault(t.original, set()).update(t.simple)
                if t.approved:
                    okforms[t.original].add(t.approved)
            for orig, info in (extra_pairs or {}).items():
                for f in info.get("forbidden", []):
                    pairs.append((f, orig, info.get("approved", "")))
                if info.get("approved"):
                    okforms.setdefault(orig, set()).add(info["approved"])
            dst_text = "\n".join(dst_lines)
            dst_lower = dst_text.lower()
            dst_idx = LineIndex(dst_text)
            for needle, original, approved in pairs:
                nl, start = needle.lower(), 0
                while True:
                    pos = dst_lower.find(nl, start)
                    if pos < 0:
                        break
                    start = pos + len(nl)
                    L = dst_idx.line(pos)
                    if exc.covers(n, L, original):
                        continue
                    # 子串误报过滤：旧译"电讯报"落在规范译法《每日电讯报》内部时，
                    # 不是残留，而是"旧译是规范译法的子串"。检查该处是否被某个
                    # 含此旧译的合规字面覆盖，覆盖则跳过。
                    covered = False
                    for form in okforms.get(original, ()):
                        fl = form.lower()
                        if not fl or nl not in fl:
                            continue
                        # 上界必须留出整个 form 的长度，否则"跨过 pos 的规范译法"
                        # 整体落在切片之外、rfind 返回 -1（曾经的 bug）。
                        s0 = dst_lower.rfind(fl, 0, pos + len(fl))
                        if s0 >= 0 and s0 <= pos and s0 + len(fl) >= pos + len(nl):
                            covered = True
                            break
                    if covered:
                        continue
                    forbidden_hits.append({
                        "chunk": n, "line": L, "original": original,
                        "approved": approved, "found": needle,
                        "target": dst_lines[L - 1].strip() if L - 1 < len(dst_lines) else "",
                    })

        # ── C. 提醒词 ──
        if want_watch:
            for i, line in enumerate(dst_lines, 1):
                for w in watch_words:
                    if w in line:
                        idx = line.find(w)
                        watch_hits.append({
                            "chunk": n, "line": i, "word": w, "target": line.strip(),
                            "snippet": line[max(0, idx - 20):idx + len(w) + 20].strip(),
                        })

    return {
        "tier1": tier1, "tier2": list(tier2_agg.values()),
        "forbidden": forbidden_hits,
        "watch": watch_hits, "parity_bad": parity_bad, "missing": missing,
        "stats": stats,
    }


def check_review_final_divergence(book_dir: Path, chunk_nums: list):
    out = []
    for n in chunk_nums:
        r = book_dir / "temptranslations" / ("chunk-%03d.review.txt" % n)
        f = book_dir / "translations" / ("chunk-%03d.txt" % n)
        if r.is_file() and f.is_file():
            if r.read_text(encoding="utf-8-sig") != f.read_text(encoding="utf-8-sig"):
                out.append(n)
    return out


# ────────────────────────────────────────────────────────────────────────
# D. 术语发现
# ────────────────────────────────────────────────────────────────────────

PHRASE_RE = re.compile(r"[A-Za-z][A-Za-z0-9’'\-]*(?:\s+[A-Za-z][A-Za-z0-9’'\-]*){0,3}")


def normalize_phrase(p: str) -> str:
    p = p.lower().replace("’", "'")
    p = re.sub(r"[\u2010-\u2015\-]+", " ", p)
    return re.sub(r"\s+", " ", p).strip()


def do_discover(book_dir: Path, chunk_nums: list, terms: list, min_count: int, top: int,
                deprecated_originals: set = None):
    """D 术语发现：源文反复出现但不在术语表里的短语。

    【2026-12-12】新增 deprecated_originals：已废弃术语的原文也计入 glossed
    （"已收录"）。否则一个被明确裁定"不该入表"的日常词会一轮轮被推荐回来，
    废弃就白做了。见 parse_deprecated_originals 的说明。
    """
    glossed = {normalize_phrase(t.original) for t in terms}
    if deprecated_originals:
        glossed |= {normalize_phrase(o) for o in deprecated_originals if o}
    counts, chunks_seen, example = {}, {}, {}
    for n in chunk_nums:
        f = book_dir / "chunks" / ("chunk-%03d.txt" % n)
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8-sig")
        for m in PHRASE_RE.finditer(text):
            ph = normalize_phrase(m.group(0))
            if not ph:
                continue
            counts[ph] = counts.get(ph, 0) + 1
            chunks_seen.setdefault(ph, set()).add(n)
            example.setdefault(ph, (n, text[:m.start()].count("\n") + 1))
    rows = []
    for ph, c in counts.items():
        if c < min_count or ph in glossed:
            continue
        words = ph.split()
        if all(w in COMMON_WORDS for w in words):
            continue
        if words[0] in COMMON_WORDS:
            continue          # 虚词开头（the/of/a/for…）几乎必是噪音
        if len(words) == 1 and len(ph) < 6:
            continue
        rows.append((c, len(chunks_seen[ph]), ph, example[ph]))
    rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
    return rows[:top]


# ────────────────────────────────────────────────────────────────────────
# F. 候选/包含关系冲突检查（"兜底"检查）
#
# 动机：位置对位的判定是"译文行是否 **包含** 规范译法"。因此当【规范译法是
# 某个错误写法（或被另一条规则认定为合规的写法）的子串】时，对位检查**必然失效**：
#     · 规范「鹈鹕」，实际写成「鹈鹕图书」→ 含「鹈鹕」→ 判合规（真事，本轮抓到 3 处）
#     · 规范「莫」，  实际写成「莫乌」    → 含「莫」  → 判合规（真事）
# 这类地方是漂移最容易藏身之处，机器判不了，只能把可疑组合**列给人看**。
#
# 三类：
#   A｜自相矛盾（必须修）——同一行内，规范译法 与 候选/勿用 互为包含。
#        等于同时宣布"这么写可以"和"这么写不行"，两条规则打架，必须改掉一边。
#   B｜跨行冲突（须复核）——一条的 规范译法 是另一条的 勿用（任一方向）；
#        或一条的 候选 是另一条的 规范/勿用。同样是规则打架。
#   C｜包含遮蔽（提示）——两条的 规范译法 互为包含（不同行）。再分：
#        C1 原文也不同源 → 最需警惕（两个不相干的术语共用同一串）
#        C2 原文同源     → 复合术语常规（支配型 ⊂ 支配型游戏），一般无需改动
# ────────────────────────────────────────────────────────────────────────

_ALL_BM = "《》〈〉「」『』“”\"'‘’ \t"

def clean_value(s: str) -> str:
    """清掉**所有**书名号/引号字符（不只是首尾），供包含关系比较使用。

    strip_bookmarks 只去首尾，于是「《时代》杂志」会留下中间那个「》」——
    比较虽仍可用，但显示难看、且对「时代》杂志」这类残留做比较容易误判。
    """
    s = (s or "").strip()
    for ch in _ALL_BM:
        s = s.replace(ch, "")
    return s.strip()


def _collide_entries(terms: list) -> list:
    """收集参与比较的所有"译文字面"：[(kind, term, value)]，kind ∈ approved/candidate/forbidden。"""
    out, seen = [], set()
    for t in terms:
        base = clean_value(t.approved)
        vals = []
        if base:
            vals.append(("approved", base))
            nop = strip_parens(base)
            if nop and nop != base:
                vals.append(("approved", nop))
        for c in t.candidates:
            cb = clean_value(c)
            if cb:
                vals.append(("candidate", cb))
        for f in t.forbidden:
            fb = clean_value(f)
            if fb:
                vals.append(("forbidden", fb))
        for kind, v in vals:
            if len(v) < 2:
                continue
            key = (kind, t.original, v)
            if key in seen:
                continue
            seen.add(key)
            out.append((kind, t, v))
    return out


def count_source_positions(book_dir: Path, nums: list, terms: list) -> dict:
    """统计每个术语在源文中的出现次数（用于给冲突排序、评估风险）。"""
    counts = {}
    for n in nums:
        f = book_dir / "chunks" / ("chunk-%03d.txt" % n)
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8-sig")
        low = text.lower()
        for t in terms:
            if not t.regex or t.needle not in low:
                continue
            c = sum(1 for _ in t.regex.finditer(text))
            if c:
                counts[t.original] = counts.get(t.original, 0) + c
    return counts


def self_contradictions(terms: list) -> list:
    """A 类真矛盾：同一行内【候选】与【勿用】互为包含（或完全相同）。

    为什么只有这一对才算矛盾：
      · 规范 ⊂ 候选（如「港务局」⊂「纽约与新泽西港务局」）是【长短形式并存】，
        常见且正当——登记候选的本意正是"短形式也接受"，不是矛盾。
      · 规范 ⊂ 勿用（如「电讯报」⊂「每日电讯报」）是有意的【弃用长形】，
        也不是矛盾（勿用检查已带子串过滤，不会误伤规范译法）。
      · 只有【候选】与【勿用】打架＝同一行同时宣布"可以这么写"与"不可以这么写"，
        这是登记失误，必须修。
    """
    bad, seen = [], set()
    for t in terms:
        cand = [v for v in (clean_value(c) for c in t.candidates) if len(v) >= 2]
        forb = [v for v in (clean_value(f) for f in t.forbidden) if len(v) >= 2]
        for a in cand:
            for b in forb:
                if a == b or a in b or b in a:
                    row = (t.original, "候选", a, "勿用", b)
                    if row not in seen:
                        seen.add(row)
                        bad.append(row)
    return bad


def collision_report(book_dir: Path, nums: list, terms: list):
    """完整冲突报告：A / B / C1 / C2 四桶。"""
    ent = _collide_entries(terms)
    counts = count_source_positions(book_dir, nums, terms)
    A, B, C1, C2 = [], [], [], []

    # A｜同一行的自相矛盾
    for original, ki, vi, kj, vj in self_contradictions(terms):
        A.append((original, ki, vi, kj, vj))

    # B/C｜跨行
    by_row = {}
    for kind, t, v in ent:
        by_row.setdefault(t.original, []).append((kind, v))

    C, D = [], []
    for i in range(len(ent)):
        ki, ti, vi = ent[i]
        for j in range(len(ent)):
            if i == j:
                continue
            kj, tj, vj = ent[j]
            if vi == vj or vi not in vj:
                continue                      # 只看"短 ⊂ 长"方向
            if ti.original == tj.original:
                # 同一行内的"长短并存"与"有意弃用"——通常是正当手法，作提示
                if {ki, kj} == {"approved", "candidate"}:
                    C.append((vi, ti.original, ki, vj, kj))
                elif {ki, kj} == {"approved", "forbidden"}:
                    D.append((vi, ti.original, vj))
                continue
            # 跨行包含：短串会被长串遮蔽，按【短侧术语的源文出现次数】排序
            # （短侧出现得越多，遮蔽面越大，越值得先看）
            B.append((vi, ti.original, ki, vj, tj.original, kj))

    def uniq(rows):
        seen, out = set(), []
        for r in rows:
            if r in seen:
                continue
            seen.add(r)
            out.append(r)
        return out

    A, B, C, D = uniq(A), uniq(B), uniq(C), uniq(D)

    def arrow(a, ka, b, kb):
        return "%s（%s） ⊂ %s（%s）" % (a, ka, b, kb)

    print("===== 候选/包含关系冲突检查 ｜ %s =====" % book_dir.name)
    print("术语表 %d 行；参与比较的字面 %d 条" % (len(terms), len(ent)))
    print("说明：对位判定靠【译文行是否包含规范译法】。若规范译法是某个错误写法")
    print("      或其他条目的合规写法的子串，对位检查必然失效——下列组合即为该处。\n")

    print("【A｜自相矛盾（必须修）】%d 组" % len(A))
    for original, ki, vi, kj, vj in A:
        print("  ✗ 原文「%s」：%s —— 同时宣布「可以这么写」与「不可以这么写」，规则打架"
              % (original, arrow(vi, ki, vj, kj)))
    if not A:
        print("  ✓ 无")

    # B 类按【短术语】归组显示：一个短术语被哪些更长的术语包含，
    # 比罗列 95 条单独的组合好读得多。按短术语的源文出现次数排序——出现越多，
    # 被遮蔽的面越大，越该先看。
    by_short = {}
    for vi, oi, ki, vj, oj, kj in B:
        by_short.setdefault((oi, vi, ki), []).append((vj, oj, kj))
    order = sorted(by_short.items(), key=lambda kv: -counts.get(kv[0][0], 0))
    print("\n【B｜跨行包含遮蔽（须复核·漂移最易藏身处）】短术语 %d 个 / 共 %d 组"
          % (len(order), len(B)))
    shown = 0
    for (oi, vi, ki), longs in order:
        print("  ! 「%s」(原文 %s, %s, 源文 %d 处) 被 %d 个更长术语包含："
              % (vi, oi, ki, counts.get(oi, 0), len(longs)))
        for vj, oj, kj in longs[:6]:
            print("        ⊂ 「%s」(%s, %s)" % (vj, oj, kj))
        if len(longs) > 6:
            print("        …等 %d 个" % len(longs))
        shown += 1
        if shown >= 18:
            break
    if len(order) > shown:
        print("  …其余 %d 个短术语略" % (len(order) - shown))
    if not B:
        print("  ✓ 无")

    print("\n【C｜同行长短并存（提示·通常是正当手法）】%d 组" % len(C))
    for vi, oi, ki, vj, kj in C[:20]:
        print("  · 「%s」(%s) ⊂ 「%s」(%s) —— 原文「%s」" % (vi, ki, vj, kj, oi))
    if len(C) > 20:
        print("  …（共 %d 组，其余略）" % len(C))
    if not C:
        print("  ✓ 无")

    print("\n【D｜勿用超串警示（提示）】%d 组" % len(D))
    for vi, oi, vj in D[:12]:
        print("  · 原文「%s」：勿用「%s」是规范「%s」的超串" % (oi, vj, vi))
        print("      含义：勿用检查会命中规范译法内部（如「电讯报」命中《每日电讯报》）；")
        print("      脚本已内置子串过滤，换用其他工具时需自行注意。")
    if not D:
        print("  ✓ 无")

    print("\n" + "=" * 62)
    print("裁定：A %d 组须修（候选与勿用打架）；B %d 组为跨行遮蔽点，建议逐个复核"
          % (len(A), len(B)))
    print("      C/D 为提示，通常无需改动。")
    return len(A), len(B), len(B)


# ────────────────────────────────────────────────────────────────────────
# G. 重复行一致性（不依赖术语表 —— 专补"覆盖依赖"这个天花板）
#
# 原理：**整行完全相同**的源文，出现在不同块时，译文理应完全相同。
# 这条不变量是白送的，不需要术语表、不需要人工判断译法对错，机器就能查。
#
# 为什么必须有这一项——真实事故：本书（statusgame）目录在 chunk-000 里被列了两遍，
# 正文各章另有独立标题行。机械比对后发现 6 处不一致，而**当时已有的六项检查
# 全部漏掉**，因为它们都依赖术语表，而这些行从来不是术语：
#     Ch.22 目录「地位生成机器」 vs 正文「地位生成机」   ← 包含盲区（机 ⊂ 机器）遮蔽
#     Ch.26 目录「公平与不公平」 vs 正文「公平，不公平」 ← 逗号复合规则遮蔽
#     Notes and Sources   「注释与资料来源」 vs 「注释与出处」
#     Also by Will Storr  「…其他作品」     vs 「…其他著作」
#     About the Publisher 「关于出版商」     vs 「关于出版者」
#     1 London Bridge Street 「伦敦桥街1号」 vs 保留拉丁文
# 其中两处被遮蔽的原因值得记住：**宽容的接受规则会制造盲区**。
#
# 例外：books/<slug>/.scan-exceptions 用**竖线形式**登记（源文行含空格）：
#     * | Notes and Sources | 目录与正文体例不同，属有意为之
# ────────────────────────────────────────────────────────────────────────

def repeated_line_groups(book_dir: Path, nums: list, min_len: int = 10):
    """把全书源文行按规范化文本分组，返回 {小写源行: [(块, 行号, 源行, 译文)]}。

    只有整行完全相同的源文行才归为一组。过滤掉过短的行、纯数字/符号行、
    以及全大写缩写（罗马数字、CHAPTER 之类）。
    """
    groups = {}
    for n in nums:
        sp = book_dir / "chunks" / ("chunk-%03d.txt" % n)
        tp = book_dir / "translations" / ("chunk-%03d.txt" % n)
        if not sp.is_file() or not tp.is_file():
            continue
        sl = sp.read_text(encoding="utf-8-sig").split("\n")
        tl = tp.read_text(encoding="utf-8-sig").split("\n")
        for i, raw in enumerate(sl):
            s = raw.strip()
            if len(s) < min_len:
                continue
            if re.fullmatch(r"[\d\W_]+", s) or re.fullmatch(r"[A-Z]{1,6}", s):
                continue
            groups.setdefault(s.lower(), []).append(
                (n, i + 1, s, tl[i].strip() if i < len(tl) else ""))
    return groups


def repeated_line_report(book_dir: Path, nums: list, exc, min_len: int = 10):
    """检查 G：同一源文行的译文是否唯一。返回不一致组数。

    【2026-12-12】含「〔待定〕」占位符的组**整体跳过**：目录行是占位符、正文行是
    正式译文，必然判为"译文不唯一"，而这正是预期状态（见文件头 PENDING 说明）。
    不跳过的话机制上线即自锁——G 参与退出码计算，exit 2 会卡住整条管线。
    这些行的回填进度由 pending_report 负责跟踪。
    """
    groups = repeated_line_groups(book_dir, nums, min_len)
    reps = {k: v for k, v in groups.items() if len(v) >= 2}
    div, skipped, pending_skipped = [], 0, 0
    for k, rows in sorted(reps.items()):
        trs = {}
        for n, ln, s, tr in rows:
            trs.setdefault(tr, []).append((n, ln))
        if len(trs) <= 1:
            continue
        # 【2026-12-12】组内任一处是占位符 → 本组归 pending_report 管，G 不问责
        if any(has_pending(tr) for _n, _ln, _s, tr in rows):
            pending_skipped += 1
            continue
        # 例外：组内任一处登记过例外，整组放过
        if any(exc.covers(n, ln, rows[0][2]) for n, ln, _s, _t in rows):
            skipped += 1
            continue
        div.append((rows[0][2], rows, trs))
    print("")
    print("【G 重复行一致性】重复源文行 %d 组；译文不唯一 %d 组%s%s"
          % (len(reps), len(div),
             "（另有 %d 组已登记例外）" % skipped if skipped else "",
             "（另有 %d 组含〔待定〕占位符，归占位符报告）" % pending_skipped
             if pending_skipped else ""))
    print("    原理：整行完全相同的源文，出现在不同块时译文理应完全相同。")
    print("    这一类漂移对术语表检查是隐形的（这些行往往根本不是术语）：")
    print("    目录条目 vs 正文标题、重复的栏目名、页眉页脚、重复引语都属此类。")
    for s, rows, trs in div[:20]:
        print("  ✗ %s  （出现 %d 次，译文 %d 种）" % (s[:70], len(rows), len(trs)))
        for tr, locs in sorted(trs.items(), key=lambda kv: -len(kv[1])):
            print("        ×%-2d %s" % (len(locs), tr[:60] or "(空)"))
            print("             %s" % ", ".join("chunk-%03d:L%d" % l for l in locs[:8]))
    if len(div) > 20:
        print("  …（共 %d 组，其余略）" % len(div))
    if not reps:
        print("  ✓ 无可比对的重复行")
    elif not div:
        print("  ✓ 无")
    return len(div)


# ────────────────────────────────────────────────────────────────────────
# H / I / K —— 三项"不依赖术语表、且只需单边或弱对齐"的检查
#
# 共同点：都不依赖术语表（故不受"覆盖依赖"天花板限制），且判定标准客观。
#   H 标题规范化比对：位置级，但**弱对齐**（先剥结构前缀再比对）
#   I 未翻译残留    ：单边（只看"源文是散文、译文却仍是拉丁文"）
#   K 标识符原样保留：单边（源文里的 URL/ISBN/引文年份/邮编必须逐字出现在译文）
# ────────────────────────────────────────────────────────────────────────

def _line_pairs(book_dir: Path, nums: list):
    """逐行产出 (块号, 行号, 源文行, 译文行)。"""
    for n in nums:
        sp = book_dir / "chunks" / ("chunk-%03d.txt" % n)
        tp = book_dir / "translations" / ("chunk-%03d.txt" % n)
        if not sp.is_file() or not tp.is_file():
            continue
        sl = sp.read_text(encoding="utf-8-sig").split("\n")
        tl = tp.read_text(encoding="utf-8-sig").split("\n")
        for i, s in enumerate(sl):
            yield n, i + 1, s, (tl[i] if i < len(tl) else "")


# ── H. 标题规范化比对 ──
# 源文侧要剥的前缀：Chapter N: / Part X: / 1) / I. / 第N章：
STRIP_SRC = (
    r"^chapter\s+\d+\s*[:.\-–—]\s*",
    r"^part\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d+)\s*[:.\-–—]\s*",
    r"^\d+\s*[.)、]\s*",
    # 【2026-12-12 修复】罗马数字前缀的分隔符补上**冒号**。
    #   原为 `^[IVXLC]+\s*[.)]\s+`，只认 `.` 和 `)`。真事：oz 全书 24 章的目录行
    #   一律是 `XVII: How the Balloon Was Launched`（罗马数字 + **冒号**），于是目录行
    #   与正文行 `How the Balloon Was Launched` 成了两个不同的 key，H 根本不把它们
    #   归为一组——24 个章节只比对出 6 组，"目录 L83 译成「第十七章：热气球如何升空」
    #   而正文译成「气球是怎样升空的」（源题并无 hot）」这类跨块不一致只能靠人工逐条
    #   比对才发现，H 完全沉默。
    #   冒号形态在六本书里只有 oz chunk-000 的 24 行命中，无一误伤。
    #   末尾的 `\s+` 是**故意保留**的：它保证只剥"罗马数字 + 分隔符 + 空白"的标题前缀，
    #   不会碰到 `I'm` / `I'll` / `I've` / `L'Oreal` 这类"罗马字母 + 撇号"的正文行
    #   （storyscience / nwtrs / storydeal / how-to-devalue 共 13 行，全靠这一条挡住）。
    r"^[IVXLC]+\s*[:.)]\s+",
    r"^第\s*[一二三四五六七八九十百零两\d]+\s*[章部节篇]\s*[：:、.]?\s*",
)
# 译文侧要剥的前缀：第二十二章：/ 1. / （一）
STRIP_TR = (
    r"^第\s*[一二三四五六七八九十百零两\d]+\s*[章部节篇]\s*[：:、.]?\s*",
    r"^\d+\s*[.)、]\s*",
    r"^[（(]\s*[一二三四五六七八九十\d]+\s*[)）]\s*",
)


def _strip_prefix(s: str, pats) -> str:
    s = s.strip()
    for _ in range(3):                       # 允许叠加（如 "1) Chapter 2: X"）
        for p in pats:
            s2 = re.sub(p, "", s, flags=re.I if p is STRIP_SRC[0] else 0)
            if s2 != s:
                s = s2
    return s.strip().strip("“”\"'‘’《》").strip()


def _heading_key(s: str) -> str:
    c = _strip_prefix(s, STRIP_SRC)
    c = re.sub(r"\s+", " ", c).strip().strip(".。．")
    return c.lower()


def _tr_core(t: str) -> str:
    c = _strip_prefix(t, STRIP_TR)
    return re.sub(r"\s+", " ", c).strip()


def heading_report(book_dir: Path, nums: list, exc, min_core: int = 8,
                   max_line: int = 100):
    """检查 H：剥掉结构前缀后，同一标题的译文是否唯一。

    【2026-12-12】含「〔待定〕」占位符的组整体跳过——与 G 同理：目录行占位符 vs
    正文标题正式译文，剥前缀后必然不唯一，而这是预期状态（见文件头 PENDING 说明）。
    H 同样参与退出码计算，不跳过即自锁。
    """
    groups = {}
    for n, ln, s, t in _line_pairs(book_dir, nums):
        ss = s.strip()
        if not ss or len(ss) > max_line:
            continue
        k = _heading_key(ss)
        if len(k) < min_core:
            continue
        groups.setdefault(k, []).append((n, ln, ss, _tr_core(t)))
    reps = {k: v for k, v in groups.items() if len(v) >= 2}
    div, pending_skipped = [], 0
    for k, rows in sorted(reps.items()):
        if len({r[2] for r in rows}) <= 1:   # 整行完全相同 → 属 G 的范围，H 不重复报
            continue
        cores = {r[3] for r in rows}
        if len(cores) <= 1:
            continue
        # 【2026-12-12】组内任一处是占位符 → 归 pending_report 管，H 不问责。
        # 直接查 rows[3]（剥前缀后的译核）即可：「〔待定〕」不是结构前缀，
        # _tr_core 不会把它剥掉，所以标记一定还在核里。
        if any(has_pending(r[3]) for r in rows):
            pending_skipped += 1
            continue
        if any(exc.covers(n, ln, rows[0][2]) for n, ln, _s, _t in rows):
            continue
        div.append((rows[0][2], rows, cores))
    print("")
    print("【H 标题规范化比对】可比对标题 %d 组；剥前缀后译文不唯一 %d 组%s"
          % (len(reps), len(div),
             "（另有 %d 组含〔待定〕占位符，归占位符报告）" % pending_skipped
             if pending_skipped else ""))
    print("    针对 G 的盲区：目录行「Chapter 22: X」与正文行「X」整行并不相同，")
    print("    G 比不了；H 先剥掉 Chapter N: / Part X: / 1) / 第N章： 再比。")
    for s, rows, cores in div[:20]:
        print("  ✗ %s  （%d 处，译文 %d 种）" % (s[:66], len(rows), len(cores)))
        for c in sorted(cores):
            locs = ["chunk-%03d:L%d" % (r[0], r[1]) for r in rows if r[3] == c]
            print("        %s" % (c[:64] or "(空)"))
            print("             %s" % ", ".join(locs[:6]))
    if len(div) > 20:
        print("  …（共 %d 组，其余略）" % len(div))
    if not reps:
        print("  ✓ 无可比对的标题")
    elif not div:
        print("  ✓ 无")
    return len(div)


# ── I. 未翻译残留 ──
LOWER_WORD = re.compile(r"\b[a-z]{2,}\b")
CJK = re.compile(r"[\u4e00-\u9fff]")
LONG_EN = re.compile(r"(?:[A-Za-z][A-Za-z'’\-]*\s+){7,}[A-Za-z][A-Za-z'’\-]*")
# 判定前要剔除的两类"合法拉丁文"，否则全是误报：
URLISH = re.compile(r"(?:https?://|www\.)\S+")          # URL 里的 calibre、com 会被当成"小写词"
PAREN_SPAN = re.compile(r"[（(][^（）()]{0,300}[）)]|\[[^\[\]]{0,300}\]")  # 括注原文是协议允许的形式


def untranslated_report(book_dir: Path, nums: list, exc):
    """检查 I：源文是英文散文而译文仍是拉丁文（整行漏译 / 行内长英文残留）。"""
    whole, inside = [], []
    for n, ln, s, t in _line_pairs(book_dir, nums):
        ss, ts = s.strip(), t.strip()
        if not ss or not ts or exc.covers(n, ln, ss):
            continue
        # I1 整行未译：源文是散文（≥3 个小写词，长度≥40），译文一个汉字都没有
        #    用"小写词"而不是"任意英文词"来界定散文——公司名/地址是 Title Case，
        #    会自然被排除（HarperCollins Publishers Australia Pty. Ltd. 无小写词）。
        #    先剔除 URL：否则 "www.npr.org/transcripts/..." 会被当成含小写词的散文。
        prose = URLISH.sub(" ", ss)
        if len(prose) >= 40 and len(LOWER_WORD.findall(prose)) >= 3 and not CJK.search(ts):
            whole.append((n, ln, ss, ts))
            continue
        # I2 行内残留：译文里有汉字，但夹着 ≥8 个连续英文词。
        #    先剔除括号跨度——协议本就允许"《中文名》（Original Title）"这种括注原文。
        if CJK.search(ts):
            m = LONG_EN.search(PAREN_SPAN.sub(" ", ts))
            if m:
                inside.append((n, ln, ss, m.group(0)))
    print("")
    print("【I 未翻译残留】整行未译 %d 处；行内长英文残留 %d 处" % (len(whole), len(inside)))
    print("    判定：源文行是英文散文（≥3 个小写词、长度≥40）而译文无汉字 = 整行漏译；")
    print("    译文有汉字但夹 ≥8 连续英文词 = 行内残留。Title Case 的公司名/地址不算散文。")
    for n, ln, ss, ts in whole[:12]:
        print("  ✗ chunk-%03d:L%d 整行未译" % (n, ln))
        print("        源: %s" % ss[:88])
        print("        译: %s" % ts[:88])
    if len(whole) > 12:
        print("  …（整行未译共 %d 处）" % len(whole))
    for n, ln, ss, run in inside[:8]:
        print("  ✗ chunk-%03d:L%d 行内残留 %d 词" % (n, ln, len(run.split())))
        print("        %s" % run[:88])
    if len(inside) > 8:
        print("  …（行内残留共 %d 处）" % len(inside))
    if not whole and not inside:
        print("  ✓ 无")
    return len(whole) + len(inside)


# ── K. 标识符原样保留 ──
PAT_URL = re.compile(r"(?:https?://|www\.)[^\s，。；、）)】\"'”]+")
PAT_DOI = re.compile(r"\b10\.\d{4,9}/[^\s，。；）)\"'”]+")
PAT_ISBN = re.compile(r"ISBN[-\s:：]*(?:97[89][-\s]?)?[\d][\d\-\s]{8,}[\dXx]")
PAT_YEAR_CITE = re.compile(r"[(（][^()（）]{0,80}?,\s*((?:1[5-9]|20)\d{2})\s*[)）]")
PAT_POST = re.compile(r"\b[A-Z]{1,2}\d{1,2}[A-Z]?\s?\d[A-Z]{2}\b")

K_LABELS = {
    "URL": PAT_URL, "DOI": PAT_DOI, "ISBN": PAT_ISBN,
    "引文年份": PAT_YEAR_CITE, "邮编": PAT_POST,
}


def identifier_report(book_dir: Path, nums: list, exc):
    """检查 K：源文的标识符必须逐字出现在译文（URL/DOI/ISBN/引文年份/邮编）。"""
    hits = {k: [] for k in K_LABELS}
    for n, ln, s, t in _line_pairs(book_dir, nums):
        ss, ts = s.strip(), t.strip()
        if not ss or not ts or exc.covers(n, ln, ss):
            continue
        for label, pat in K_LABELS.items():
            toks = set()
            for m in pat.finditer(ss):
                tok = m.group(1) if m.groups() else m.group(0)
                toks.add(tok.strip().rstrip(").,;"))
            for tok in sorted(toks):
                if not tok:
                    continue
                if label == "ISBN":
                    # ISBN 只比数字：译文里的全角冒号「ISBN：9780…」是正确写法，
                    # 拿含半角冒号的整串去比会误报
                    want, have = re.sub(r"\D", "", tok), re.sub(r"\D", "", ts)
                else:
                    want = re.sub(r"\s+", "", tok)
                    have = re.sub(r"\s+", "", ts)
                if want and want in have:
                    continue
                hits[label].append((n, ln, tok, ss, ts))
    total = sum(len(v) for v in hits.values())
    print("")
    print("【K 标识符原样保留】缺失 %d 处（协议要求逐字保留）" % total)
    for label, v in hits.items():
        print("    %-6s %d 处" % (label, len(v)))
    for label, v in hits.items():
        for n, ln, tok, ss, ts in v[:6]:
            print("  ✗ chunk-%03d:L%d %s 缺失「%s」" % (n, ln, label, tok[:60]))
            print("        译: %s" % ts[:88])
    if not total:
        print("  ✓ 无")
    return total


def hik_report(book_dir: Path, nums: list, exc):
    nH = heading_report(book_dir, nums, exc)
    nI = untranslated_report(book_dir, nums, exc)
    nK = identifier_report(book_dir, nums, exc)
    return nH, nI, nK


# ────────────────────────────────────────────────────────────────────────
# P. 目录期「待定」占位符回填进度（2026-12-12 新增）
# ────────────────────────────────────────────────────────────────────────
#
# 为什么需要它：占位符机制把"目录期瞎猜"改成"正文期定稿"，但**必须有人在收尾
# 时核对有没有漏回填**。否则占位符会悄悄跟着成品走到导出那一步——读者在目录里
# 看到一串「〔待定〕」，比看到两个不一致的译法更糟。
#
# 【不 gate 退出码】翻译途中占位符本来就该非零（目录先于正文）。若 gating，
# AI 会被逼着在目录期"为了清零"而硬译，等于把原缺陷原样装回来。所以它只报告、
# 不计入 findings，由人在收尾时读这一段。
#
# 判定用"译文行里还有没有〔待定〕"，与 G/H 的跳过逻辑同一口径（同一批行不会
# 既被 G 跳过又在这里漏报）。
def pending_report(book_dir: Path, nums: list, top: int = 40):
    """检查 P：列出所有仍未回填的「〔待定〕」占位符。返回未回填行数。"""
    rows = []
    for n, ln, s, t in _line_pairs(book_dir, nums):
        if has_pending(t):
            rows.append((n, ln, s.strip(), t.strip()))
    print("")
    print("【P 目录期占位符回填】未回填 %d 处" % len(rows))
    print("    机制：目录期遇到上下文不足以定稿的标题类短语，译成「编号 〔待定〕（原文）」，")
    print("          登记待裁定；正文期有完整上下文后定稿并回填目录行。")
    print("    收尾要求：全书完成（导出）前本项必须为 0。若非 0，说明有目录行漏了回填，")
    print("              成书后读者会在目录里看到〔待定〕——比两个不一致的译法更糟。")
    for n, ln, s, t in rows[:top]:
        print("  · chunk-%03d:L%d" % (n, ln))
        print("        源: %s" % s[:84])
        print("        译: %s" % t[:84])
    if len(rows) > top:
        print("  …（共 %d 处，其余略）" % len(rows))
    if not rows:
        print("  ✓ 无未回填的占位符")
    return len(rows)


# ────────────────────────────────────────────────────────────────────────
# J / L / M —— 数字一致性 / 交叉引用一致性 / 行内容量异常
#
# 三者同样只比对**客观事实**（数字还在不在？编号对不对得上？长度是不是离谱了？），
# 不判断"译法好不好"，所以可以同时做到高召回与低误报。
# 共同的去误伤手段：先剔除会合法变形的成分，再比对。
# ────────────────────────────────────────────────────────────────────────

PLACEHOLDER = re.compile(r"\{\{[^}]{0,40}\}\}")     # 转换器遗留的 {{id_00010}} 之类
_PLACE_SKIP = re.compile(
    r"(?:pp?\.|Chapter|Chapters|Part|Parts|Figure|Fig\.|Table|footnote|note|"
    r"ISBN|loc\.|location|edn|ed\.|vol\.|no\.)\s*$", re.I)

# J：带单位的量（统计数字几乎都落在这里），以及独立的 3 位以上数字
J_UNIT = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[,\s]\d{3})+|\d+(?:\.\d+)?)\s*"
    r"(per cent|percent|%|million|billion|trillion|thousand|"
    r"years?|months?|weeks?|days?|hours?|minutes?|seconds?|"
    r"people|participants|subjects|students|children|men|women|"
    r"times|metres?|meters?|miles?|kilometres?|kilometers?|kg|kilograms?|"
    r"pounds?|feet|inches|cm|mm|km|k)\b", re.I)
J_BIGNUM = re.compile(r"(?<![\d.,])(\d{1,3}(?:[,\s]\d{3})+|\d{3,}(?:\.\d+)?)(?![\d])")

_ZH = "零一二三四五六七八九"


def zh_num(n: int) -> str:
    """阿拉伯数字 → 中文数字（章节/页码引用两种写法都要认）。"""
    if n < 10:
        return _ZH[n]
    if n < 20:
        return "十" + (_ZH[n % 10] if n % 10 else "")
    if n < 100:
        return _ZH[n // 10] + "十" + (_ZH[n % 10] if n % 10 else "")
    if n < 1000:
        h, r = divmod(n, 100)
        s = _ZH[h] + "百"
        return s if r == 0 else s + ("零" + _ZH[r] if r < 10 else zh_num(r))
    return str(n)


def _flat(s: str) -> str:
    """压掉空格与各种千位分隔符，供大数字比对。"""
    return re.sub(r"[\s,\u00a0\u2009\u202f]", "", s)


_ZH_U = ["", "十", "百", "千"]
_ZH_BIG = ["", "万", "亿"]


def _zh_under10000(n: int) -> str:
    s, res, zero = str(n), "", False
    for i, ch in enumerate(s):
        d, pos = int(ch), len(s) - i - 1
        if d == 0:
            zero = True
            continue
        if zero and res:
            res += "零"
        zero = False
        if not (pos == 1 and d == 1 and not res):   # 15 → 十五，不是一十五
            res += _ZH[d]
        res += _ZH_U[pos]
    return res


def zh_int(n: int) -> str:
    """阿拉伯数字 → 中文数字（1 26000 → 十二万六千）。"""
    n = int(n)
    if n == 0:
        return "零"
    if n < 0:
        return "负" + zh_int(-n)
    parts, unit = [], 0
    while n > 0:
        seg = n % 10000
        if seg:
            if unit < len(_ZH_BIG):
                parts.append(_zh_under10000(seg) + _ZH_BIG[unit])
            else:                       # 超出「亿」的段直写阿拉伯数字（极罕见，且不该走到）
                parts.append(str(seg))
        elif parts and not parts[-1].endswith("零"):
            parts.append("零")
        n //= 10000
        unit += 1
    return "".join(reversed(parts)).strip("零") or "零"


def zh_dec(x: float) -> str:
    """2.7 → 二点七"""
    s = ("%g" % x)
    if "." not in s:
        return zh_int(int(float(s)))
    a, b = s.split(".")
    return zh_int(int(a)) + "点" + "".join(_ZH[int(c)] for c in b)


def _num_candidates(flat: str, unit: str) -> set:
    """一个数字在译文里所有"合法写法"的候选串。

    ★ 本项目实测出的关键事实：中文译文里数字**大量写成中文数字**——
      the 1970s → 二十世纪七八十年代；3.6 billion → 三十六亿；
      126,000 → 十二万六千。纯数字比对会满屏误报，必须认这些写法。
    """
    c = set()
    try:
        x = float(flat)
    except ValueError:
        return c
    c.add(flat)
    u = (unit or "").lower()
    SCALE = {"million": 1e6, "billion": 1e9, "trillion": 1e12, "k": 1e3}
    V = x * SCALE[u] if u in SCALE else x          # ★ 一律换成**绝对值**再生成候选
    if abs(V - round(V)) < 1e-9:
        c.add(zh_int(int(round(V))))
    else:
        c.add(zh_dec(V))
    if abs(x - round(x)) < 1e-9:
        c.add(zh_int(int(round(x))))
    else:
        c.add(zh_dec(x))
    # 中文大数的书写法：绝对值的中文分解（350 million → 三亿五千万）
    # 加上以万/亿为单位的阿拉伯写法（12.6万、3.5亿）
    if V >= 1e4:
        c.add("%g万" % (V / 1e4))
        c.add("%g万" % (round(V / 1e4)))
    if V >= 1e8:
        c.add("%g亿" % (V / 1e8))
        c.add("%g亿" % (round(V / 1e8)))
    mult = {"million": ("%g万", 100), "billion": ("%g亿", 10),
            "trillion": ("%g亿", 10000)}.get(u)   # 原文量词写法（3.6 billion → 36亿）
    if mult:
        c.add(mult[0] % (x * mult[1]))
    if u in ("per cent", "percent", "%"):
        if abs(x - round(x)) < 1e-9:
            c.add("百分之" + zh_int(int(round(x))))
            n = int(round(x))
            if 10 <= n <= 90 and n % 10 == 0:
                c.add(zh_int(n // 10) + "成")      # 70 per cent → 七成
            if n == 50:
                c |= {"半数", "一半", "五成"}
        else:
            c.add("百分之" + zh_dec(x))
    if len(flat) == 4 and flat.isdigit() and 1500 <= int(flat) <= 2099:
        y = int(flat)
        cent = (y - 1) // 100 + 1
        zs = {y % 100, cent, y // 100}
        if y % 100 == 0:
            zs.add(cent + 1)                       # the 1500s → 十六世纪
        for z in zs:
            if z:
                c |= {str(z).zfill(2), "%g世纪" % z, zh_int(z) + "世纪", str(z) + "世纪"}
    # 两/二的合法互换：两万七千（不是二万七千）。只替"廿位之外的"二，
    # 避免把「十二万」错替成「十两万」。
    out = set()
    for v in c:
        out.add(v)
        out.add(re.sub(r"(?<!十)二(?=[百千万亿])", "两", v))
    return {v for v in out if v}


def number_report(book_dir: Path, nums: list, exc):
    """检查 J：源文的量（数字）是否仍出现在译文——认阿拉伯数字与中文数字两种写法。"""
    hits = []
    for n, ln, s, t in _line_pairs(book_dir, nums):
        ss, ts = s.strip(), t.strip()
        if not ss or not ts or exc.covers(n, ln, ss):
            continue
        ss = PLACEHOLDER.sub(" ", ss)
        ts = PLACEHOLDER.sub(" ", ts)
        flat_t, raw_t = _flat(ts), ts
        toks = {}
        for m in J_UNIT.finditer(ss):
            toks[_flat(m.group(1))] = (m.group(1), m.group(2))
        for m in J_BIGNUM.finditer(ss):
            num = m.group(1)
            pre = ss[max(0, m.start() - 12):m.start()]
            if _PLACE_SKIP.search(pre):          # 章号/页码/图号/ISBN 之类会合法变形
                continue
            toks.setdefault(_flat(num), (num, ""))
        for flat, (orig, unit) in toks.items():
            if not flat or len(re.sub(r"\D", "", flat)) > 6:
                continue                    # 7 位以上多为 ISBN/编号/时间戳，属 K 的范围
            if any(v in raw_t or v in flat_t for v in _num_candidates(flat, unit)):
                continue
            hits.append((n, ln, orig, ss, ts))
    print("")
    print("【J 数字一致性】源文数字未出现在译文 %d 处" % len(hits))
    print("    认**阿拉伯数字与中文数字两种写法**：the 1970s→二十世纪七八十年代、")
    print("    3.6 billion→三十六亿、126,000→十二万六千、74 per cent→百分之七十四。")
    print("    只看带单位的量与 3 位以上数字；章号/页码/图号/ISBN 前缀的自动跳过。")
    for n, ln, num, ss, ts in hits[:14]:
        print("  ✗ chunk-%03d:L%d 数字「%s」未出现" % (n, ln, num))
        print("        源: %s" % ss[:86])
        print("        译: %s" % ts[:86])
    if len(hits) > 14:
        print("  …（共 %d 处）" % len(hits))
    if not hits:
        print("  ✓ 无")
    return len(hits)


# L：交叉引用（第 N 章 / 第 N 页 / 位置 N）
L_CHAP = re.compile(r"\bChapters?\s+(\d+)", re.I)
L_PAGE = re.compile(r"\b(?:pp?\.|pages?)\s*(\d+)", re.I)
L_LOC = re.compile(r"\b(?:loc\.|location)s?\s*(\d+)", re.I)


def xref_report(book_dir: Path, nums: list, exc):
    """检查 L：交叉引用的编号是否与源文一致。"""
    hits = []
    for n, ln, s, t in _line_pairs(book_dir, nums):
        ss, ts = s.strip(), t.strip()
        if not ss or not ts or exc.covers(n, ln, ss):
            continue
        flat_t = _flat(ts)
        for label, pat, need_zh in (("章引用", L_CHAP, True),
                                    ("页码", L_PAGE, False),
                                    ("位置", L_LOC, False)):
            for m in pat.finditer(ss):
                num = m.group(1)
                ok = num in ts or num in flat_t
                if not ok and need_zh:
                    # 目录用「第十二章」、正文引用可能用「第12章」——两种都要认
                    ok = ("第%s章" % zh_num(int(num))) in ts or ("第%s章" % zh_num(int(num))) in flat_t
                if not ok:
                    hits.append((n, ln, label, num, ss, ts))
    print("")
    print("【L 交叉引用一致性】编号对不上 %d 处" % len(hits))
    print("    章引用接受「第12章」与「第十二章」两种写法；页码/位置只要求数字保留。")
    for n, ln, label, num, ss, ts in hits[:12]:
        print("  ✗ chunk-%03d:L%d %s「%s」在译文中找不到" % (n, ln, label, num))
        print("        源: %s" % ss[:86])
        print("        译: %s" % ts[:86])
    if len(hits) > 12:
        print("  …（共 %d 处）" % len(hits))
    if not hits:
        print("  ✓ 无")
    return len(hits)


# M：行内容量异常（漏译/增译的第二道网）
def volume_report(book_dir: Path, nums: list, exc, low: float = 0.08,
                  high: float = 2.5):
    """检查 M：单行长度比的**极端**离群 = 疑似漏译或增译。

    ⚠ 这是本工具里**最弱**的一项，理由是数据而非猜测：实测五本书的长度比
    （译文字数/源文字数）p5≈0.26、中位数≈0.31–0.41、**p95≈0.58–1.04**。
    也就是说"译文和源文差不多长"在本书系里是**常态**，任何按中位数倍数
    （如 2.5×中位）设的阈值都会把大量正常行判为"增译"（实测误报 179/115/118 条）。
    所以这里只用**绝对极端阈值**：命中数降到 0–1 条，只在真的离谱时才响。
    需要人工细看时用 --volume-low/--volume-high 自行调紧。
    """
    rows = []
    for n, ln, s, t in _line_pairs(book_dir, nums):
        ss = PLACEHOLDER.sub(" ", s).strip()
        ts = PLACEHOLDER.sub(" ", t).strip()
        if not ss or not ts:
            continue
        rows.append((n, ln, len(ss), len(ts), ss, ts))
    base = sorted(r[3] / r[2] for r in rows if r[2] >= 40)
    med = base[len(base) // 2] if base else 0.0

    def q(f):
        return base[min(len(base) - 1, int(len(base) * f))] if base else 0.0

    hits = []
    for n, ln, sl, tl, ss, ts in rows:
        if exc.covers(n, ln, ss):
            continue
        r = tl / sl
        if sl >= 100 and tl <= 15:
            hits.append(("近空", n, ln, sl, tl, ss, ts, r))
        elif sl >= 80 and r < low:
            hits.append(("严重压缩", n, ln, sl, tl, ss, ts, r))
        elif sl >= 40 and r > high:
            hits.append(("严重膨胀", n, ln, sl, tl, ss, ts, r))
    print("")
    print("【M 行内容量异常】%d 处（阈值 压缩<%.2f / 膨胀>%.2f）" % (len(hits), low, high))
    print("    本书长度比分布：p5=%.2f 中位=%.2f p95=%.2f 最大=%.2f 最小=%.2f（占位符已剔除）"
          % (q(.05), med, q(.95), base[-1] if base else 0, base[0] if base else 0))
    print("    本项只看**极端**离群：中英对译长度比 0.8 属常态，按中位数倍数设阈值必然误报。")
    for kind, n, ln, sl, tl, ss, ts, r in sorted(hits, key=lambda x: x[7])[:14]:
        print("  ✗ chunk-%03d:L%d %s 源%d字→译%d字（比 %.2f）" % (n, ln, kind, sl, tl, r))
        print("        源: %s" % ss[:86])
        print("        译: %s" % ts[:86])
    if len(hits) > 14:
        print("  …（共 %d 处）" % len(hits))
    if not hits:
        print("  ✓ 无")
    return len(hits)


def jlm_report(book_dir: Path, nums: list, exc, vlow: float = 0.08,
               vhigh: float = 2.5):
    nJ = number_report(book_dir, nums, exc)
    nL = xref_report(book_dir, nums, exc)
    nM = volume_report(book_dir, nums, exc, vlow, vhigh)
    return nJ, nL, nM


# ────────────────────────────────────────────────────────────────────────
# N. 索引覆盖度（集合级；免疫重排与截断误伤）
#
# 来源即原理：原书索引是一份**作者亲手挑选、按页码定位**的核心词条表。
# 对一本 30 万词的书，445 个被作者点名立目的词条，就是这本书"重要的名词"清单。
# 这份清单与术语表的差集 = 还没收编的补录候选 —— 比任何 --discover 猜测都准。
#
# 为什么必须是【集合级】而不是位置级：索引与术语表是两种**异构**结构
# （索引用 Surname, Forename 倒装；术语表用自然序），硬按行比对必然满屏误报。
# 集合级只问两个问题：覆盖了吗？同一个核心词出现几条？——没有对齐问题。
# 实测：朴素比对 93% 不在表内；规范化（倒装姓名 + 去冠词 + 折叠引导词）
# 后降到 40%，剩下的正是真缺口（Albania / Brexit / Black Death / Apple …）。
# ────────────────────────────────────────────────────────────────────────

# 索引进入词之前先剥掉的内容：引导词引号 / 目录里的页码
_IDX_LINE = re.compile(r"^(.{2,200}?)[:,\s]\s*\d{1,4}([–\-,]\s?\d{1,4})*[，,;]?\s*$")
_IDX_NOPAGE = re.compile(r"[,，]?\s*\d{1,4}([–\-,，]\s?\d{1,4})*\s*$")
_LEAD_THE = re.compile(r"^(the|a|an)\s+", re.I)


def _idx_core(entry: str) -> str:
    """单个索引词条 → 归一化核心词（与术语表可比的形式）。"""
    s = entry.strip()
    s = s.strip("“”‘’\"'").strip()
    s = _IDX_NOPAGE.sub("", s).strip()           # 去页码尾巴
    s = _LEAD_THE.sub("", s).strip()             # 去冠词
    s = re.sub(r"[^\w\u4e00-\u9fff'’\-–—&, ]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def _norm_gloss_key(original: str) -> set:
    """术语表原文 → 归一化键集合。

    术语表多用人名自然序（Daron Acemoglu），索引用倒装（Acemoglu, Daron），
    所以**两侧都要生成对方的形式**：
      · 自然序 "a b" → 追加 "b, a"
      · 倒装 "a, b" → 追加 "b a"
    另折叠常见引导词（science of X ↔ X）与后缀差异（Amish ↔ amish people
    这类容差交给调用方做首词匹配，不在这里猜）。
    """
    keys = set()
    s = _idx_core(original)
    if not s:
        return keys
    # \w 含带音符字母（é/í/ü…）：[a-z] 不含，曾致 García/Bacete 类四词人名
    # 的倒装还原静默失效（真事：bacete, francisco juan garcía 悬在差集里）
    W = r"[\w'’\-]+"
    keys.add(s)
    m = re.match(r"^(.+?),\s*([\w'’\-]+(?:\s+[\w'’\-]+)*)$", s)
    if m and 1 <= len(m.group(1).split()) <= 3 and len(m.group(2).split()) <= 3:
        keys.add("%s %s" % (m.group(2), m.group(1)))      # 倒装 → 自然序
    else:
        w = s.split(" ")
        if 2 <= len(w) <= 4 and all(re.fullmatch(W, x) for x in w):
            # 自然序 → 倒装（姓氏即末词）：francisco juan garcía bacete
            # → bacete, francisco juan garcía —— 与索引的倒装形同构
            keys.add("%s, %s" % (w[-1], " ".join(w[:-1])))
    m2 = re.match(r"^(.+?),\s*(?:science of|study of|theory of|the)\s*$", s)
    if m2:
        keys.add(m2.group(1))
    return keys


def _idx_keys(core: str) -> set:
    """索引核心词 → 键集合（含倒装还原）。"""
    keys = {core}
    # 倒装还原（仅在能命中术语表时才有意义，见 _idx_hit 的用法）：
    # casa, giovanni della → giovanni della casa。保守起见只处理"逗号后是 2-3 词"
    # 的形态——地名带逗号（alameda county, california）不会因此误命中，
    # 因为还原形 california alameda county 本就不在表里，无害。
    m = re.match(r"^(.+?),\s*([\w'’\-]+(?:\s+[\w'’\-]+)*)$", core)
    if m and len(m.group(2).split()) <= 3 and len(m.group(1).split()) <= 4:
        keys.add("%s %s" % (m.group(2), m.group(1)))
    return keys


def find_index_extent(book_dir: Path, nums: list):
    """定位正文索引的起止。

    取**最后一个**独立的 INDEX 标记：目录页里也会出现 Index 行（实测本书
    目录区出现 2 次），而正文索引在书末——第一个匹配几乎必然落在目录上。
    止点取其后的 About the Author / About the Publisher。
    """
    start = None
    for n, ln, s, t in _line_pairs(book_dir, nums):
        ss = s.strip()
        if ss.upper() == "INDEX" and len(ss) < 12:
            start = (n, ln)                     # 持续覆盖 → 最后一个
    if start is None:
        return None
    stop = None
    for n, ln, s, t in _line_pairs(book_dir, nums):
        if (n, ln) <= start:
            continue
        if re.match(r"^About the (Author|Publisher)\b", s.strip(), re.I):
            stop = (n, ln)
            break
    if stop is None:
        stop = (nums[-1] + 1, 1)                # 到书末
    return start, stop


def index_report(book_dir: Path, nums: list, terms: list, exc, top: int = 30,
                 deprecated_originals: set = None):
    """检查 N：原书索引词条 vs 术语表的覆盖度（集合级）。

    【2026-12-12】新增 deprecated_originals：已废弃术语的原文也计入 gkeys
    （"已覆盖"），与 --discover 同理——否则一个被明确裁定"不该入表"的词会
    永远挂在差集里当"补录候选"，废弃就白做了。
    """
    ext = find_index_extent(book_dir, nums)
    if ext is None:
        print("")
        print("【N 索引覆盖度】未找到正文索引（无独立 INDEX 标记）——跳过")
        return 0
    (sn, sl), (en, el) = ext
    entries = []
    for n, ln, s, t in _line_pairs(book_dir, nums):
        if (n, ln) <= (sn, sl) or (n, ln) >= (en, el):
            continue
        ss = s.strip()
        if not ss or exc.covers(n, ln, ss):
            continue
        if not _IDX_LINE.match(ss):
            continue
        # 主词条 = 第一个分号前的整段；再取冒号前的主词（age, 309; … → age）
        main = ss.split(";")[0]
        head = main.split(":")[0]
        c = _idx_core(head)
        if c and len(c) >= 3 and not re.fullmatch(r"[\d\W_]+", c):
            entries.append((c, n, ln, head.strip()))
    # 与术语表求差集（双侧键集合求交；另做首词容差，如 Amish ↔ amish people）
    gkeys = set()
    for t in terms:
        gkeys |= _norm_gloss_key(t.original)
    # 【2026-12-12】已废弃术语的原文也算"已覆盖"（见函数 docstring）
    for original in (deprecated_originals or ()):
        gkeys |= _norm_gloss_key(original)
    gfirst = {k.split(" ")[0].split(",")[0] for k in gkeys if k}
    missing = []
    for c, n, ln, h in entries:
        if _idx_keys(c) & gkeys:
            continue
        first = c.split(" ")[0].split(",")[0]
        if first and first in gfirst and len(c) <= len(first) + 8:
            continue                            # amish ↔ amish people 这类首词容差
        missing.append((c, n, ln, h))
    dup = {}
    for c, n, ln, h in entries:
        dup.setdefault(c, []).append((n, ln))
    dups = {c: v for c, v in dup.items() if len(v) > 1}
    print("")
    print("【N 索引覆盖度】索引词条 %d 条；术语表 %d 行" % (len(entries), len(terms)))
    print("    差集 %d 条 = 补录候选（作者亲选词条，按页码定位，比 --discover 准）"
          % len(missing))
    print("    集合级判定：只问『覆盖了吗』，不按行比对（免疫重排与截断误伤）")
    for c, n, ln, h in missing[:top]:
        print("      ✗ %s  (chunk-%03d:L%d)" % (c[:64], n, ln))
    if len(missing) > top:
        print("      …（共 %d 条，其余略）" % len(missing))
    if dups:
        print("    同一核心词在索引中出现多次（供人工确认是否同一条）:")
        for c, v in list(dups.items())[:8]:
            print("      · %s ×%d  %s" % (c[:56], len(v),
                                         ", ".join("chunk-%03d:L%d" % x for x in v[:4])))
    if not missing and not dups:
        print("  ✓ 索引词条全部在术语表内")
    return len(missing)


# ────────────────────────────────────────────────────────────────────────
# 主入口
# ────────────────────────────────────────────────────────────────────────

def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(
        description="跨块一致性扫描器 v2.1：术语位置对位（两层）＋ 勿用残留 ＋ 提醒词 ＋ 术语发现")
    ap.add_argument("-s", "--slug", required=True, help="书目 slug")
    ap.add_argument("-r", "--root", default=None, help="工作区根目录")
    ap.add_argument("--stage", choices=["final", "review", "both"], default="final",
                    help="译文来源：final=translations/(默认)，review=审校稿，both=再查分歧")
    ap.add_argument("--from", dest="from_", type=int, default=0, help="起始块号")
    ap.add_argument("--to", type=int, default=None, help="结束块号")
    ap.add_argument("--term", default=None, help="只检查指定术语原文（逗号分隔）")
    ap.add_argument("--tier1", default=None,
                    help="把指定术语强制提升到一层逐位置问责（逗号分隔，如 virtuosi）")
    ap.add_argument("--watch-words", default=None, help="该书专属提醒词表 TSV")
    ap.add_argument("--term-pairs", default=None, help="外部术语对 JSON（补充勿用）")
    ap.add_argument("--no-glossary", action="store_false", dest="glossary",
                    help="关闭术语对位检查(A)")
    ap.add_argument("--no-forbidden", action="store_false", dest="forbidden",
                    help="关闭勿用残留检查(B)")
    ap.add_argument("--format", choices=["summary", "detail", "tsv"],
                    default="summary", help="输出格式")
    ap.add_argument("--collisions", action="store_true",
                    help="候选/包含关系冲突检查（只跑 F）：列出「规范译法是别的写法子串」的组合")
    ap.add_argument("--repeated", action="store_true",
                    help="重复行一致性检查（只跑 G）：同一源文行的译文是否唯一")
    ap.add_argument("--no-repeated", action="store_false", dest="repeated_run",
                    help="常规运行中关闭 G 检查")
    ap.add_argument("--repeated-min", type=int, default=10,
                    help="G 检查参与比对的最小行长（默认 10，过短的行噪声大）")
    ap.set_defaults(repeated_run=True)
    ap.add_argument("--hik", action="store_true",
                    help="只跑 H+I+K：标题规范化比对 / 未翻译残留 / 标识符原样保留")
    ap.add_argument("--no-hik", action="store_false", dest="hik_run",
                    help="常规运行中关闭 H/I/K 检查")
    ap.set_defaults(hik_run=True)
    ap.add_argument("--jlm", action="store_true",
                    help="只跑 J+L+M：数字一致性 / 交叉引用一致性 / 行内容量异常")
    ap.add_argument("--index", action="store_true",
                    help="只跑 N：原书索引词条 vs 术语表的覆盖度（集合级）")
    ap.add_argument("--pending", action="store_true",
                    help="只跑 P：列出未回填的〔待定〕占位符（目录期占位机制；恒返回 0）")
    ap.add_argument("--quick", action="store_true",
                    help="只跑不依赖术语表的 G+M 组（G H I J K L M）——秒级，适合每块都跑")
    ap.add_argument("--no-jlm", action="store_false", dest="jlm_run",
                    help="常规运行中关闭 J/L/M 检查")
    ap.add_argument("--volume-low", type=float, default=0.08,
                    help="M 检查的压缩阈值（默认 0.08；调大可做人工细看）")
    ap.add_argument("--volume-high", type=float, default=2.5,
                    help="M 检查的膨胀阈值（默认 2.5）")
    ap.set_defaults(jlm_run=True)
    ap.add_argument("--discover", action="store_true", help="术语发现模式（只跑 D）")
    ap.add_argument("--discover-min", type=int, default=12, help="发现模式最小出现次数")
    ap.add_argument("--discover-top", type=int, default=50, help="发现模式最多列出条数")
    ap.add_argument("--strict-all", action="store_true",
                    help="把 Tier 2 也计入退出码")
    ap.add_argument("--exit-zero", action="store_true", help="始终返回 0")
    args = ap.parse_args()

    root = Path(args.root) if args.root else Path(__file__).resolve().parent
    book_dir = root / "books" / args.slug
    if not book_dir.is_dir():
        print("错误: 书目目录不存在: %s" % book_dir)
        return 1

    terms = parse_glossary(book_dir / "glossary.md")
    # 【2026-12-12】已废弃术语的原文集合：只给发现端（--discover / --index）用，
    # 让它们把废弃词算作"已收录"，避免一个被裁定"不该入表"的日常词被反复推荐回来。
    # 检查端用的是上面的 terms（已剔除废弃行），两者方向相反，缺一不可。
    deprecated_originals = parse_deprecated_originals(book_dir / "glossary.md")
    if args.term:
        want = {x.strip().lower() for x in args.term.split(",") if x.strip()}
        terms = [t for t in terms if t.original.lower() in want]
        if not terms:
            print("错误: --term 指定的术语在 glossary.md 中找不到"
                  "（若是已废弃的术语，请先确认是否真的要用它）")
            return 1

    chunks_dir = book_dir / "chunks"
    nums = sorted(int(re.match(r"chunk-(\d{3})\.txt$", p.name).group(1))
                  for p in chunks_dir.iterdir()
                  if re.match(r"chunk-(\d{3})\.txt$", p.name))
    nums = [n for n in nums if n >= args.from_ and (args.to is None or n <= args.to)]
    if not nums:
        print("错误: 指定范围内没有源文块")
        return 1
    lo, hi = nums[0], nums[-1]

    if args.collisions:
        nA, nB, nC1 = collision_report(book_dir, nums, terms)
        if args.exit_zero:
            return 0
        return 2 if (nA or nB) else 0

    if args.repeated:
        exc_only = Exceptions(book_dir / ".scan-exceptions")
        nG = repeated_line_report(book_dir, nums, exc_only, args.repeated_min)
        if args.exit_zero:
            return 0
        return 2 if nG else 0

    if args.hik:
        exc_only = Exceptions(book_dir / ".scan-exceptions")
        nH, nI, nK = hik_report(book_dir, nums, exc_only)
        pending_report(book_dir, nums)      # 只报告，不计入退出码（见其 docstring）
        if args.exit_zero:
            return 0
        return 2 if (nH or nI or nK) else 0

    if args.pending:
        # 单跑 P：只看占位符回填进度。恒返回 0——它不是"错误"，是待办清单。
        pending_report(book_dir, nums)
        return 0

    if args.jlm:
        exc_only = Exceptions(book_dir / ".scan-exceptions")
        nJ, nL, nM = jlm_report(book_dir, nums, exc_only,
                                args.volume_low, args.volume_high)
        if args.exit_zero:
            return 0
        return 2 if (nJ or nL or nM) else 0

    if args.index:
        exc_only = Exceptions(book_dir / ".scan-exceptions")
        nN = index_report(book_dir, nums, terms, exc_only,
                          deprecated_originals=deprecated_originals)
        if args.exit_zero:
            return 0
        return 0    # N 是补录建议（集合级差集），不 gate 退出码

    if args.quick:
        # G–M 全部不读术语表，所以很快；适合放进"每块都跑"的流程。
        exc_only = Exceptions(book_dir / ".scan-exceptions")
        nG = repeated_line_report(book_dir, nums, exc_only, args.repeated_min)
        nH, nI, nK = hik_report(book_dir, nums, exc_only)
        nJ, nL, nM = jlm_report(book_dir, nums, exc_only,
                                args.volume_low, args.volume_high)
        # 【2026-12-12】占位符进度一并报告（不计入 tot）：--quick 是每块都跑的，
        # AI 需要随时看到"还欠多少条回填"，否则漏回填要到收尾才发现。
        pending_report(book_dir, nums)
        tot = nG + nH + nI + nK + nJ + nL + nM
        print("")
        print("=" * 62)
        print("快速检查裁定（只含不依赖术语表的 G–M）: %s（合计 %d 处）"
              % ("通过" if tot == 0 else "有待裁定项", tot))
        if args.exit_zero:
            return 0
        return 2 if tot else 0

    if args.discover:
        print("发现模式：chunk-%03d..chunk-%03d，最小出现 %d 次" % (lo, hi, args.discover_min))
        rows = do_discover(book_dir, nums, terms, args.discover_min, args.discover_top,
                           deprecated_originals=deprecated_originals)
        print("glossary.md 已收录 %d 条术语%s\n"
              % (len(terms),
                 ("（另有 %d 条已废弃，不计入推荐）" % len(deprecated_originals))
                 if deprecated_originals else ""))
        print("出现次数  跨块数  英文短语                            首现")
        print("-" * 78)
        for c, nc, ph, (cn, cl) in rows:
            print("%8d  %6d  %-35s chunk-%03d:L%d" % (c, nc, ph, cn, cl))
        print("-" * 78)
        print("共 %d 条候选（启发式，供人工筛选后补录 glossary.md）" % len(rows))
        return 0

    exc = Exceptions(book_dir / ".scan-exceptions")
    watch_words = DEFAULT_WATCH_WORDS[:]
    if args.watch_words:
        watch_words = load_watch_words(Path(args.watch_words))
    extra_pairs = load_term_pairs(Path(args.term_pairs)) if args.term_pairs else {}
    promote = {x.strip().lower() for x in args.tier1.split(",")} if args.tier1 else set()

    n_specific = sum(1 for t in terms if t.specific)
    print("===== %s ｜ chunk-%03d..chunk-%03d ｜ 译文来源: %s ====="
          % (args.slug, lo, hi, args.stage))
    print("glossary.md: %d 条术语（其中高辨识度 %d 条可进一层问责）%s%s"
          % (len(terms), n_specific,
             "；--term 过滤生效" if args.term else "",
             ("；另有 %d 条已废弃（不参与检查）" % len(deprecated_originals))
             if deprecated_originals else ""))
    if exc.count:
        print("例外登记: %d 条（books/%s/.scan-exceptions）" % (exc.count, args.slug))
    print("提醒词: %s" % ("%d 个（命中仅为提示，非判定）" % len(watch_words)
                          if watch_words else "未启用（默认不启用；用 --watch-words 指定该书专属表）"))
    print("")

    r = scan(book_dir, terms, nums, args.stage, watch_words, extra_pairs, exc,
             args.glossary, args.forbidden, bool(watch_words), promote)

    print("【前置守卫】源文/译文行·空行对位")
    if r["parity_bad"]:
        print("  ✗ 对位前提不成立、已跳过逐位置问责的块 %d 个:" % len(r["parity_bad"]))
        for n, a, b in r["parity_bad"][:10]:
            print("      chunk-%03d: 源文 %d 行 / 译文 %d 行" % (n, a, b))
        if len(r["parity_bad"]) > 10:
            print("      …（共 %d 个）" % len(r["parity_bad"]))
    else:
        print("  ✓ 全部 %d 块行数与空行模式一致，位置对位可用"
              % (len(nums) - len(r["missing"])))
    if r["missing"]:
        print("  · 缺文件的块: %s" % ", ".join("chunk-%03d" % n for n in r["missing"]))

    s = r["stats"]
    print("")
    print("【A 术语对位】源文命中 %d 处（涉及 %d 条术语），逐一问责 %d 处"
          % (s["positions"], s["terms_present"], s["positions"]))
    if s.get("pending_skipped"):
        # 让跳过这件事可见：否则读者看到"命中数变少"会以为检查变弱了。
        print("  · 占位符行跳过 %d 处（目录期保留英文原文属预期，非漂移；"
              "与 G/H 同一口径）" % s["pending_skipped"])
    print("  一层 Tier 1｜位置漂移（须裁定）: %d 处" % len(r["tier1"]))
    print("  二层 Tier 2｜术语表口径与正文不符（供对表）: %d 条术语"
          % len(r["tier2"]))
    print("")
    print("【B 勿用残留】%s"
          % ("✗ %d 处" % len(r["forbidden"]) if r["forbidden"] else "✓ 0 处"))
    print("【C 提醒词】%s" % ("%d 处（提示，不需修正）" % len(r["watch"])
                              if watch_words else "未启用"))

    diverge = []
    if args.stage == "both":
        diverge = check_review_final_divergence(book_dir, nums)
        print("【E 审校稿/成品分歧】%s"
              % ("✗ %s" % ", ".join("chunk-%03d" % n for n in diverge) if diverge
                 else "✓ 逐字一致"))

    fmt = args.format

    if r["tier1"]:
        if fmt == "tsv":
            print("\n类型\t块\t行\t原文\t规范译法\t候选\t该行实际内容")
            for h in r["tier1"]:
                print("位置漂移\tchunk-%03d\t%d\t%s\t%s\t%s\t%s"
                      % (h["chunk"], h["line"], h["original"], h["approved"],
                         "／".join(h["candidates"]), h["target"]))
        else:
            print("")
            print("───── 一层 Tier 1：位置漂移明细（同一术语此处未合口径、别处合口径）─────")
            for h in r["tier1"]:
                print("  ✗ chunk-%03d:L%d  「%s」应含「%s」%s"
                      % (h["chunk"], h["line"], h["original"], h["approved"],
                         ("（候选: %s）" % "／".join(h["candidates"])) if h["candidates"] else ""))
                if fmt == "detail":
                    print("      源文: %s" % h["src"][:110])
                    print("      译文: %s" % h["target"][:110])
                else:
                    print("      译文: %s" % h["target"][:90])

    if r["tier2"]:
        if fmt == "tsv":
            for h in r["tier2"]:
                print("表与正文不符\t-\t%d/%d\t%s\t%s\t%s\t%s"
                      % (h["unmet"], h["total"], h["original"], h["approved"],
                         "／".join(h["candidates"]),
                         " | ".join("chunk-%03d:L%d" % (e["chunk"], e["line"])
                                    for e in h["examples"])))
        else:
            print("")
            print("───── 二层 Tier 2：术语表口径与正文不符（按术语汇总，不分位置刷屏）─────")
            for h in sorted(r["tier2"], key=lambda x: -x["unmet"]):
                tag = "高辨识度但全书未合口径" if h["specific"] else "日常词/泛用词"
                print("  · %s → 表中作「%s」；源文出现 %d 次，其中 %d 次未合口径（%s）"
                      % (h["original"], h["approved"], h["total"], h["unmet"], tag))
                if h["candidates"]:
                    print("      候选: %s" % "／".join(h["candidates"]))
                for e in h["examples"]:
                    print("      chunk-%03d:L%d  译文: %s"
                          % (e["chunk"], e["line"], e["target"][:80]))

    if r["forbidden"]:
        if fmt == "tsv":
            for h in r["forbidden"]:
                print("勿用残留\tchunk-%03d\t%d\t%s\t%s\t%s\t%s"
                      % (h["chunk"], h["line"], h["original"], h["approved"],
                         h["found"], h["target"]))
        else:
            print("")
            print("───── 勿用残留明细 ─────")
            by = {}
            for h in r["forbidden"]:
                by.setdefault((h["original"], h["found"]), []).append(h)
            for (orig, found), hits in sorted(by.items(), key=lambda x: -len(x[1])):
                print("  ✗ %s 勿用「%s」（应「%s」）: %d 处"
                      % (orig, found, hits[0]["approved"], len(hits)))
                print("      %s" % ", ".join("chunk-%03d:L%d" % (h["chunk"], h["line"])
                                             for h in hits))

    if r["watch"]:
        by = {}
        for h in r["watch"]:
            by.setdefault(h["word"], []).append(h)
        print("")
        print("───── 提醒词汇总（提示，非判定）─────")
        for w, hits in sorted(by.items(), key=lambda x: -len(x[1])):
            print("  「%s」: %d 处（%d 块）"
                  % (w, len(hits), len({h["chunk"] for h in hits})))

    # ── F. 自相矛盾速查（A 类；便宜，常规运行顺带跑）──
    self_contra = self_contradictions(terms) if args.glossary else []
    print("")
    if self_contra:
        print("【F 候选/包含关系】A 类自相矛盾 %d 组（必须修；完整报告见 --collisions）"
              % len(self_contra))
        for original, ki, vi, kj, vj in self_contra[:5]:
            print("  ✗ 原文「%s」：%s（%s） ⊂ %s（%s）" % (original, vi, ki, vj, kj))
        if len(self_contra) > 5:
            print("  …（共 %d 组）" % len(self_contra))
    else:
        print("【F 候选/包含关系】A 类自相矛盾 0 组")

    # ── G. 重复行一致性（不依赖术语表；常规运行顺带跑）──
    nG = 0
    if args.repeated_run:
        nG = repeated_line_report(book_dir, nums, exc, args.repeated_min)

    # ── H/I/K. 标题规范化 / 未翻译残留 / 标识符保留（都不依赖术语表）──
    nH = nI = nK = 0
    if args.hik_run:
        nH, nI, nK = hik_report(book_dir, nums, exc)

    # ── J/L/M. 数字 / 交叉引用 / 行内容量（同样不依赖术语表）──
    nJ = nL = nM = 0
    if args.jlm_run:
        nJ, nL, nM = jlm_report(book_dir, nums, exc,
                                args.volume_low, args.volume_high)

    # ── P. 目录期占位符回填进度（2026-12-12 新增）──
    # 故意不计入 findings：翻译途中它本来就该非零，gating 会逼着 AI 在目录期硬译。
    nP = pending_report(book_dir, nums)

    findings = (len(r["tier1"]) + len(r["forbidden"]) + len(diverge)
                + len(self_contra) + nG + nH + nI + nK + nJ + nL + nM)
    print("")
    print("=" * 62)
    if findings == 0:
        print("裁定: 通过 —— 无位置漂移、无勿用残留")
        print("说明: 零命中＝术语表覆盖到的术语，凡有一处合口径的，其每一处都合口径。")
        print("      术语表自身的覆盖度请看 --discover；Tier 2 若不为 0，"
              "那是表与正文的写法分歧，另行对表。")
    else:
        print("裁定: %d 项待裁定（位置漂移 %d ＋ 勿用残留 %d%s）"
              % (findings, len(r["tier1"]), len(r["forbidden"]),
                 " ＋ 审校稿/成品分歧 %d" % len(diverge) if diverge else ""))
        print("提示: --format detail 看上下文；确认属合理变体则登记 "
              "books/%s/.scan-exceptions" % args.slug)
    if r["tier2"]:
        print("另有 Tier 2 %d 条术语待对表（不计入退出码；--strict-all 可计入）"
              % len(r["tier2"]))
    if nP:
        print("另有 %d 处〔待定〕占位符未回填（不计入退出码；全书完成前必须清零）" % nP)
    print("=" * 62)

    if args.exit_zero:
        return 0
    if args.strict_all:
        findings += len(r["tier2"])
    return 0 if findings == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
