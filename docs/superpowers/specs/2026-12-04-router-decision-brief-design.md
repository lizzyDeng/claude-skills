# router 决策摘要（decision brief）设计

2026-12-04 · 适用 `/router`（aifriends、kiln 两个项目共用这份 skill）

## 1. 意图

用户在 viber-code 的一个 session 里同时管 aifriends 和 kiln 两个 router。router 交给用户拍板的决定单项现在只有一行，而且是 worker 写给 router 看的话，例如：

> T209 方向卡 v1：维护（解锁 T197）：周报 weekly.py 仍连旧库（super.json = r7nlc5me）…

用户看不出 T209 是什么、要解决什么、「解锁 T197」是什么意思、方案是什么，没法决策。卡本身（`cards/T209.md`，14 KB）其实写得很完整，问题出在交给人的那一行。根因在协议：SKILL.md 第 8 节要求「每条 ≤ 100 字」「不复述 worker 的长篇输出，给路径」，`submit-card` 生成的决定单项 summary = 「T 号 + 方向卡 vN + 票标题」。

用户 12-04 定的标准（原话）：
- 「如果是让 agent 之间能看懂，那这个信息不用问我。」
- 「如果是需要人决策，就需要写问题的标题和原因，解决的是什么问题。方向卡的基本方案是什么，否则如何决策？」

用户认可的样例（Q875 按 T209 卡重写）：

```
Q875 · 确认方案：周报连错了库，本周数字是假的
问题：12-04 推到 Lark 的周报，库里的数只算到 11-30。her 11-29 换了新库，
      周报还连着旧库，所以「开口率 -15 点」等 4 条结论是假的，不是产品变差。
影响：「新用户开口后聊不下去」那张票要拿这期周报判效果，现在判不了。
方案：① 周报改连新库  ② 加一道检查：库里最新消息超过 24 小时没更新就报错、
      不出数，以后再换库不会悄悄出错  ③ 重跑本期，Lark 推一张「更正版」
      ④ 顺手改 3 个还在用的分析脚本
代价：改约 30 分钟，重跑 60–90 分钟，不花钱；会多推一张更正版卡到 Lark。
router 建议：同意（已当场核过，新库数据完整）。
你回：「Q875 同意」/「Q875 改：…」/「Q875 驳回：…」
卡：.claude/router/cards/T209.md
```

## 2. 目标 / 非目标 / 反目标

**目标**
1. 每个交给用户的决定单项都带一份结构化的**决策摘要（brief）**，格式即上面的样例，由代码校验（缺段、超长、内部编号一律拒收）。
2. `status`（文本和 JSON）和看板显示 brief。没有 brief 的项标「待补背景」，router 不许交给用户。
3. **代码面冲突项（`conflict`）一律由 router 自己定**，包括老票，不进用户的列表（用户 12-04 同意）。
4. 现有积压补齐：aifriends 现在决定单 35 项，router 逐项补 brief；冲突项 router 自己清掉。

**非目标**
- 不推 Lark。用户明确说 aifriends 不推到 Lark。router 自带的 Lark 推送（`notify.py`，两个项目 `lark_config` 都是 null）保持关闭；brief 永远不进 Lark、不进 GitHub。用户读 brief 的地方是 viber-code 这个终端 session（Herdr）和本地看板；本次不给 lark-relay 加任何读 router 的能力。
- 不改「谁定什么」的其他规则：方向卡、花钱、判真、上 prod 等仍归用户。
- 不做跨项目的汇总台。用户在 viber-code session 里管理时，那个 session 直接读两个项目的 `router.py --root <项目> status`；本次只保证这份输出可读。
- 不处理积压项「过期没清」（例如 Q628 写着「用户现在不用回」却挂了 10 天），另开一件事做。

**反目标（做到了也算失败）**
- brief 变成第二份长篇：每段一两句，整份读完不超过半分钟。
- router 在 brief 里编东西：每段只能来自卡、票、事件、worker 原文；材料里没有的段写「无」，不推测。
- 内部编号出现在给人看的文字里（T209、D912、PR #1468、W2、commit sha、「router 裁决 2」）。

## 3. 约束

- brief 含产品细节和数据摘要：只存在本地 `state.json`（`.claude/router/` 已 gitignore），渲染到本地 `board.html` 和终端。不进 issue / PR 正文（防泄漏闸照旧），不进 `notify.py` 的 Lark 文本（`notify.py` 只写件数和编号的规则不变）。
- 两个项目的 daemon 都在跑：`state.json` 的决定单项加 `brief` 字段，必须对没有这个字段的旧项向后兼容。
- live 的 router 跑在主 checkout `~/works/claude-skills`（分支 `router/product-play`，PR #66 未合）。那里还有 12-03 08:12 留下的未提交改动（tick.py、github.py、worker.md 等 11 个文件，别的 session 的工作）。本次在 worktree `feat/router-decision-brief`（基于 `router/product-play` a4b67b5）开发，PR 指向 `router/product-play`。上线前要先处理主 checkout 的那批未提交改动（见第 7 节）。

