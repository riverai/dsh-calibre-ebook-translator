# MAINTAINING.md — 维护本 preset 的注意事项

面向**改这个包的人**（包括未来的 AI 助手）。用户文档见 `README.md` / `README.en.md`。

本文件不在 DSH 的 `agent-instructions` 自动发现链上（它只从 cwd 逐级向上找
`AGENTS.md` / `CLAUDE.md`），**不会自动读入**——这是刻意的：本包目录与翻译工作区
不同父目录，放 `AGENTS.md` 会污染工作区里的所有会话（书籍翻译、以及任何别的事）。
**开始改协议前请先读本文件。**

---

## 1. 双花括号陷阱（最重要，2026-12-17 踩过）

DSH 的 `dsh-system-prompt`（0.2.2-rc.5 起）会对 **persona prefix** 做变量插值：
扫描每一个 ASCII `{{`，要求变量名匹配 `^[a-z][a-z0-9_]*$` **且**必须已注册
（目前只有 `model` 和 `provider`）。不满足就**拒绝启动**：

```
malformed prompt variable reference "{{...}}" in section "deployment:persona-prefix"
```

persona 的 Config 只有 `prefix` / `suffix` / `complete` / `includeRuntimeContext`，
**没有 `interpolate: false`**，无法关闭插值。

### 三种失败模式（一次只报一个，必须一次全清）

| 写法 | 失败原因 |
|---|---|
| `{{...}}` | `...` 不匹配变量名规则 → malformed |
| `{{id_00006}}` | 名字合法但**未注册** → unknown variable |
| `{{id_NNNNN}}` | 含大写，不匹配 → malformed |

### 各位置能否写字面 `{{id_00006}}`

| 位置 | 能否 |
|---|---|
| **persona prefix**（`cordis.patch.yml` 的 prefix 块） | ❌ **不能** — preset 无法启动 |
| **译文文件** `translations/chunk-NNN.txt` | ✅ **必须写** — verify-chunk 按 ASCII 形态匹配 |
| README / 本文件 | ✅ 可以 — 不是 prompt 输入 |
| 工作区根 `AGENTS.md` | ✅ 可以，但**不要在那里写本包的事**（会污染该目录所有会话） |

### 在 prefix 里提到占位符的正确写法

用**全角花括号** `｛｛...｝｝` 或文字描述，**并明确写上"不要把全角形式抄进译文"**——
否则 AI 会照着文档写错锚点。prefix 里已有这句话（见 step 4 与 verify-chunk 段）。

### 改完 prefix 必跑的检查

    node -e "const s=require('fs').readFileSync('cordis.patch.yml','utf8');console.log([...new Set(s.match(/\{\{[^}]*\}\}/g)||[])])"

输出里除了 `{{cwd}}`（在 YAML **注释**里，注释不属于 prefix，安全）和 `{{model}}`
（真实变量）之外，**不应有别的**。注意：判断依据是 **prefix 文本**内有什么，
不是整个 YAML 文件——`{{cwd}}` 在注释里所以无害，但它若进了 prefix 就会报
unknown variable（本项目踩过这个：写文档时举例用了 `{{cwd}}`，验证脚本当场抓出）。

---

## 2. 目录关系与同步

```
插件包（本目录）                        翻译工作区
C:\Users\River\Documents\               C:\Users\River\OneDrive\文档\dsh\
  dsh-preset-book-translator\             ├─ *.py            ← 7 个脚本（改完要从包同步到这）
    ├─ cordis.patch.yml  ← 协议          ├─ books/<slug>/   ← 绝不动
    ├─ README.md / README.en.md          └─ PROTOCOL-PATCH.md（历史遗留的补丁文档）
    ├─ scripts/*.py       ← 脚本源
    ├─ package.json       ← 版本号
    └─ MAINTAINING.md     ← 本文件
```

**改脚本的流程**：改 `scripts/` 里的源 → 复制到工作区根目录 → 在工作区跑回归。
协议（`cordis.patch.yml`）是唯一的协议源，工作区**没有**副本。

