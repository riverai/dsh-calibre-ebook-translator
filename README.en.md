# dsh-calibre-ebook-translator

English | [中文](README.md)

> Adapting the Calibre Ebook Translator plugin to a modern agent workflow.

**This is a high-precision AI translation workflow, built for book translation.** It does not aim for a fast first draft — it treats a whole book as a long-running consistency project: a cross-session glossary and memory, three verification passes per chunk, cross-chunk consistency scans, independent review and process auditing all exist so that the hundredth chunk is as sound as the first.

This project evolved from a blog prompt (2023 edition) into a full agent workflow, refined through 74 chunks of real book translation. What started as a simple translation prompt is now a complete chunked whole-book translation system.

- **Blog**: https://www.yayaus.com/2025/02/11/calibre%E6%8F%92%E4%BB%B6ebook-translator%E6%8F%92%E4%BB%B6%E7%9A%84%E6%8F%90%E7%A4%BA%E8%AF%8D%E5%88%86%E4%BA%AB.html
- **GitHub**: https://github.com/riverai/dsh-calibre-ebook-translator

The Calibre Ebook Translator plugin has no MCP support, so early versions required manual copy-paste. A feature request was submitted to the Ebook Translator project but has not been adopted. This plugin now reads and writes chunks directly through a companion MCP server — no more manual pasting.

## What is this

A custom Agent mode for DeepSeek Harness (dsh 0.2.x): chunked whole-book translation with cross-session persistent glossary and memory capsule, independent review subagent, consistency scanning, and scripted verification. Designed for long-form translation fed by Calibre's chunk-by-chunk segmentation.

### Design stance: autonomous, but not out of control

One of this project's defining features is that the AI agent **translates, decides and advances on its own** — an entire book can run unattended (see Goal mode below). But autonomy is not licence: a human can **step in at any moment** — inspect progress, audit the process, give new instructions, or overrule a decision.

**The relationship between the AI and the human is relatively equal.** It is neither "human commands, AI executes" nor "AI decides, human rubber-stamps". It is closer to two colleagues: the AI does most of the driving and owns its judgements, while the human steps in at the critical points to correct course and supply intent. The AI's judgements are written to reports.md for review; the human's instructions are written to memory.md and become standing constraints. Both directions leave a trail — each can see what the other did and why.

**Precisely because the AI's authority is large, the process must be audited again and again.** Large authority means it decides term renderings, adjudicates review findings, judges whether a retrospective change is warranted, and decides when to move to the next chunk — all things it should do, but also a great many opportunities to "improvise". That is the single reason the protocol carries checks that look tedious (three verify runs per chunk, cross-chunk consistency scans, the hash ledger, the landed check, protocol lint): **observability for high authority**. Every one of them traces back to a real incident where the AI did, in fact, improvise.

**Translation can be paused and resumed at any time.** All state lives in files (`progress.md`, `memory.md`, `glossary.md`, `hashes.tsv`, the four-layer translation directories), not in the conversation context, so stopping at any moment loses nothing and the next session simply continues. **You can also swap models mid-book** — run a strong model over the first few dozen chunks to calibrate terminology, then switch to a cheaper one for volume, or switch back for a hard chunk. The book's state is the files, not some model's memory.

## Prerequisites (Calibre + chunking)