## 4. 方案比较（用户 12-04 选 B）

| | 做法 | 取舍 |
|---|---|---|
| A | 只改 SKILL.md：去掉 100 字上限，router 交给用户前现场读卡、写摘要 | 约 1 小时；全靠模型自觉，没有校验；摘要只在终端里一闪而过，看板和 `status` 照旧是一行 worker 话；同一项每次被问都重写 |
| **B（选中）** | brief 存进决定单项，代码校验格式；`status` / 看板显示；方向卡由 worker 先写人话摘要 | 约半天；写一次处处一致，格式有代码保证 |
| C | 不改 router，由用户所在的 viber-code session 现场读两个项目的文件翻译 | 只改了用户看到的那一层；router 自己交出来的、看板上的仍是旧格式；每次重读一堆文件费 token |

## 5. 设计

### 5.1 brief 的结构

决定单项（`state["queue"][i]`）加一个可选字段：

```json
"brief": {
  "title": "确认方案：周报连错了库，本周数字是假的",
  "problem": "…问题是什么、原因是什么…",
  "impact": "…不处理会怎样 / 影响谁…",
  "plan": "…方案要点（方向卡必填）…",
  "cost": "…时间、钱、对外动作…",
  "recommend": "…router 的建议和一句理由…",
  "reply": "「Q875 同意」/「Q875 改：…」/「Q875 驳回：…」",
  "at": "2026-12-04T03:00:00Z"
}
```

渲染（`status` 文本、看板、router 给用户的消息都用同一个函数）：

```
Qn · <title>
问题：<problem>
影响：<impact>
方案：<plan>
代价：<cost>
router 建议：<recommend>
你回：<reply>
卡：<卡路径>          ← 只有 card 项，由代码自动加，不在 brief 里
```

没填的可选段不显示。

**各类项的必填段**（`title`、`problem`、`reply` 所有项都必填）：

| kind | 另外必填 |
|---|---|
| `card`（方向卡） | `plan`、`cost`、`recommend` |
| `spend`（花钱） | `cost`、`recommend` |
| `prod`（上 prod） | `impact`（这次会带哪些改动上去）、`recommend` |
| `handson`（要人动手：走查、扫码、登录） | `plan`（写成「怎么做」：几步、在哪、看到什么算过） |
| `direction`（含 topic=next / assumption） | `recommend`（方向归用户的项写「方向归你定」加一句 router 的看法，没有看法就写「无」） |
| 其余（`verify_problem`、`close`、`harm`、`return`、`postlaunch`、`stuck`、`start`） | 无 |
| `conflict` | 不收 brief：这类由 router 自己定（5.5） |

**校验**（`router.py brief` 写入时，不过就拒，项留着不动）：
- 缺必填段，或段是空字符串。材料里确实没有的写「无」。
- 长度：`title` ≤ 30 字；`plan` ≤ 250 字；其余每段 ≤ 150 字（字数口径：ASCII 算半个字，其余算一个字；在 router 里自己实现，不 import lark-relay）。
- 内部编号：所有段都不许出现票号 `T\d+`、决定号 `D\d+`、墙号 `W\d+`、`PR #?\d+`、裸 `#\d{3,}`、7–40 位十六进制 sha、`router 裁决`、文件路径（含 `/` 加扩展名，或以 `~/`、`.claude/` 开头）。唯一例外：`reply` 里可以出现这一项自己的 `Qn`。拒的时候报出命中的那一串，router 改成人话（「解锁 T197」→「『新用户开口后聊不下去』那张票」）。

### 5.2 命令

- `router.py brief <Qn> --from <brief.json>`：校验，写进该项的 `brief`（再写一次就覆盖），输出 `{"ok": true, "text": <渲染后的文本>}`。`<Qn>` 不在决定单上，或是 `conflict` 项，就拒。
- `router.py brief-context <Qn>`：只读，把写 brief 要用的材料一次打印出来，router 不用自己去翻：
  - 这一项的原 summary、kind、topic；
  - 票：标题、`problem`、`why`（人群、指标、证据）、墙（业务票），kind（老票 / 维护 / 业务）；
  - 原文里出现的**其他**票号 → 那张票的标题和一句 problem（「解锁 T197」靠这个翻译）；
  - card 项：卡里「## 给用户的摘要」一节全文（5.3），没有这一节就给「方案方向」「代价 / 工作量」两节；
  - 这张票最近 5 条事件的 summary。