**7 个脚本**：`verify-chunk.py`、`apply-edits.py`、`glossary-append.py`、
`scan-consistency.py`、`export-full.py`、`hash-ledger.py`、`protocol-lint.py`。
职责正交，**不要合并**。

---

## 3. 改协议的纪律（用户多次强调，违反过）

1. **先备份**到工作区的 `_bak_before_<主题>/`
2. **改完用 `Compare-Object` 复核删除行**——每一行删除都必须是有意重写。
   用户明确要求"不能丢失原有内容"，历史上出过整节替换丢内容的事故。
3. **验证 YAML 能解析**（见下节），并且**跑一遍 DSH 插值扫描**（见 §1）
4. **不要动 `books/` 下的任何文件**，除非用户明确要求——分析日志、升级工具时
   尤其容易顺手改坏数据。测试一律在临时目录做。
5. 改协议/脚本后**同步 README 两版 + 升版本号**（用户每次都会要求）

---

## 4. YAML 验证（必须用 DSH 自己的 schema）

裸 `js-yaml` 会在 `!!js` 标签上失败。用 `.cjs` 扩展名（`.js` 会因父 `package.json`
的 `"type": "module"` 而失败）：

```js
const { readFileSync } = require("fs");
const yamlPath = require.resolve("js-yaml", { paths: ["<DSH app-boot 目录>"] });
const yaml = require(yamlPath);
const JsExpr = new yaml.Type("tag:yaml.org,2002:js", {
  kind: "scalar", resolve: () => true, construct: (d) => d,
  predicate: (o) => typeof o === "string", represent: (o) => String(o)
});
const text = readFileSync("cordis.patch.yml", "utf-8");
const doc = yaml.load(text, { schema: yaml.JSON_SCHEMA.extend(JsExpr) });
const prefix = doc[0].insert[0].config.plugins.find(p => p.id === "persona").config.prefix;
// 1) prefix.includes(...) 做内容回归
// 2) 复刻插值扫描确认不会启动失败（见 §1）
```

DSH app-boot 目录形如：
`C:\Users\River\AppData\Local\nvm\v24.16.0\node_modules\@deepseek-ai\dsh\node_modules\@deepseek-ai\dsh-app-boot`

---

## 5. 已知会复现的坑

- **prefix 里的标题缩进必须正好 16 空格**（0 或 32 都会
  `YAMLException: bad indentation of a mapping entry`）
- **行尾必须统一 LF**——pwsh 替换容易混入 CRLF，混合行尾会让解析失败
- **pwsh here-string 可能引入不可打印字符**，写完扫一遍
  `[\x00-\x08\x0B\x0C\x0E-\x1F]`（踩过：一个 U+0008 让整份 YAML 加载失败，
  而它恰好紧贴一个英文字母，清洗时把那个字母一起删掉了）
- **`.verify-exceptions` 登记必须带 `src=U+2014:n,U+2013:n,U+002D:n`**，
  脚本会与源文实测比对——例外是"关掉某行检查"的开关，基于错误事实的例外
  会让该行永久裸奔（oz chunk-027 事故）
- **别把"数据已修好"当成"系统不会再犯"**——改检查前先做**崩溃复现**：
  在临时目录把事故现场还原，确认旧版本确实抓不到（oz chunk-020 咒语 em dash：
  还原后旧版 16 项全 PASS、0 FAIL）

---

## 6. 排查启动失败

| 报错 | 原因 |
|---|---|
| `malformed prompt variable reference "{{...}}"` | prefix 里有非法双花括号，见 §1 |
| `unknown prompt variable "{{x}}"` | 变量名合法但未注册（只有 `model`/`provider`） |
| `bad indentation of a mapping entry` | prefix 内标题缩进不是 16 空格，或混入了 CRLF |
| `the stream contains non-printable characters` | pwsh here-string 引入了控制字符 |