1. Install [Calibre](https://calibre-ebook.com/).
2. Install the Ebook Translator plugin for Calibre (search "Ebook Translator" in Calibre's plugin marketplace).
3. Open the book you want to translate in Calibre, click the Ebook Translator plugin's translate button — **you don't need to wait for it to finish translating**. You just need it to segment the book into chunks. A merge length of around **6000 tokens** is recommended.
4. Once chunking is done, you can close the plugin and Calibre — subsequent translation is handled by this workflow through MCP.

## Installing this plugin

    dsh plugin --profile web add github:riverai/dsh-calibre-ebook-translator

Or install locally:

    dsh plugin --profile web add file:<full path to this directory>

Restart `dsh web` afterwards. The mode selector will show "书籍翻译模式" (Book Translation Mode).

**This plugin also depends on a companion MCP server** (required) — see the next section.

## Companion MCP (required)

This plugin depends on a companion MCP server to read and write the Calibre translation cache directly:

- **MCP project**: https://github.com/riverai/MCP-for-Calibre-Ebook-Translator

You **must** name the MCP server `calibre-ebook-trans` (matching the hardcoded tool prefix `mcp__calibre-ebook-trans__` in the protocol). If you use a different name, all MCP tool calls in the protocol will fail to resolve.

### The MCP file pipeline: anti-hallucination + token savings

This is one of the most important engineering decisions in this workflow. The traditional MCP call pattern is `get_original` (read source into the conversation) → agent translates → `write_chunk` (pass translation string back) — text passes through the model context twice, each time risking truncation, mutation, and hallucination, while consuming large amounts of tokens.

This plugin replaces it with a **file pipeline**:

| Step | Traditional | File pipeline (this plugin) |
|---|---|---|
| Read source | `get_original` → text enters conversation → agent writes to .txt | `get_original_to_file` → MCP exports directly to local .txt, **text never enters conversation** |
| Write translation | agent outputs translation → `write_chunk` with string | `write_chunk_from_file` → pass .txt file path, MCP reads it itself, **text never enters conversation** |
| Export for rework | `get_translation` → text enters conversation | `get_translation_to_file` → export to local .txt, **text never enters conversation** |

**Result**: zero content-token cost (bulk text bypasses model context), zero truncation risk, zero generation-induced hallucination. `write_chunk_from_file` includes built-in read-back verification (`verify_mismatch` flag). CRLF is normalized to LF, UTF-8 BOM is stripped automatically.

**Why this matters — models "beautify the world"**: this pipeline does not only guard against technical errors; it guards against a *directional* kind of hallucination. AI models tend to make text read smoother, more consistent and more "correct" — so when the source contains something that clashes with what the model expects (a passage that looks redundant, an awkward construction, an implausible claim, two statements that contradict each other), it will **silently delete or smooth it over** at any of three points: saving the source, generating the translation, or writing the final back. And that content is exactly the author's real expression. Traditional MCP calls read the text into the conversation and write it back out of the conversation, giving the model two chances to "tidy up" while re-narrating it; the file pipeline keeps the text out of the model context entirely, so there is no opportunity. The independent review is the second line of defence (it too reads files, not conversation text) — only the two together keep this kind of silent distortion down.

If you prefer not to use MCP, manual mode (paste chunk source text by hand) is also available, but you lose the file pipeline's anti-hallucination guarantees and automatic read/write capability.

## Usage

### Default translation style

If you don't specify a style, the workflow uses a built-in default prioritizing **accuracy**: faithful retention of content, structure, punctuation; modern standard written language; no self-inflated literary tone but preserving the source's own register; no clichés (meaning exhaustion + semantic drift); technical terms annotated with original English on first occurrence. User-specified styles take priority and are written to memory immediately.

### Starting a translation

    开新书 <book-name>  your style preferences, or leave blank for built-in defaults

### Run one test chunk first (the AI proactively recommends this)

The AI will suggest at session start: run one chunk manually to calibrate, then switch to goal mode. Observe whether the AI correctly uses the full pipeline. If correct, proceed to goal mode.

### Goal mode (AI-initiated)

The AI will proactively ask whether to enter goal mode (or manually `/goal`). Most decisions are autonomous; important questions go to `## 待裁定` for post-run adjudication. All quality rules apply unchanged.

### Periodic checks (every ~30 chunks)

Check whether the AI is still following the 14-step pipeline, outputting adjudications on screen, and running scripts 3x per chunk. Correct drift in the conversation — instructions are written to memory.

### Everything you say is remembered

Instructions in the conversation are written to the memory file and take priority over the AI's autonomous judgment.

### Memory, glossary, translation flow, review, retrospective changes

- The agent reads memory.md, glossary.md, progress.md before each chunk.
- Draft → review → precision edit → copy to final → write back to MCP (file pipeline, zero hallucination).
- On-screen output (term decisions, highlights, difficulties, adjudications, open issues) is copied verbatim to reports.md.
- Review subagent reads the draft (never the final), gets file paths + style notes + checklist, returns numbered issues; adjudication is a seven-column table output before any edit. **Rejection is a normal verdict, not a failure** — see "The reviewer is a peer, not an authority" below. The 理由 column must show the main agent's OWN judgement: what was checked, what was concluded, why the reviewer is right or wrong. "The reviewer is correct" is not a reason.
- Retrospective changes (回改) are recorded in memory; ripple warning scans for affected chunks.

#### Shell and tool discipline (new in v2.7)

**This is Windows + PowerShell, NOT Linux + bash.** The protocol used to carry a section teaching the AI to do structural checks with `Get-Content` / `Select-String` / `Compare-Object` / `| Select-Object`. That section is gone: it was teaching a slower and more error-prone way to work in this environment.

**Measured incident**: one run did a trivial text count and mistook PowerShell for bash **four times in a row** — first bash heredoc syntax (`python -X utf8 - <<'EOF'`), which PowerShell rejects outright with a ParserError, then three attempts at `python -c "...\"..."` where the quote escaping ate the backslashes and every one died with SyntaxError. After each failure it stepped back and wrote a `_tmp_*.py` to the workspace root — three chunks left **ten** temporary files behind. It also wrote `_tmp_make_*.py` to *emit* a `.tsv`, when the write tool could have written the `.tsv` directly.

**The root cause is training, not carelessness**: most agent RL runs on Ubuntu + bash, so `cat <<'EOF'`, `head`/`tail` and `python3 -c` are muscle memory. On this stack every one of those instincts is wrong.

**The rules**:

- **Use Python for any text work** — every project tool is already Python, giving you `encoding="utf-8"`, `newline=""`, no BOM surprises and a real exit code. PowerShell text cmdlets give none of that: they have produced mojibake (`itselfCCgetting`) and have swallowed a script's exit code by truncating its output with `| Select-Object -First`. Structure checks belong to verify-chunk.py; you do not need your own script to count lines, blank-line runs, dashes or quote shapes.
- **One correct way to run inline Python** — single-quoted here-string piped into python. Nothing escaped, nothing written to disk:
  ```
  @'
  # single quotes, double quotes, CJK, full-width quotes, backslashes — all passed through verbatim
  from pathlib import Path
  t = Path(r"books/<slug>/chunks/chunk-NNN.txt").read_text(encoding="utf-8")
  print(len(t.splitlines()))
  '@ | python -X utf8 -
  ```
- **Never use**: bash heredoc (`<<'EOF'`), `python -c "..."` with embedded quotes or backslashes, or a `_tmp_*.py` file as a step on the way to the answer. All three were tried; all three failed.
- **Do not route around the dedicated tools**: read to read, grep to search, glob to find files, and the write tool to write a `.tsv` directly. A throwaway script is allowed to exist (see Editing discipline), but it must not become a step on the way to the answer, and it must not survive the chunk that needed it.
- **Python cannot replace pwsh itself**: "use Python" means the logic *inside* the command is Python — the command still runs through the pwsh tool, because that is the only way this harness executes anything. A one-line action (Copy-Item, New-Item -ItemType Directory) needs no Python; anything involving quoted string matching, encoding, multi-line logic or output trimming must not be assembled in PowerShell syntax.

#### Reading files: read them WHOLE

**A file under ~300 lines must be read in ONE read call** (most chunk-NNN.txt, memory.md, glossary.md, progress.md), with no offset/limit slicing. The slice-reading habit comes from large-codebase evaluation, where one huge read would flood the context. Here it is pure waste: **a 95-line translation file was once read in three slices (1–30, 31–75, 76–95), each with a round of deliberation after it, and once fragmented the model could no longer hold it together and re-printed the content with Python anyway.**

**Do not re-read the same file in the same chunk.** Read it once and work from what you have; read again only if the file actually changed, or if a compaction fold or tool-result truncation genuinely dropped it from your active context (that is the one legitimate exception, and it is about correctness, not economy).

**Do not verify your own output with a script.** If you just wrote a `.tsv` with the write tool, you know its column count — do not then run a script to check it. If you just read the source with the read tool, you have the source — do not then write a script to scan it for quotes and dashes; verify-chunk.py already checks those, and its `––` rule was fixed so it no longer needs a manual pre-scan.

#### Never overwrite a whole state file to change one line

`.verify-exceptions`, `.scan-exceptions` and the append-only files are edited with the edit tool on the exact line, or appended to — **NEVER rewritten wholesale with the write tool**. One run handled a single em-dash exception by writing the whole `.verify-exceptions` file, **silently erasing every earlier entry**. It got away with it only because chunks 000–004 happened to hold no exception of their own; one more time and the whole book would have failed `verify --all` with no trace of why. **One line changing does not license a full-file write.**

### Review serialization (hard rule, new in v1.8)

**At most ONE review subagent may exist at any moment.** This is a hard cap, not a preference — it comes from a real incident: during the oz translation the main agent dispatched **30 review subagents for a single chunk** and got dozens of results back, unusable, and an enormous waste of tokens and time.

- **Check before every dispatch**: call `list_agents` (scope: children) first. If any child is `running`, do NOT dispatch — wait. Completion arrives as a notification; do not poll, and never "fire a few more in the meantime".
- **Sequential, never parallel**: a new review — a different chunk, a split half, or a follow-up on the same chunk — may only start after the previous one has finished and returned. Never put two `subagent` calls in the same message, and never use `run_in_background: true` to overlap them.
- **The split rule is sequential too**: "split into two" means first half, wait, then second half — never both at once. A split is a fallback for a FAILED call, not a speed-up technique.
- **Same-chunk follow-ups obey the same rule**: wait for the previous one to end, then dispatch ONE new subagent.
- **Put all correction requests into one brief**: if you already know what needs a second look, state all of it in the SAME review task. If a follow-up is genuinely unavoidable, wait for the first to finish, then dispatch one new task that says explicitly "**this is a CONTINUING review of chunk NNN, not a fresh full review**" and lists exactly what to re-check.
- **A follow-up IS allowed and sometimes valuable**: the same run showed that a follow-up review can be genuinely useful when the main agent is not satisfied with the first result. The rule constrains concurrency, never usefulness — one at a time, not zero.
- **Holding several review results means you already broke the rule**: stop dispatching, finish adjudicating what you have, and record the incident in memory.md so the cause is visible next time.

The protocol also mandates foreground calls (`run_in_background: false`) — which is the physical safeguard: a foreground call blocks until it returns, so overlap is objectively impossible.

### The reviewer is a peer, not an authority (new in v2.6)

**You and the reviewer are equals.** It is a second opinion from a peer, not a grader marking your work: it has fresh eyes and no prior context, while you have the whole book's context, the style decisions, the user's standing instructions and the reason behind each earlier choice. Neither outranks the other.

**No score is involved.** Rejecting a review item costs nothing here and accepting everything earns nothing. This is a translation job, not an evaluation — there is no hidden grader, no penalty for pushing back, and "the reviewer said so" is **never on its own a reason**. What is measured is the quality of the finished book, and a wrong acceptance damages that exactly as much as a missed error does.

**The measured failure mode**: acceptance rates across models range from about **50% to 99.5%**. A 99.5% rate is not diligence, it is deference. When the reviewer is labelled "independent review" and returns a numbered list, strongly-aligned models treat it as a marked-up test paper and accept the whole thing to stay safe. Two things make it worse: **the reviewer usually runs on the same model with the same literal-leaning preferences**, so it "corrects" a fluent rendering into a more literal one and that feels like a catch (「重大的人生转折」 → 「重大的塑造性事件」); and **the protocol's own bookkeeping** (a reason required per rejection, `--edits K` in the ledger, a decisions.log line) makes rejecting look like the expensive path. Accepting everything is the cheapest route to a clean-looking report.

**But note the mirror-image trap**: the same reasoning turns "I rejected most of them" into a flattering story about your own judgement, and a reflexive preference for your own fluent version is just as unexamined as reflexive deference. A literal-leaning reviewer is not wrong by default — sometimes the plainer wording IS the accurate one. The point of this section is that you weigh each item, not that you push back more often.

**How to actually adjudicate**: decide on the evidence, not on the authority of the source.

- Ask what the item does to the **reader**, not how confidently the reviewer phrased it.
- **REJECT** when the change solves a problem that does not exist in the source, drops the author's voice, or breaks the register the user asked for. These are not edge cases — they are the majority of bad review items.
- **ACCURACY AND NATURALNESS DO CONFLICT, AND ACCURACY OFTEN WINS.** A more literal rendering that reads less smoothly is a legitimate correction when it is closer to what the author actually said — **do not reject an item merely because the result is less fluent than your version**. What decides it is the **user's style decision for this book**: if memory.md's style notes (or a `用户指令`) ask for fidelity over polish, the plainer but more exact wording is right; if they ask for a natural reading, the fluent rendering is. Neither outranks the other in the abstract — **read what the user asked for, then apply it consistently**. This is the judgement call that most often separates careful adjudication from reflex, in either direction.
- **REJECT** when the reviewer invented a fact, misread the source, or missed context you hold and it cannot see (earlier chapters, the glossary's rationale, a decision made for a reason).
- **REJECT** when a change would violate a standing user instruction in memory.md `## 用户指令` — **the user's choice outranks any reviewer's taste**.
- **ACCEPT** when the reviewer found a real error: a mistranslation, an omission, a wrong term, a broken line, a missed dash. Real errors are why this step exists.
- **PARTLY ACCEPT** when the problem is real but the proposed fix is not: fix it your way and say so in 理由.
- An item you cannot settle goes to `待裁定` — a legitimate verdict, not a failure to decide.

**A high rejection rate is normal and healthy.** A chunk where half the items are rejected is not worse than one where everything was accepted — it may well be the one where you actually thought. What is NOT acceptable is rejecting without a reason or accepting without one: every item needs its 理由 either way, because that is the only thing the user can read to judge whether you were thinking or deferring. If your 理由 column reads "审校更准确" / "原文如此" on every rejected item, you are pattern-matching, not judging — the reason has to name the specific thing the reviewer got wrong or missed.

## Done 🎉

When all chunks are translated, all `## 待裁定` resolved, and all retrospective changes landed, return to Calibre's Ebook Translator plugin and click **Export Book**. Choose format (EPUB/PDF/AZW3), bilingual or single-language, display styles. Enjoy your book.

## Script auto-deployment

This plugin package includes a `scripts/` subdirectory with seven Python tools: verify-chunk.py, apply-edits.py, glossary-append.py, scan-consistency.py, export-full.py, hash-ledger.py, protocol-lint.py. The translation agent automatically copies these to the workspace root on the first chunk. No manual action needed.

## The script toolkit

This plugin is not just a prompt — it ships with a Python tool chain forged by real translation incidents.

### verify-chunk.py — structural/punctuation/format verification (run 3x per chunk)

Mandatory safety net for every chunk, run at three checkpoints: after drafting (`-t draft`), after review edits (`-t review`), and after copying to final (default). **FAIL/WARN tiering**: structural alignment (line count, block count, blank pattern), en-dash check (source has dash but translation doesn't = FAIL; extra dash = WARN; **two adjacent `––` in the source count as ONE dash** — v2.5.2 rule, see below), **syllable-hyphen misuse (new in v2.4, FAIL, see below)**, **exception-claim verification (new in v2.4, FAIL, see below)**, converter placeholder integrity (new in v1.7, see below), format hygiene (no ASCII quotes, no markdown, no BOM, no tabs), quote nesting/direction checks, draft→final identity, assertions. WARN must be individually adjudicated — never ignored. Exceptions live in `.verify-exceptions` (format `NNN:L reason src=U+2014:n,U+2013:n,U+002D:n`) and only for approved translation conventions — never to mask a real error.

#### Two adjacent `––` count as ONE dash (v2.5.2 rule)

**The rule**: two **adjacent** en dashes in the source (`––`) count as **1** dash, matched by **1** `——` in the translation.

**Why**: English has no syntax where two consecutive dashes mean two pauses. `––` is simply how this EPUB spells one full-width em dash (`itself––getting`, `and––more importantly––your`), and one Chinese `——` already occupies two character cells — semantically it is one dash.

**Do not register an exception for it** — under this rule it needs none. A digit-dash-digit range (`114–15`, `92–3`) is a page or number range, not punctuation, and is excluded on both sides; the range pattern also tolerates a doubled dash (`114––115`), so it still cancels to zero instead of reporting a phantom miss.

**Measured before adopting** (so existing books are provably unaffected): six books contain **3976 single en dashes and ZERO adjacent pairs**, so the new rule is per-line identical to the old one for every one of them (0 lines differ). Only write-your-novel (5 pairs across 3 chunks) changes behaviour — from "FAIL unless you register an exception" to "PASS with no exception". Regression: summary lines and per-block counts for all seven books came out **identical**, with zero new FAIL/WARN.

**The same change fixed a bug that had been hidden**: the whole-block total used to count the entire source string once and then subtract every exception line whole, which **double-deducted digit ranges on an exception line** — a line holding `92–3, 94–100, 201–2` was deducted once as a range and once as a whole line. Measured: storyscience `061:99` came out at **-12** and `062:61` at **-18**, both clamped to 0 by the surrounding `max(0, ...)`, and since those chunks happened to have 0 `——` in the translation, **the wrong answer equalled the right one** and the bug stayed invisible. The total is now a per-line sum over non-exception lines, using the same helper as the per-line position check, so the two cannot drift apart again.

#### Syllable-hyphen misuse (new in v2.4)

**Real incident**: the spells in oz chunk-020 — source `“Ep-pe, pep-pe, kak-ke!”` / `“Ziz-zy, zuz-zy, zik!”` split syllables with an ASCII hyphen, and the draft rendered them `“艾普—佩，佩普—佩，卡克—克！”` with 8 U+2014 (em dashes).

**Why the existing check cannot see it at all**: the en-dash check counts U+2013 on the source side and **paired** U+2014 on the translation side. Here the source is U+002D (not counted at all) and the translation has **lone** U+2014 (not paired, so not counted either) — both sides come out zero and the check "passes".

**A crash reproduction proves this is not history**: with those three lines put back to em dashes, the pre-fix verifier reported **16 items, 16 PASS, 0 FAIL**. The defect was invisible, and would be invisible again on the next book.

**Why the rule is this narrow**: the first idea was "any lone U+2014 is an error", and measurement rejected it — six books contain **91 lone U+2014**, nearly all legitimate Chinese connectors (`勇气—儿童小说`, `理想化—贬低—抛弃`, `公元前356—前323年`); a blanket rule would bury the real problem. The check fires only when all three hold on a line:

1. The source line has ≥2 short syllable hyphens (1–4 Latin letters on each side)
2. The source line has **no** en/em dash at all (excludes lines that are genuinely dashes)
3. The translation line has ≥2 lone U+2014

**Verified**: **zero false positives** across six books; all three incident lines (L13/L17/L21) caught when oz chunk-020 is restored to the incident state.

#### Exception-claim verification (new in v2.4)

**An exception is a switch that turns off checking for one line.** If the switch is built on a wrong fact, that line is never checked again.

**Real incident**: oz chunk-027's draft had one dash pair too many at L25 (the source has only 1 U+2014), and an exception was registered claiming "the source line has 2 em dashes". Only the review subagent caught it, by reading the source file and counting code points via MCP `get_original`. **Nothing forced the claim to be checked when it was written, and nothing re-checked the exception afterwards.**

**The mechanism now**: every exception must carry the measured counts, and the verifier compares them against the real source line:

    027:25  源文该行 1 个 em dash 作插入语，译文对应 1 处—— src=U+2014:1,U+2013:0,U+002D:0

Any mismatch is a **FAIL**. **Entries without a claim are NOT failed** (otherwise all 36 historical exceptions in oz would explode); they produce an aggregated WARN asking you to add one — and the moment a claim is written, it is machine-verified.

#### Converter placeholder integrity (new in v1.7)

Placeholders (`{{id_00006}}` and similar) are anchors Calibre left for **images, links and other non-translatable objects**. Dropping or misplacing one is a hard defect in the finished book — the image or link is lost or displaced while the **prose still reads perfectly**, which is why both humans and reviewers miss it easily.

**Real incident**: oz chunk-035 L45 had 7 `{{id_...}}` in the source and 6 in the draft, missing `{{id_00006}}` — **caught only by the independent review; verify-chunk did not check it at all**. It was verified at the time by a throwaway `chk32ph.py`-style script, and a throwaway script is not part of the three-run flow, so it is forgotten as soon as it is written and nobody runs it next time.

**Four design decisions**:

1. **Per-ID counting, not totals** — dropping `{{id_00006}}` while duplicating `{{id_00000}}` elsewhere leaves the totals equal, and a totals-only check would pass (verified with a test case).
2. **Unconditional FAIL, not WARN** — a placeholder is not a stylistic choice; there is no "legitimate variant", so no human adjudication is needed.
3. **Generic `{{...}}` shape rather than hard-coding `{{id_NNNNN}}`** — all 171 placeholders across six books are id_-shaped, but hard-coding means a converter prefix change would **silently disable** the check (no error at all), and silent failure is exactly the class of incident this check exists to prevent. The generic shape has zero false positives on the six books.
4. **No exception channel** — `.verify-exceptions` only waives en dashes; opening it to placeholders would amount to permitting "this chunk may lose an image".

**A chunk with no placeholders gets no such check item**, so nothing is added to the noise.

**Measured**: the new check found a previously unnoticed real problem in how-to-devalue chunk-088 — source L13 embeds a full duplicate of L1 (a Calibre merge defect) and the translation rendered it only once, so the placeholders went 6 → 3. That chunk already had 3 FAILs (line count, block count, ASCII quotes); the new check makes the picture complete.

#### ⚠ The double-brace trap (fixed in v2.5.1, 2026-12-17)

**DSH interpolates prompt variables in the persona prefix**: it scans every ASCII `{{`, requires the variable name to match `^[a-z][a-z0-9_]*$` **and** to be registered (currently only `model` and `provider`). Anything else **refuses to start**:

```
malformed prompt variable reference "{{...}}" in section "deployment:persona-prefix"
```

The persona Config has only `prefix` / `suffix` / `complete` / `includeRuntimeContext` — **there is no `interpolate: false`**, so interpolation cannot be switched off.

**This means a protocol author cannot write a literal placeholder example inside the prefix.** Three failure modes are involved (only the first is reported; fixing it exposes the next, so all must be cleared at once):

| Written as | Why it fails |
|---|---|
| `{{...}}` | `...` does not match the variable-name rule → malformed |
| `{{id_00006}}` | Name is valid but **not registered** → unknown variable |
| `{{id_NNNNN}}` | Contains uppercase → malformed |

**Where a literal `{{id_00006}}` may appear**:

| Location | Allowed |
|---|---|
| persona prefix (the `prefix` block of `cordis.patch.yml`) | ❌ **No** — the preset will not start |
| Workspace `AGENTS.md` | ✅ Yes — it goes through `agent-instructions`, not systemPrompt, so no interpolation |
| Translation files `translations/chunk-NNN.txt` | ✅ **Required** — verify-chunk matches the ASCII shape |
| README | ✅ Yes — not a prompt input |

**How the protocol handles it**: the prefix spells placeholders with full-width braces `｛｛...｝｝` **and states explicitly that the full-width form must never be copied into a translation** — otherwise the AI will write the wrong anchor. That sentence is now in the prefix.

**Check after editing the prefix** (run it every time):

    node -e "const s=require('fs').readFileSync('cordis.patch.yml','utf8');console.log([...new Set(s.match(/\{\{[^}]*\}\}/g)||[])])"

Nothing should appear there except `{{cwd}}` (inside a comment) and `{{model}}` (a real variable).

**A side effect worth remembering**: this trap established a new constraint on the protocol — **no ASCII double brace may appear in the prefix at all**, placeholders or otherwise. Watch for `{{` whenever writing documentation into it.

### apply-edits.py — precision batch-edit tool (the only approved edit path)

All batch edits **must** go through this tool. Uniqueness assertion (exactly once or batch rollback), occurrence column (empty/all/k), batch-conflict precheck, quote-glyph trap protection, `--fix-quotes`, and retroactive dual-write (same TSV to both translations/ and .review.txt).

**The occurrence column (4th, optional)**: empty = must appear EXACTLY ONCE (default, strictest); `all` = replace every occurrence (**whole-line anchors only** — short-string + `all` is a bug, not a feature); `k` = replace only the k-th occurrence. **`k` is not an exotic case**: when the same phrase occurs several times in a line or chunk and only the k-th one must change, it is the only correct answer (oz chunk 035 L51 used occurrence=2). It also lets two edits whose `old_string`s contain one another coexist legally, without splitting into separate batches.

**Batch-conflict precheck — there are TWO classes, not one**: two `old_string`s that are **identical**, or one being a **substring** of the other; both cause the whole batch to be refused. The first stems from a real incident: two edits sharing an `old_string` both passed the uniqueness precheck, but applying them in order made the second a silent no-op (`str.replace` returned the original) while still printing "applied" — a term correction vanished and was found only much later by a whole-book scan. The second is exemplified by oz chunk 035: #7 took the whole line `L7  《奥兹国奇遇记》的作者是莱曼·弗兰克·鲍姆。` while #11 took just `《奥兹国奇遇记》` — the tool correctly refused (file untouched) and the fix was to split into two batches (16 + 1), which landed completely.

**Two remedies, pick by situation**: if both edits target the **same place** (one wants the whole line, the other a word inside it) → merge them into **one** whole-line edit whose `new` chains the replaces; if they target **different places** and merely happen to have a containment relation → either split them into separate batches applied one after another, or give one of them an occurrence spec (`all` / `k`).

**Automatic archiving (new in v2.2, tightened in v2.8)**: after a successful apply, the TSV is copied to `books/<slug>/edits-archive/chunk-NNN__seq__review.tsv` — **"delete after use" became "archive automatically"**, so the list lives as long as the book and the ledger can pin it by hash. Archiving never fails the edit itself.
    **From v2.8 only review-stage lists are archived**: write-your-novel's `edits-archive/` had already accumulated **12 `chunk-000__NNN__final.tsv` files** plus several `__draft.tsv` — those lists are meaningless for replay (replay only consumes the review chain), yet they turn the directory into noise and make it unclear which file is the real review list. Now **draft is not archived** (the draft snapshot is taken after it, so archiving an already-superseded intermediate state is pointless); **final is not archived by default and warns instead** (post-finalisation changes should go through `hash-ledger.py amend`, which edits review and then copies to final) — pass `--archive-final` to override. Historical junk archives are kept, not deleted: replay only fetches `__review.tsv` by the `findings_sha256` bound in the ledger, so those files are never in the chain and are skipped naturally.

**Input** is a TSV file (`old_string<TAB>new_string<TAB>note<TAB>occurrence<TAB>must_not`); **do not delete it after use** (it is archived automatically). The 5th column `must_not` is optional: put the old wording there when it must be gone from the final, and `--verify` then reports its survival as **NOT LANDED** (certain) rather than SUSPECT (a guess).

#### `replay_tsv()` — the only entry point for replay (new in v2.8)

`hash-ledger.py`'s incremental-chain replay **must** call this script's `load_edits()` + `apply_one()` through `importlib` (already wrapped as `replay_tsv(text, tsv_path)`) and **must not re-implement the replacement logic**. Reason: the bytes replay computes must be **identical** to the bytes written to disk — otherwise any difference in newline handling, BOM or offset arithmetic makes replay verification report a false FAIL **with no tampering at all**.

The on-disk contract (replay must match it): read `read_text(encoding="utf-8")`, write `write_text(t, encoding="utf-8", newline="")`.

Measured: reusing this function reproduced the hand-written replay result across all 16 chunks **exactly** (12 succeed, 4 full-replacement archives fail), which proves the bytes are the same.

#### `--verify` landed check (new in v2.0)

    python apply-edits.py <target> --verify <tsv>

**Read-only, never modifies the file.** It reports per TSV item whether the change is actually present in the target, in three states:

| State | Meaning | Action |
|---|---|---|
| **LANDED** | new present and old gone (or the item declares no must_not) | Confirmed |
| **NOT LANDED** | new absent; or must_not was declared and old survives | **Missed** — must be resubmitted |
| **SUSPECT** | new present but old still there, and the item declares no must_not | Incomplete (only one occurrence changed, or the old wording survives elsewhere) — needs a look |

**`must_not` (5th column, new in v2.2) upgrades SUSPECT to NOT LANDED**: when an item explicitly declares "this old wording must be gone" and it is still there, there is no need for a human to judge whether it is merely a same-named string elsewhere — it is reported as definitely not landed. This hardens the per-item (must, must_not) counting that oz-era `check025.py` did: back then a throwaway script was rewritten for every chunk, deleted after use, and never archived.

**Automatic archiving (new in v2.2)**: after a successful apply, the TSV is copied to `books/<slug>/edits-archive/chunk-NNN__seq__stage.tsv` — **"delete after use" becomes "archive automatically"**, so the list lives as long as the book and the ledger can pin it by hash. Archiving never fails the edit itself.

**Why it has to exist**: oz chunk 020–024 lost **5 accepted review items** (2 in chunk 020 「金帽子→金冠」; 3 in chunk 022 — 「掰回→扳回」, 「整回了原来的模样→恢复成原来的样子」, 「她自己重逢老友→她自己也因为和老朋友重逢」). The causal chain: chunk 022 received four versions of the review list → four TSVs were built → one batch had a single mismatched `old` and **rolled back entirely** → the rebuild **only fixed the reported line and dropped the other three in that batch** → and afterwards **nothing compared the list against the file**.

**Note that the last step is the real hole**: verify-chunk.py checks structure, punctuation and format only — it **knows nothing about the adjudication list**, so "the reviewer accepted 17 items and only 12 landed" is permanently invisible to it. Even with no rollback at all, splitting the work into several batches leaves nothing to confirm that every item landed.

**Discipline**:
- After **all** batches are applied, run `--verify` against **each** TSV you built; NOT LANDED and SUSPECT must both reach zero before copying to the final.
- **A rolled-back batch applied NONE of its edits** — so after a rollback, **rebuild the whole TSV from the ORIGINAL adjudication list**, never just patch the reported line.
- Verify against the **original adjudication list**, not against what you think you just did.

**Why checking `new` alone is not enough**: if an `old` occurs several times (because `all`/`k` was used, or a later edit restored it), looking only at `new` would report it as landed; the surviving `old` is the unreliable signal.

### glossary-append.py — glossary maintenance tool

Seven subcommands: append, edit, edit-note, add-row, deprecate, lint, normalize. Pipe sanitization (| → ／), parser rejoin (>5 columns rejoined back into notes), note micro-syntax (候选/勿用/订正/源文/废弃), structural-vs-style error separation in lint.

#### deprecate: retire a term without deleting the row

In real runs the AI sometimes registers **everyday words** (success / time / face / calling / vehicle…) as glossary terms. Those must be pulled out of the checking口径, or check A keeps holding every position accountable and Tier 2 stays permanently non-zero.

**Why retire instead of deleting** — deleting the row creates three real problems:

1. `--discover` would recommend the word again. Check D looks for recurring source phrases that are not in the table, which is exactly what a deleted word becomes. The AI would likely re-add it, producing an endless delete-add-delete loop.
2. The adjudication trail is lost. "Why it was registered, why it was retired" disappears with the row; nobody (and no AI) can later judge whether the word belongs.
3. It breaks the table's append-only + corrective-only rule — deletion is the only operation that destroys history.

**Usage**:

    python glossary-append.py -s <slug> deprecate _deprecate.tsv     # TSV: 原文<TAB>理由

**Rules**: the marker goes to the FRONT of 备注 and the old note is kept after it (retiring is not deleting); it is IDEMPOTENT (re-running on an already-retired row is a no-op); it is ONE-WAY (no undeprecate — to bring a term back, append a NEW row); a retired row does NOT occupy the term (retire a wrong entry, then append a correct one with the same 原文; edit/edit-note only touch the LIVE row); lint does not count retired rows as duplicate 原文.

The scan side behaves in the opposite direction on purpose: the **check side** (A/B/E/F) drops retired rows entirely, as if they did not exist; the **discovery side** (`--discover` / `--index`) still counts a retired term's 原文 as "already covered" — which is what severs the recommend-add-retire loop.

### scan-consistency.py — cross-chunk consistency scanner (14 checks)

**The most powerful quality assurance tool in the workflow.** v1.2 added seven glossary-independent checks (G–M); v1.5 added P for placeholder backfill tracking.

The early version had only six checks (A-F), all glossary-dependent — meaning **anything the glossary didn't cover was completely invisible**. A chapter heading never registered as a term, a set of numbers never entered into the table, an entire reference list left untranslated — A-F were structurally blind to all of these. In practice: one book had 6 repeated-line divergences, a 24-line reference list entirely untranslated, 16 URLs and 9 DOIs lost — A-F caught none of them.

v1.2 adds seven **glossary-independent** checks (G-M) that compare source and translation directly, breaking through the coverage ceiling:

| Check | Needs glossary? | What it catches | Measured value |
|---|---|---|---|
| **A. Term positional** | Yes | Every term's rendering at every occurrence (two tiers: drift vs disagreement) | 2371 terms / 4414 positions |
| **B. Deprecated residue** | Yes | Deprecated renderings anywhere | Fills A's containment blind spot |
| **C. Reminder words** | No (optional) | Book-specific watch list (OFF by default) | Hint, not verdict |
| **D. Term discovery** | Yes | Recurring source phrases NOT in glossary | Breaks coverage blind spot |
| **E. Review/final divergence** | Yes | Review file and final must be byte-identical | Guards pipeline integrity |
| **F. Candidate/containment conflicts** | Yes | Candidate vs deprecated containment (four buckets) | B is where drift hides |
| **G. Repeated-line consistency** ⭐ | No | Identical source lines must be translated identically | 6 divergences in one book, invisible to A-F |
| **H. Heading-normalized** ⭐ | No | Strip chapter prefixes, compare heading cores | Closes G's blind spot |
| **I. Untranslated residue** ⭐ | No | Whole-line English prose with no CJK / inline ≥8 English words | 24-line reference list untranslated |
| **J. Number consistency** ⭐ | No | Numbers (incl. Chinese numeral spellings) must survive | 73→0 (handles 二十世纪/三十六亿/十二万六千 etc.) |
| **K. Identifier retention** ⭐ | No | URLs/DOIs/ISBNs/citation years must survive | 16 URLs + 9 DOIs lost |
| **L. Cross-reference consistency** ⭐ | No | "see Chapter 12" → 第12章 or 第十二章 accepted | 5 books L=0 |
| **M. Per-line volume anomaly** ⭐ | No | Extreme length ratio (compression<0.08 / expansion>2.5) | False positives 179→0-2 |
| **P. Placeholder backfill** ⭐⭐ | No | How many `〔待定〕` placeholders are still un-backfilled | MUST be 0 before export |
| **N. Index coverage** ⭐⭐ | No | Book's own index headwords vs glossary (supplement candidate pool) | statusgame 477 entries / 190 missing |

⭐ = new in v1.2, glossary-independent, **immune to the coverage ceiling**. ⭐⭐ = new in v1.5/v1.6; tracks a to-do list or supplies candidates rather than checking translation quality.

**A-F in detail (glossary-dependent checks)**:

- **A. Term positional check** — reads the WHOLE glossary and, for every occurrence of every source term in the source, checks the SAME LINE of the translation for the approved rendering or any candidate. Relies on the hard invariant: source line i = translation line i (guaranteed by verify-chunk.py). Reports in TWO TIERS (do not flatten): Tier 1 position drift (act: high-specificity terms compliant somewhere but non-compliant elsewhere — inconsistency, not non-compliance); Tier 2 glossary-vs-text disagreement (reconcile the table: a term whose rendering never matches anywhere).
- **B. Deprecated-rendering residue** — deprecated renderings anywhere in the translation. The positional check has a containment blind spot (when the approved form is a substring of a wrong rendering, the wrong one also contains the approved and passes); only the deprecated list catches that class. A and B are complementary, never substitutes.
- **C. Reminder words (OFF by default)** — no built-in list, deliberately: a generic list degrades the whole scan into "checking a few words". Pass a book-specific list with --watch-words. A hit is a HINT, never a verdict.
- **D. Term discovery (--discover)** — recurring English phrases NOT in the glossary. Drift often exists because a term was never in the table.
- **E. Review/final divergence (--stage both)** — review file and finished product must be byte-identical; divergence means the pipeline was broken.
- **F. Candidate/containment conflicts (--collisions)** — four buckets: A self-contradiction (must fix); B cross-row containment shading (**where drift hides**); C same-row coexistence (usually fine); D deprecated superstring (informational).

**G-M in detail (glossary-independent, new in v1.2)**:

- **G. Repeated-line consistency** — a source line that is EXACTLY identical wherever it appears must be translated identically. Covers what A-F are structurally blind to: contents entries vs real chapter headings, repeated column names, running heads/feet. SCOPE WARNING: G only sees byte-identical lines; a contents line "Chapter 22: X" and body heading "X" are NOT the same line — that needs H.
- **H. Heading-normalized comparison** — closes G's blind spot. Both sides have structural prefixes stripped (Chapter N: / Part X: / 1) / 100. / roman numerals — separators `.` `)` **and** `:` are all recognised / 第N章：), then translated cores are compared. G and H are complementary and do not double-report.
    **v1.9 fix: the roman-numeral separator must include the colon.** The old regex accepted only `.` and `)`, while all 24 contents lines in oz use the form `XVII: How the Balloon Was Launched` (roman numeral + **colon**) — so the contents line and the body line became two different keys, H never grouped them, and **only 6 of 24 chapters were compared at all**. Cross-chunk heading divergence was therefore completely invisible to H (contents L83 had been rendered 「第十七章：热气球如何升空」 while the body said 「气球是怎样升空的」, though the source has no "hot" — found only by a manual line-by-line comparison). After the fix oz's comparable heading groups go from **6 to 30**.
    **A separator must be followed by at least one whitespace** — this is not optional: it is what stops `I'm` / `I'll` / `I've` / `L'Oreal` style body lines (13 real lines across four books) from being stripped. Measured across all six books, the colon extension touches exactly those 24 contents lines in oz chunk-000 and **nothing else**.
- **I. Untranslated residue** — whole-line: source is English prose (≥3 lowercase words, length ≥40, minus URLs) and translation has NO CJK character. In-line: ≥8 consecutive English words. Using "lowercase words" lets Title Case company names drop out automatically. Measured: a 24-line reference list left entirely in English.
- **J. Number consistency** — the CRITICAL measured fact: Chinese translations write numbers in Chinese numerals a great deal (1970s→二十世纪七八十年代, 3.6 billion→三十六亿, 126,000→十二万六千). J expands each number into all legitimate spellings before comparing. Measured iteration: 73→0.
- **K. Identifier retention** — URLs, DOIs, ISBNs, citation years, postcodes must appear in the translation, verbatim or by value. ISBN compares DIGITS ONLY. Measured: 16 URLs + 9 DOIs lost in one book.
- **L. Cross-reference consistency** — "see Chapter 12" must yield 第12章 OR 第十二章 — BOTH accepted. Page references and Kindle locations only require the number to survive.
- **M. Per-line volume anomaly** — the WEAKEST check: measured p5≈0.26, median 0.31-0.41, p95≈0.58-1.04 across five books. Only ABSOLUTE extreme thresholds: compression <0.08, expansion >2.5. The script prints the book's own distribution for human judgment.

**P. Placeholder backfill (new in v1.5)** — lists every `〔待定〕` placeholder still un-backfilled. It deliberately does NOT affect the exit code: during translation it is supposed to be non-zero, and gating it would push the AI to hard-translate at contents time just to clear the number, re-installing the original defect. Checks A, G and H **skip any line or group containing a placeholder** ("placeholder vs final translation" is the expected state; all three feed the exit code, so counting it would stall the pipeline). **A was only added to this skip in v2.5.2** — the placeholder mechanism came later, G and H were taught to skip, and A was forgotten. Every book with a contents page therefore produced a batch of false Tier 1 findings (write-your-novel chunk-000: 4 of them) that could only be silenced by registering `.scan-exceptions`, which themselves then demand code-point claims. A now skips the same lines **and prints how many it skipped**, so the drop in hit count is visible rather than looking like a weaker check. See "The contents-time placeholder mechanism" below.

**N. Index coverage (wired into the flow in v1.6)** — the book's OWN INDEX is a **free, already-existing, author-curated** term list: for a 300k-word book, the 477 headwords the author chose to list are precisely "the nouns that matter", each with page references. N extracts the headwords, normalizes them, and diffs them against the glossary. **Its SOURCE is far more reliable than `--discover`'s frequency guessing**, but the output is a **supplement candidate pool, not a to-do list**.

- **Why it must be set-level**: the index uses `Surname, Forename` inversion while the glossary uses natural order — two heterogeneous structures. Line-by-line comparison of them is guaranteed noise. Set-level only asks "is it covered?", which is immune to reordering and truncation.
- **Normalization**: both sides generate each other's forms (`Acemoglu, Daron` ↔ `Daron Acemoglu`; multi-word surnames `casa, giovanni della` ↔ `giovanni della casa`). The character class MUST be `\w` — `[a-z]` misses accented letters and **silently** breaks four-word-name inversion (real incident: García Bacete hung in the diff set forever). Take the **last** standalone INDEX marker as the start — the contents page also contains "Index" lines (real incident: the first match landed on the contents and yielded 0 entries). Books without an index are skipped, not flagged.
- **Prerequisite**: N reads source AND translation line pairs, so the index chunks must already be translated. Running it before the back matter is done yields nothing — which is why it belongs to the cycle and the wrap-up, not the per-chunk loop.
- **Measured**: statusgame 477 index headwords, 190 not in the glossary (Albania / Brexit / Black Death / Apple / Buddhism / anti-Semitism, and also body language / business meetings / banking elites). The iteration went 445 → 218 → 195 → 193 → 190, each step removing one class of normalization gap.

**Registration discipline (the 190 are candidates, NOT a to-do list)**: **DEFAULT IS NOT TO REGISTER.** Register only five classes — proper nouns (people, places, organizations), historical events, named concepts and movements, brands and products, named groups. **Everyday noun phrases (body language, business meetings, attractive people, animal behaviour) stay OUT**: registering them is exactly the everyday-word mistake the `废弃` marker exists to repair, and every extra row is one more cross-chunk alignment burden. **The AI MAY register an everyday phrase when it can state a concrete reason** (a coined term, a recurring mistranslation risk, the author uses it as a term of art) — record that reason in 备注. **Use I's output as a second discovery pass**: an index headword that also shows up as untranslated residue or as a `--discover` hit is a strong signal it deserves a row. A term retired with `废弃` still counts as "already covered" here, so N never re-proposes a word you deliberately withdrew.

**The full chain**: index → glossary → positional check. N finds what the author thought mattered, you register the subset that is a real term, and only then does check A hold those positions accountable.

**Exit codes**: 0 = clean, 2 = findings to adjudicate, 1 = error. Tier 2 does NOT affect the exit code. What gates it: Tier 1 drift, deprecated residue, review/final divergence, class-A collisions, repeated-line divergence, heading divergence, untranslated residue, missing identifiers, number mismatch, broken cross-references, volume outliers. --strict-all makes Tier 2 gate; --exit-zero forces 0.

**Exceptions**: `.scan-exceptions` file, three granularities plus a pipe form: `NNN:L 原文 理由` / `NNN 原文 理由` / `* 原文 理由` / `NNN:L | 原文含空格时 | 理由`. Apply to A/B/E and G-M alike. Register ONLY adjudicated legitimate deviations. Do NOT register a book-wide exception for an everyday-sense word — leave it in Tier 2.

**`--quick` mode**: runs only G-M (seconds), can run **after every chunk** — drift is caught at the chunk where it happens. **But it reads no glossary, so it cannot see term drift**: checks A (positional), B (deprecated residue), E (review/final divergence) and F (candidate conflicts) all depend on the table and require a full run.

**Periodic full scan (v1.4 fix, `--index` added in v1.6)**: pipeline step 12c makes it mandatory — every 10 chunks (`(NNN+1) % 10 == 0`, i.e. right after 009, 019, 029, ...) **and unconditionally after the LAST chunk of the book**, run the full scan (`--stage both` + `--discover` + `--collisions` + `--index`) and adjudicate item by item before starting the next chunk. `--index` only produces content once the index chunks are translated (before that it correctly returns nothing), which is why it rides the cycle rather than the per-chunk loop; **run it once more right before export**, when it is finally most informative.

This requirement was lost in an earlier whole-section replacement, leaving only the "every 10 chunks" wording in a section heading — so an entire book could finish with no full scan at all, and A is precisely the main defence against term drift. The current design guards three things: the trigger lives in the pipeline steps (not only in a section description), the 0-based arithmetic is spelled out with its reason (so it is not later "corrected" back to the off-by-one `NNN % 10`), and the last chunk always triggers it (a 74-chunk book would otherwise stop at 069, leaving 070–073 unscanned).

**Core discipline — never loosen the matcher**: when a check produces false positives, the correct response is to **keep the matcher strict and register an explicit exception**. Relaxing the rule (adding candidates, accepting composites) buys quiet at the price of PERMANENT BLINDNESS — a missed drift never announces itself. This has happened twice in this project already.

### The contents-time placeholder mechanism (new in v1.5)

**The problem**: five books produced **182 groups** of "contents translated early, body heading translated later, nobody aligned" divergences (how-to-devalue 95, nwtrs 55, storyscience 30, storydeal 2; statusgame's 6 were fixed to 0).

**The root cause is not carelessness — it is that a decision was demanded where no information existed.** A heading is a highly condensed noun phrase; without context there is no way to tell whether CLIMAX should be 高潮 (a narrative term) or 顶点 (everyday usage). Contents lines also carry numbering prefixes with no format reference. And the contents page itself carries almost no information — readers do not read only the contents; the body heading is what actually gets read.

**The mechanism**: when a heading-type phrase cannot be settled yet, translate it as a fixed-format placeholder, deferring the decision to body time:

    100. 〔待定〕（IDENTIFY THE CLIMAX）

**Why the format must be exactly `〔待定〕（原文）`**:
- `〔待定〕` is Chinese, so check I never reports the line as untranslated
- the English original MUST sit inside full-width parentheses, because check I strips bracketed spans before its "≥8 consecutive English words" test. Long contents entries (`Brummelman, E., Thomaes, S., Nelemans, S. A., Castro, B. O., Overbeek,`) exceed 8 words easily and would be reported **every single chunk** otherwise
- keeping the original lets you locate the line for backfill without re-reading the source
- line count and structure are unchanged, so verify-chunk alignment and MCP blocks are unaffected

**Three obligations**:
1. **Register it the same turn** — one summary line in memory.md `## 待裁定` (chunk, how many lines, what is pending), with the LINE NUMBERS in that chunk's progress.md 遗留问题. Reason: memory.md is re-read at the start of every chunk and must stay short; a 100-line contents page would bloat it beyond readability.
2. **Pay it back at the body occurrence** — by then you have full context, a settled style and a mature glossary. Decide, backfill the contents line with apply-edits.py (this is a 回改, so run the full procedure including the MCP write-back), then delete the 待裁定 entry.
3. **Clear it before export** — `scan-consistency.py --pending` MUST be 0, otherwise refuse to export. A non-zero count means the reader would see `〔待定〕` in the finished book's contents — worse than two inconsistent translations.

**Safety net**: even if the AI misjudges "this looks like a contents entry", A, G and H will still catch the line after backfill if it disagrees elsewhere. The scanner is that layer of insurance.

### export-full.py — full-book export

Concatenates all `translations/chunk-NNN.txt` into `translations/_full.txt`. Confirm the placeholder count is zero first; reports retrospective-change summary and pending-adjudication items on export.

### hash-ledger.py — process audit (new in v2.2)

**verify-chunk checks whether the FILES are right; hash-ledger checks whether the PROCESS was followed.** It pins a SHA-256 snapshot of draft / review / final into an append-only chained ledger `books/<slug>/hashes.tsv` and verifies invariants on demand.

    python hash-ledger.py -s <slug> snapshot -c N -stage draft
    python hash-ledger.py -s <slug> commit-review -c N --tsv _editsNNN.tsv --findings F   # copy+apply+verify+pin, atomic (v2.9)
    python hash-ledger.py -s <slug> amend -c M --tsv _fix.tsv --note "reason"              # post-final change, atomic (v2.9)
    python hash-ledger.py -s <slug> verify -c N          # one chunk
    python hash-ledger.py -s <slug> verify --all         # whole book; mandatory every 10 chunks and before export, FAIL must be 0
    python hash-ledger.py -s <slug> migrate              # upgrade an old 11-column ledger to 12 columns (auto-backs-up)

**Why it exists (chunk 013 incident)**: after the review returned its findings, the agent did not apply them with apply-edits.py — it edited its generation script and **REGENERATED the whole draft**, then copied that as review and final. verify-chunk reported "draft to final changed lines: 0", so the review work was invisible; the text happened to be correct, but nothing could show the block had been redone. The ledger makes that class of event visible.

#### Two atomic commands (new in v2.9)

Finishing a review used to mean hand-running **Copy → apply-edits → --verify → verify-chunk → Copy final → verify-chunk → snapshot review → snapshot final → verify**: 7–9 steps, each costing a round of deliberation plus gateway queueing (20 rounds is a quarter of an hour of pure waiting). Worse, **omitting one argument degrades silently** — chunk-000's six 回改 re-pins left out `--edits` / `--findings-file`, so I4 and I6 vanished and only I1 remained.

They are now two commands, and **the ledger is not written if any step fails**, so a half-finished chunk can never look recorded:

| Command | Runs in order |
|---|---|
| `commit-review` | verify the draft snapshot has not drifted (I2) → copy draft→review → apply-edits and archive → `--verify` landing → copy review→final → `verify-chunk --strict-warn` → write both snapshots binding the list hash → self-verify |
| `amend` | check review==final has not drifted → apply an **incremental** list to **review only** (archived as `__002`/`__003`…) → `--verify` → copy review→final (I1 holds by construction) → `verify-chunk --strict-warn` → **append** an `[amend]` pair (the original review record is never overwritten) |

`K` (edits adopted) is now counted from the TSV's own non-comment lines, so **it is no longer self-reported**. `--strict-warn` makes an unadjudicated WARN stop the commit too (pass `--allow-warn` after adjudicating), so nothing has to parse Chinese output to guess whether a WARN exists.

**An amend list MUST be incremental** (based on the review file as it is now, not a full replacement written against the draft) — apply-edits' uniqueness precheck rejects a draft-based list automatically, because those old_strings no longer exist in the review file. That is the mechanism that makes a chunk-005-style full-replacement `__002` **impossible to create again**.

#### I6 is now an incremental-chain replay (v2.9)

**The old rule's disease**: it took one archived list and asked, item by item, whether its new_string was still present in the final. That fights every later change — as soon as a scan patches the same line, or a 回改 touches it, the old new_string is gone and I6 reports a false failure. Measured on chunk-005, that is what pushed the agent to **bypass apply-edits, edit the file by hand and rewrite the archived TSV to satisfy the ledger** (it happened not to blow up that time).

**The new rule**: start from the I2-verified draft, **replay every bound list in order in memory**, and require the resulting SHA-256 to equal the final's.

- The same line changed ten times produces **zero false positives** (L23 A→B then B→C replays to exactly C)
- Any edit that bypassed apply-edits **cannot match**, and fails
- A 回改 just hangs one more incremental list on the chain tail, so **I4/I6 never disappear**

Replay reuses apply-edits' `load_edits`/`apply_one` through `importlib` — **re-implementing the replacement logic would make the replayed bytes differ from the written bytes (newline handling, BOM, offset arithmetic) and produce false FAILs with no tampering at all.**

**Three kinds of chunk, three rules**:

| Chunk | Rule |
|---|---|
| New-flow (note carries `[commit]`/`[amend]`) | **Strict**: fetch the lists by the `findings_sha256` bound in the ledger, in order, and any un-accounted review archive in `edits-archive/` is a FAIL (catches both a privately added archive and an edited one) |
| Historical | **Adaptive**: A (full chain in order) → B (last list only) → B+ (each suffix starting later). Measured on the real disk, 12 of 16 chunks are chains, 4 hold a full-replacement `__002`, and one of those has an increment after it. Only when every combination fails does it fall back to the static landed check — which is the only thing that works for archives that are alternative candidates rather than a chain (oz chunk-032 holds `__001__review.tsv` plus seven `_edits032*.tsv` that all edit the same lines, so no two can be replayed in order) |
| No archive (early oz) | **Skipped**, not failed |

**All seven books verify FAIL 0.**

#### I3 / I4 must not read latest(review) (pitfalls fixed in v2.9)

Once amend appends a second review row, `latest(review)` IS the amend: its `findings` is empty → **I3 is silently skipped**; its `edits=1` → the I4 heuristic `n > max(edits*4, 40)` **fires a false WARN** on a 45-line initial review.

Correct rule: **I3 reads the FIRST review after the draft, I4 sums edits across all review rows of the chunk, I2 still uses the latest.**

**The six invariants**:

| # | Invariant | What it catches |
|---|---|---|
| **I1** | final == review byte-for-byte | The final was not copied from the review file |
| **I2** | The draft file still hashes to its latest snapshot | **The draft was rewritten/regenerated after being sent for review** (chunk 013) |
| **I3** | `findings > 0` requires `draft != review` (reads the **first** review) | Findings were reported but nothing changed |
| **I4** | total `edits > 0` requires at least one changed line | Edits were claimed but the final did not change |
| **I5** | prev is continuous and every rowhash recomputes | The ledger was edited, deleted or inserted into |
| **I6** | Replaying the bound lists from the draft must reproduce the final byte-for-byte | **Edits that bypassed the tool / partial landing** (26 findings, 23 landed) |

**Why I6 is necessary**: I3 and I4 are structurally too coarse. If the review found 5 items and only 1 landed, `draft != review` lets I3 pass and the changed-line count ≥ 1 lets I4 pass — exactly the shape of the oz chunk 020–024 incident. Replay turns "do the list and the final agree" into a hash equality, which is what actually closes that hole.

**A baseline is not a real-time anchor**: `baseline` records state "these files look like this NOW", not "the pipeline ran like this THEN". `verify --all` lists which chunks have only post-hoc baselines, because **I2 has no protective power over them** — the 45 baseline rows in oz all carry the same timestamp, which is the proof they were written after the fact.

**Rules**: never hand-edit `hashes.tsv` or `edits-archive/` (any edit breaks I5 / I6); a redone draft requires a new draft snapshot with a `--note` explaining why — **that is leaving a trail, not washing it away**, and the ledger keeps both draft records; `verify --all` must run every 10 chunks and before export, and must report FAIL 0.

**Why there is no human gate on redoing a draft**: a manual confirmation would interrupt the unattended goal loop, and what actually needs preventing is the **consequence** (edits claimed but not landed), not the **action**. I6's item-by-item check is what guards the consequence — it is more effective than forbidding the action, and it does not interrupt anything.

### protocol-lint.py — protocol compliance check (new in v2.3)

**The other tools check whether the WORK is right; this one checks whether the agent followed its own PROTOCOL.** Read-only, never modifies anything; it answers one question — did every action the protocol requires actually leave a trace? It deliberately does NOT re-check what the other tools already cover (placeholders → P, chain integrity → I5, list landing → `--verify` / I6, drift → A–M); it only looks at whether traces EXIST and are the right SHAPE.

    python protocol-lint.py -s <slug>                  # whole book
    python protocol-lint.py -s <slug> -c 12            # one chunk
    python protocol-lint.py -s <slug> --format detail  # expand aggregated warnings

**What it checks**:

| Group | Checks |
|---|---|
| **A report structure** | Every chunk has a section; the adjudication table is seven columns; numbering has no gaps or duplicates |
| **B progress and memory** | progress covers every chunk; memory has the 用户指令 / 回改 / 待裁定 sections; **no glued headings** (new in v2.4) |
| **C ledger stages** | draft / review / final are all snapshotted |
| **D cross-consistency** | Every chunk number in reports.md / progress.md really exists in translations/ |
| **E decisions.log** | Presence and field count (format only, never content) |

**Glued headings (new in v2.4)**: memory.md accumulates `## Chunk NNN` glued to the tail of the previous line when an append forgets its leading newline (oz has 15, storydeal 3). Nothing is lost — append-only holds — but machine parsing skips those chunks, **including this lint's own section statistics**, so a "progress is missing a chunk" warning may be a false alarm. The lint reports them explicitly. Headings that are not at line start but are a different level (statusgame's `### Chunk NNN`) are that book's own convention, not a defect.

**Ledger note column by column count (fixed in v2.8)**: the `baseline-only` detection reads the note column, whose position depends on the ledger format — **11-column legacy (oz) has it at `r[8]`, 12-column (with `findings_sha256`) at `r[9]`**. The old code was `r[8] if len(r) > 8 else r[9]`, and `len(r) > 8` holds for both formats, so it always took `r[8]`: 11 columns happens to be right, **12 columns read `findings_sha256` instead of note and baseline detection silently stopped working on new ledgers**. The fix branches on column count:

```python
notes = [r[9] if len(r) >= 12 else (r[8] if len(r) > 8 else "") for r in c_rows]
```

Crash reproduction: on a 12-column row the old code got `'FSHA'` (baseline recognised: False — missed), the new code gets `'baseline(post-hoc)'` (True); on an 11-column row both are right. The new book's ledger was never misjudged only because a hash happens not to contain the string "baseline" — **the bug was always there, it just never fired**.

**Three levels, and why**: the books here span a long time — oz has full reports and a ledger, storyscience uses four-column tables, and nwtrs / storydeal / how-to-devalue have no reports.md at all because they predate the mechanism. Mixing "historical legacy" with "the pipeline actually skipped a step" would bury real problems under a flood of false FAILs on old books. So:

| Level | Meaning | Example |
|---|---|---|
| **FAIL** | The book contradicts itself → a step really was skipped; fix it | reports covers almost every chunk but a few are missing; numbering jumps; a chunk number does not exist |
| **WARN** | Format is off, may be legacy → adjudicate by hand (same convention as verify-chunk) | Table is not seven columns; progress is missing a chunk |
| **INFO** | The whole book lacks a mechanism → usually predates it, **not an error**, never affects the exit code | No reports.md / no hashes.tsv |

**When to run it**: every 10 chunks (alongside the periodic full scan) and before export. A FAIL means the process dropped an action — **go and add the missing trace, do not edit the lint**.

**decisions.log (pipeline step 12d as of v2.5; append-only, five pipe-separated fields: `DATE | chunk | type | decision | reason`)** — records the judgements NO tool can check: why a discovery candidate was NOT registered in the glossary, why a review item was rejected, why a draft was redone, why a 回改 you considered was left alone. The adjudication table records what was DECIDED; this records what was deliberately NOT done, which is otherwise completely invisible — "the AI chose not to register 190 index terms" is currently only a claim, and this file makes it auditable. Its absence on older books is not an error.

**Why `.log` and not `.md`**: technically there is no difference — both are plain text. The difference is the *signal*: `.md` invites the AI to tidy it up (add headings, make a table, split sections), while this file's contract is "one line per record, five fields, append only", the same class as `hashes.tsv`. The `.log` name lowers the chance of that well-meaning tidying, because protocol-lint checks **field count ≥ 5** — add a header row or split it into sections and the check stops working.

**Why a separate file rather than part of memory.md**: protocol step 1 states that memory is re-read at the start of every chunk and **must stay short**. The reasons for declining registration can run to hundreds of lines; folding them into memory would make every chunk's opening re-read heavier and heavier.

#### v2.5: wiring the audit back into the pipeline

A tool, however good, **is not executed without a trigger**. v2.5 closes three gaps, all the same pattern — **the tool and its documentation were written, the trigger was forgotten** (the periodic full scan was lost the same way in v1.4, leaving only the "every 10 chunks" wording in a section heading):

| Gap | Fix |
|---|---|
| hash-ledger had **not a single call** anywhere in the 14-step pipeline | Step 4 pins the draft snapshot (which is what makes I2 meaningful); step 10 pins review + final, **with `--findings-file`** (otherwise I6 never runs and the work is wasted); step 12c adds `verify --all` |
| protocol-lint had no trigger | Step 12c adds `python protocol-lint.py -s <slug>` |
| Nothing re-pinned the ledger after a 回改 | Retrospective changes gain step (f): re-pin review + final with the reason in `--note` — otherwise the ledger describes a state that no longer exists |
| Step 9's exception registration never mentioned the `src=` format | Added, with the explicit instruction not to write the counts from memory but to read the source line and count code points |

Those 5 late fixes in oz had to be pinned into the ledger **by hand** afterwards (seq 84–87); with this in the 回改 procedure the trail is complete as it happens.

## Maintaining this plugin

Before changing the protocol or the scripts, read **[MAINTAINING.md](MAINTAINING.md)**. It records the constraints specific to this package and the traps already hit, including:

- **No ASCII double brace may appear anywhere in the persona prefix** (DSH parses them as variables and refuses to start)
- Prefix headings must be indented by exactly 16 spaces, and line endings must be uniformly LF
- YAML validation must use DSH's own schema (plain js-yaml fails on `!!js` tags)
- The discipline for protocol edits: back up → diff-review the deleted lines → validate → sync both READMEs → bump the version
- **Check a new hard rule against the existing ones before adding it** — v2.7's first draft wrote `Leave NO _tmp_*.py, ever.`, which clashes head-on with Editing discipline's "throwaway scripts are fine and expected"; only the self-check caught it
- **The `applyPatch: false` lock on `tool-fs`** — official `apply_patch` is enabled by `dsh-base` and the Web `standard` preset (the default is false, but base turns it on); this preset states false explicitly so an upgrade cannot bring it into a translation session carrying its "prefer me" system guidance. See MAINTAINING.md §4b

The change history lives in **[CHANGELOG.md](CHANGELOG.md)** — it records *when* something changed, *what real problem triggered it* and *how it was verified*, complementing `MAINTAINING.md` (the rules) along the time axis.

Both files are deliberately **not named `AGENTS.md`**: DSH's `agent-instructions` collects `AGENTS.md` / `CLAUDE.md` from the working directory upwards, and this package sits under a different parent than the translation workspace — putting one in the workspace would pollute every session there (book translation, and anything else you do in that directory). They are **not auto-loaded**; read them deliberately before editing the protocol.

## License

MIT License — see [LICENSE](LICENSE).