- `status` 文本：有 brief 的项按 5.1 渲染；没有 brief 的项显示一行 `Qn [待补背景] <kind>：<原 summary 前 60 字>`（给 router 自己看的，提醒它先补）。`status --json` 里每项多 `brief`（没有就是 null）和 `brief_text`（渲染后的文本，没有就是 null）。
- 看板 `board.html`：「等你」一栏只放有 brief 的项，每项显示完整 brief（问题、方案等分行），「你回」那段放在原来 `say` 的位置。没 brief 的项不进「等你」，另起一行灰字「router 正在补背景：n 项」，不列内容。`conflict` 项不进「等你」，计入「router 在处理」。

### 5.3 方向卡：worker 先写人话

- `worker.md` 的方向卡格式加最后一节 `## 给用户的摘要`（在「交卡前自查」之前），五行：问题（含原因）/ 解决什么 / 方案要点 / 代价 / 要用户定什么。写给没读过卡的人：不用票号、PR 号、文件路径。
- `submit-card`：卡里没有 `## 给用户的摘要` ⇒ 拒（同 `## 未解决的挑战` 的校验方式），报错让 router `tell --resume` 叫 worker 补。
- router 方向审（SKILL 第 4 节）审完、`submit-card` 之后，照这一节和 `brief-context` 写 brief（`router.py brief <Qn>`），再交用户。worker 的摘要是素材，router 负责改成样例那样、过校验。

### 5.4 router 的协议改动（SKILL.md）

- **第 2 节 `new_queue` 一行**：「告诉用户」之前先补 brief：`brief-context` → 写 brief JSON → `router.py brief`；交给用户的就是它输出的 `text`，一项一段，不再一行 ≤ 100 字。判真项原来要求写的内容（问题、人群、产品诊断、卡在哪、影响分、证据路径）落进 brief 的对应段，证据路径不写进 brief，留在 `brief-context` 里。
- **第 8 节**：「每条 ≤ 100 字」改为「要用户回的事用 brief 原文（5.1 的长度上限由命令保证）；其余汇报照旧精简」。「不复述 worker 长篇输出」保留：brief 是压缩，不是复述。
- **第 1 节启动**：新增一步：`status` 里有「待补背景」的项 ⇒ 先逐项补 brief，补完再汇报。积压的 35 项就靠这一步补齐。
- **第 5 节「谁定什么」**：代码面冲突一行改为 router 定，所有票都算；外部 session 撞锁的要带一行知会（5.5）。

### 5.5 代码面冲突归 router

- `router.py answer <Qn> … --as-router` 对 `conflict` 项放行，不管是哪类票。现在只放行维护票和业务票（`_check_as_router`），老票的冲突会被拒。积压的 3 项（Q695、Q696、Q720）都是老票，票早已上线（postlaunch）。
- router 照现有第 4 节分配锁的规则自己判断：等放锁、`surfaces --set … --force` 抢锁、或者让 worker 收窄范围。持锁的票已经上线、停了或被接管的，直接清掉这一项。每次记一条 `decide`。
- `conflict` 项不收 brief、不进「等你」、不要用户回。给用户看的只有外部撞锁那一行知会（下一条）。
- **外部 session 撞锁给用户一行知会（用户 12-04 选定）**。用户自己开的 session（例如 Q696 的 t168-base）改了 worker 锁着的代码面时，router 能管 worker，管不住那个 session，完全不说的话用户会接着在 worker 的改动上叠改。所以：
  - router 照样自己处理，这一项不进「等你」，用户不用回；
  - `answer <Qn> --as-router` 处理外部撞锁项时必须带 `--notice "<一行>"`，没带就拒。这一行写清：哪个 session（worktree 名，比如 t168-base）、哪块代码（代码面名）、和哪件事撞了（票标题，不写票号）、router 怎么处理的（比如让 worker 等你改完再接着做）。校验同 5.1：≤ 150 字，不许出现内部编号，外部 worktree 名放行；
  - 知会存进 `state.json` 的 `notices`（记着冲突的 key：worktree|代码面|票），`status` 文本 / JSON 和看板都单列「知会（不用回）」；
  - 外部 session 不再占着那块代码（tick 的冲突集合里没有这个 key 了）时，知会自动移走；
  - 怎么认出外部撞锁项：tick 推这类项时在项上记 `external: <worktree 名>`；积压的老项（Q696）没有这个字段，按 summary 以「外部 session 」开头认；
  - worker 自己越界那类冲突（Q695、Q720）不出知会，router 静默处理。

### 5.6 摘要跟着内容走（实现者 12-04 提出，我定）

决定单项会被代码改写或重建：整批 prod 项在批次不变时原地改 summary；v1 的 prod 项每次 `prod-batch` / `released` 都删掉重推、换新 Qn；`merge` 把有害项挪到别的票并改 summary；start 项的「几张」每次读都重算。brief 不能跟着旧内容走。

- **指纹**：`router.py brief` 写入时，把这一项当下的指纹存进 `brief.basis`。指纹 = (kind, ticket, `queue_view` 给出的 summary, batch_key) 的哈希。
- **过期即缺**：`queue_view` 读出时，`brief.basis` 和现在的指纹对不上 ⇒ 这一项按「没有 brief」处理（`status` 显示 `[待补背景]`，看板不进「等你」）。所有改写点不用一个个去清 brief。
- **叫醒 router**：tick 每轮找出缺 brief（包括过期）且这个指纹还没报过的项，放进新的唤醒字段 `brief_needed`（加进 `WAKE_KEYS`），项上记 `brief_asked = 指纹` 去重。新推的项本来就在 `new_queue` 里，不重复报。
- **v1 prod 项不再每次重推**：待上 prod 的票没变就保留原项和 Qn（同整批路径的 batch_key 做法），避免 brief 每跑一次就作废。

## 6. 测试（TDD，tests/router/）

- `brief`：各类项缺必填段 → 拒；超长 → 拒；每种内部编号各一例 → 拒，并报出命中串；`reply` 里自己的 Qn → 放行，别的 Qn → 拒；`conflict` 项 → 拒；合格 → 写入，`text` 与 5.1 的格式一致；覆盖写。
- `brief-context`：原文提到的其他票号被解析成标题；card 项取到「给用户的摘要」一节。
- `status` 文本 / JSON：有 brief 的渲染；没有的显示「待补背景」；旧 `state.json`（项上没有 `brief` 键）能照常读。
- 看板：「等你」只含有 brief 的项；「正在补背景：n 项」；conflict 项不在「等你」里。
- `submit-card`：缺「## 给用户的摘要」→ 拒。
- `answer --as-router` 对老票的 conflict 项 → 放行。
- 外部撞锁项：不带 `--notice` → 拒；带了 → 存进 `notices`，`status` / 看板出现在「知会」里；冲突消失后下一轮 tick 移走；老项按 summary 前缀认得出；worker 越界的冲突项不要求 `--notice`。
- `test_docs.py`：SKILL.md / worker.md 的新段落（照现有文档测试的写法）。
- 指纹：写 brief 后改 summary / ticket / batch_key → 读出为「待补背景」；不改 → 照常显示。tick 对缺 brief 的项报一次 `brief_needed`，同一指纹不重报，指纹变了再报。v1 prod：待上的票不变时 Qn 不变。
- 现有 675 个测试全过。

## 7. 上线

实现计划到「worktree 分支上按任务提交、全部测试通过」为止。推送、开 PR、合并、上线都等用户说了再做（我定）。上线步骤：

1. PR 指向 `router/product-play`，用户同意后合进去。
2. 主 checkout（live）有 12-03 那批别的 session 留下的未提交改动，其中 `worker.md`、`test_docs.py` 和本次改动重叠。不替它提交；上线时先看它当时的状态，再问用户怎么处理。处理完再 pull。
3. 两个项目各跑 `router.py --root <项目> daemon stop`，再 `daemon start`。daemon 进程里已经载入的旧代码不会自己更新，不重启的话它会每 60 秒按旧格式重写一次看板；`/router` 启动时 daemon 已在跑就不会重启它。
4. 让 aifriends（Herdr t2）和 kiln（Herdr t3）的 router 各重跑一次 `/router`：启动那一步会逐项补 brief；aifriends 的冲突项由 router 自己清掉。
5. 验收：在 viber-code session 跑两个项目的 `router.py --root <项目> status`，等用户回复的每一项都按样例的格式显示；用户抽一项（例如 Q875）确认能直接回。

## 8. 留给实现者

- 内部编号正则的精确写法（以第 5.1 的清单为准，宁可多拒，拒了 router 改写）。
- 看板上 brief 的具体样式（沿用现有 `.decide` 的配色）。
- `brief-context` 的输出格式（JSON 一行，和其他命令一致）。

## 9. 用户定的 / 我替用户定的

**用户定的**
1. 外部 session 撞锁：router 自己处理，但给用户一行知会、不用回（12-04 用户选「1」，写在 5.5）。

**我定的（用户审文档时核对）**
1. 摘要跟着内容走：指纹过期即缺 + `brief_needed` 叫醒 router + v1 prod 项不再每次重推（5.6）。
2. 上线到哪一步：计划只做到本地分支测试全过；推送、PR、合并、上线等用户说；主 checkout 别人的未提交改动不替它提交，上线时再问（第 7 节）。
3. 上线加一步：两个项目的 daemon 各重启一次（第 7 节第 3 步）。
4. 读 brief 的地方：viber-code 终端和本地看板；不改 lark-relay；字数口径在 router 里自己实现（第 2 节、5.1）。
