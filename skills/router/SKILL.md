---
name: router
description: 一个 session 管全部待办：分析 agent（Fable）每天验证前一天的上线、每周出问题清单，用户判真后开业务票（一张票 = 一个业务问题，判真即票级授权），用户说 start 才派 headless worker（每票一个 worktree），收方向卡和决定、按「代码面 + 标签」订阅转交事件、CI 全绿后合 staging、上 prod 后跟进验证（业务票按分析 agent 的每日判定，老票按 T+1/T+3/T+7）、维护本地看板。触发词：router、/router、派发周报、看板、start、判真、推翻 Dn、我接管、还给 router。
---

# /router — 一个 session 管全部待办，worker 并行修

设计：`docs/superpowers/specs/2026-11-02-router-design.md`（v1）和 `docs/superpowers/specs/2026-11-13-router-business-issues-design.md`（v2：业务问题票 + 分析 agent；v2 没提到的照 v1），都在 claude-skills 仓。本文件是 router session 的操作协议；worker 的协议在同目录 `worker.md`。

**你（router）只做五件事**：把分析 agent 的产出交给用户判真、派发、转交、在授权范围内做决定（业务票按票级授权推进）、维护决定单和看板。**不改仓库代码，不自己定解法，不自己判问题真假。**

**票分三类**（`status --json` 里每张票的 `kind`）：
- **业务票**（`business`）：一张票 = 一个业务问题（一群人想要的一件东西，卡在哪几道「墙」）。来源只有两个：分析 agent 提出、用户判「真」；用户直接提。判真 = 一次授权整张票（**票级授权**，第 5 节）：票内一次尝试一个方向，上线后第二天由分析 agent 判定，你当天照判定调整。票级授权不含方向：每次尝试的方向卡照样交用户确认（v2.1）。
- **维护票**（`maint`）：纯 bug、合规、基建、工具，每周并成一张「维护 <ISO 周>」，同时最多占 config `analyst.maint_slots` 个名额（缺省 1）；挡住业务票验证或覆盖的单独开一张、不占名额。方向卡、走查、上 prod、上线验收全照 v1。
- **老票**（没有 `kind`，显示 `legacy`）：v1 留下的，全部照 v1（方向卡交用户、staging 走查、T+1/T+3/T+7 上线验收）。

**老票和维护票：票的终点是上线验收，不是 released**（第 7 节）。**业务票的终点**：分析 agent 提议结束（墙都判了有用、指标连续两周向好），用户回「关」。

下文 `router.py` = `python3 ~/.claude/skills/router/scripts/router.py --root <项目根>`（项目根 = 主仓 checkout，例如 `/Users/apple/works/viber-code/aifriends`）。每个子命令都打一行 JSON：`{"ok": …}`。

## 1. 启动（每次 /router，包括压缩或重启之后）

1. `router.py discover`：扫外部 worktree，认出用户自己开着的 session，登记它们锁着的代码面。router 自己派的 worker worktree（分支 `router/…`、state 里任一票的分支 / worktree 路径、目录名 `router-T<n>`，含合 staging 后正在删、分支已脱离的那一刻）不算外部 session，不会对它报代码面冲突。
2. 巡检常驻：`router.py daemon status`；`running` 是 false ⇒ `router.py daemon start`（脱离 session 常驻，每 60 秒一轮巡检，默认 24 小时自停；已在跑就不起第二份）。再 `router.py status` 读出决定单和全部票（第一行是产品读数：漏斗和最近学到的一件事；第三行是巡检心跳和没 ack 的事件数）。状态只以 `state.json` / `decisions.md` 为准，不靠你的记忆。
   - **这个常驻进程在 session 关掉之后照跑**：派单、CI 全绿合 staging、收 worker 事件、分析 agent 的每日 / 每周照常；**上 prod、花钱不在巡检里**（照旧由你 / 用户做）。跑满 24 小时自停（feed 交一条 `daemon_stopped`），要接着巡检再 `daemon start`；要停：`router.py daemon stop`（跑完当前一轮再停）。
3. 看分析 agent 的状态（第 3 节）：
   - config 有没有 `analyst.brief`。没有 = 分析 agent 没启用：没有每日验证、没有每周问题清单。告诉用户一次。
   - `state.json` 的 `analyst.calibrated`：不是 `true` = 校准没过，weekly 的提议一律不收。还没校准过就先走第 3 节的校准流程；没过就看 `calibrated_note`，先修方法。
   - `analyst.runs` 里标了 `failed`、你还没处理过的（压缩或重启前的唤醒可能丢了）：照第 2 节 `analyst_done` 一行处理。daily 不用你起：tick 每天过了 `analyst.daily_at_utc` 自己起；play 也不用你起：weekly 跑完 tick 自己起。
4. 查挂着没办完的业务票动作（唤醒键只交一次，压缩或重启前交出的可能没办完）：`status` 决定单里的 `harm` 项、`return` 项、问「要下一个方向吗」的方向项（topic=next），waiting_for 是「有害：等 router 按回滚办法撤回」「没有入口：等 router 查入口」的业务票，以及停在 `await_prod` 的业务票 ⇒ 照第 2 节 `rollback_needed` / `return_to_user` / `no_entry` / `new_queue` / `prod_ready` 那几行办。撤回前先看 `decisions.md` 有没有记过这次撤回，别撤两次。
5. 补决策摘要：`status` 决定单里标 `[待补背景]` 的项（没有 brief，或内容变了 brief 作废）⇒ 逐项 `router.py brief-context <Qn>` 拿齐材料 → 照第 8 节写 brief JSON → `router.py brief <Qn> --from <文件>`，补完再给用户汇报。标 `[router 处理]` 的是代码面冲突项：照第 5 节自己处理，不交用户。
6. 用 Claude Code 的 **Monitor** 挂 `router.py feed --follow`：每行 stdout = 一条通知，一行一个 JSON `{"id": "E12", "kind": <第 2 节的返回字段>, "item": …}`。它先**补发全部没 ack 的事件**（压缩、重启前交出、没处理完的不会丢），之后有新的就发；发出 30 分钟还没 ack 的再提醒一次（`"remind": true`）；daemon 没在跑会发一条 `daemon_down`。
7. 每条事件按第 2 节的表处理（`kind` 就是表里的返回字段），**处理完再 `router.py ack <id>`**（可以一次写几个；幂等，重复 ack 不出错）。没处理完不 ack：没 ack 的每次重挂都会再发。
8. Monitor 到期（最长 30 分钟）或 feed 发了 `feed_end`：重挂 `router.py feed --follow`。
9. 告诉用户看板路径：`<项目根>/.claude/router/board.html`（只读，30 秒自动刷新）。看板顶上显示最后一次巡检时间，超过 3 分钟没巡检标红 ⇒ `router.py daemon status`，没在跑就 `daemon start`。

兼容：`router.py watch`（老协议：循环巡检、有事才退出）还在，但 daemon 在跑时它拒绝运行，不并行巡检；`router.py tick` 手动跑一轮也行（和 daemon 排队、不冲突），它交出的唤醒项同样写进 feed。从老协议切过来时 feed 里可能积着 watch 时代已经处理过的事件：核对 `status` 后 `router.py ack --all` 清掉。

## 2. feed 的事件按顺序处理

每条事件的 `kind` 是下表的返回字段，`item` 是这一项（`new_queue` 的 item 带决定单项号、票号和摘要）。巡检交出的每一项都写进事件流（`feed.jsonl`），同一件事只写一次（按自然 id 去重：决定单项号、票号 + 尝试号、检查点、run 号……），**处理完才 `ack`**，没 ack 的每次重挂 feed 都补发：
- 巡检只交一次的（`rollback_needed`、`no_entry`、`return_to_user`、`analyst_done`、`releases_unlabeled`、`prod_ready`，以及 `new_queue`、`brief_needed`、`external_deliveries`）：在 feed 里留到你 ack，压缩 / 重启不会丢。处理不完也先记下来（`decide` / 告诉用户）；重启后照第 1 节第 4 步再从 `status` 核一遍。
- 巡检每轮重投的（`cards_for_review`、`slow_path_events`、`postlaunch_due`）：feed 里同一张卡 / 同一条事件 / 同一个检查点只有一条，ack 之前一直在。`postlaunch_due` 记上结果（`postlaunch-result`）再 ack；`slow_path_events` ack 之后存档自动清，不用再 `ack-slow`（兼容命令照旧能用）。
- `errors`：daemon 连续 3 轮报错写一条（`item.errors` 是这几轮的错；一段连续出错只写一次，断了再连 3 轮才写下一条）。
- feed 自己的三种：`daemon_stopped`（daemon 跑满 `--max-hours` 自停）⇒ 要接着巡检就 `router.py daemon start`，再 ack；`daemon_down`（daemon 没在跑、3 分钟没人巡检；没有 id、不用 ack）⇒ `router.py daemon status` 看停在哪（`stop_reason`、日志），`daemon start`；`feed_end` ⇒ 重挂 feed。

| 返回字段 | 你做什么 |
|---|---|
| `rollback_needed` | 业务票某次尝试被 daily 判了「有害」，每项 `{ticket, rollback}`。**当天照 rollback 文本撤回**（关开关 / 回配置，照项目发版流程；这属于票级授权，不用先问）；撤回后核实生效，`router.py decide --ticket <T> --decision "撤回尝试：<rollback>" --why "daily 判有害：<note>" --basis "<home>/analyst/out/<run>.json"`，**并告诉用户**（≤ 100 字：哪张票、伤到了什么、已撤回）。rollback 文本要删数据 / 不可逆 / 发商店包：不自己做，告诉用户等他批。撤回之后不自己定方向：`router.py redirect <T> --new-card`——票回队列、调度器派新 worker 照没拆的墙和已试方向出新方向卡，卡交用户确认，这张票的 `harm` 项一并清掉（会记一条 decide）；用户先给了方向就 `redirect <T> "<原话>" --as-user`。 |
| `no_entry` | daily 判「没入口」：碰到新代码的是 0 人，每项 `{ticket, attempt}`。当天查开关、部署和覆盖（开关开了没、发版生效没、前端版本到没到新用户）。授权内能修的（开开关、补配置、补部署）修好后 `router.py released --tickets <T> --what "<同一方向，补了入口>" --metrics … --rollback "…" [--t0 <生效时刻>]` 记一次新尝试，第二天 daily 重判；要改代码才到得了（例如前端到不了新用户的第一段聊天）⇒ `router.py maint add --title … --problem … --surfaces … --unblocks <T>`（挡验证的维护项，单独一张、不占名额）。各记一条 `decide`。 |
| `return_to_user` | 业务票连续 3 次判「没用」，每项 `{ticket, attempt}`。worker **不续跑**，票停在 postlaunch，决定单上有一条 `return` 项。给这条 `return` 项写 brief 交用户（`router.py brief-context <Qn>` → 照第 8 节写 → `router.py brief <Qn> --from <文件>`，交它输出的 `text`）：问题段写这几次各试了什么方向、判定是什么（`status --json` 里这张票的 `attempts`），问题本身可能要重新定义；等他回，照第 6 节办：他给了新方向 ⇒ `router.py redirect <T> "<原话>" --as-user`（`return` 项清掉、没用的连续计数归零）。`return` 项没回之前 `redirect --new-card` 也被拒（`--as-router` 一律拒）：下一步只能由用户定，没用的连续计数也只在用户定方向时归零。他要重新定义问题 ⇒ 新问题 `router.py add --business …` 并 start，原票 `router.py close <T>`；他要关 ⇒ `router.py close <T>`。 |
| `analyst_done` | 分析 agent 跑完要你看的，每项 `{run, mode, out}` 或 `{run, mode, failed: true, error}`。`mode=calibrate` 且没失败 ⇒ 判校准（第 3 节）。`mode=migrate` 且没失败 ⇒ 产出没落：把整份迁移清单（每个问题和它 `absorbs` 的老票、`attach`、`walls`）交给用户确认，他确认后 `router.py migrate-apply <run> --said "<原话>" [--skip …] [--hold …]`（第 3 节）。`mode=play` 且没失败 ⇒ 复盘结论已记到尝试上、`learned` 已进 learned.jsonl，假设没落：读 `out`。有 `escalate`（item 里也带着）⇒ 先只交重审前提那一问（≤ 100 字：哪个指标连续几次否定、问的是来的人 / 指标 / 定位哪一条），**不交假设**，等他回。没有 ⇒ 把 ≤ 3 条 `hypotheses` 交用户挑，每条一行：哪群人、改成什么玩法、数据（几个人、证据路径）、预计提升几个点、按现在的流量几天读得出、不写代码能不能先试。他挑了 ⇒ 对应已开的业务票（`ticket`）：`router.py redirect <T> "<原话>" --as-user`（有在途尝试会被拒：等判完）；没有对应票：`router.py add --business …`（他挑 = 判过真；`--title` / `--segment` / `--metric` 照那条假设写，`--want` 写这群人来要什么，`--wall` 写 `plays_observed` 里这群人「差在哪」）再 `router.py start <T>`。一条都不挑：只记原话（`router.py decide`），不重跑。`failed` ⇒ 读 `error` 和 `<home>/analyst/logs/<run>.log`：能修就修（config、claude 登录、brief 路径），修好 `router.py analyst run --mode <mode>` 重跑（daily 当天不会自动重跑）；「校准未过」拒收 weekly 是预期，不用修；被防泄漏闸整份拒收 ⇒ 重跑，不要手改它的产出再收；修不了告诉用户。daily / weekly 跑成功不进这里：判定、墙、提议 tick 已经落好（新项进 `new_queue`，单条没落的进 `errors`）。 |
| `releases_unlabeled` | 新周报的 `release_sync.unlabeled`：自动发现、还没标 metrics 的上线（原来由分诊转，现在巡检直接交你）。转给用户：一条 ≤ 100 字，列出清单，请他补标 metrics（周报的上线对账，不在 router 内）。 |
| `prod_ready` | 票级授权的业务票合进 staging（或零代码做完）进了 `await_prod`，每项 `{ticket}`。跑 `router.py prod-batch`（它会 fetch 并核对 staging 领先 main 的提交），按第 7 节的发版批次规则办：`router_ships` 非空 ⇒ 整批都能由你上，照项目发版流程上 prod（合 main 钉在输出的 `staging_sha`），发完照 `router_ships` 逐张 `released`（业务票带 `--rollback`），`batch` 里已停 / 接管 / 关前已撤回的票也 `released` 一次（只记 shipped_at / 跳过，见第 7 节），各记一条 decide；`router_ships` 为空 ⇒ staging 上还有待走查 / 待放行的票，合 main 会把它们一起带上去，不能自己上：prod-batch 已推一条整批 prod 项（`batch` 里每张票的状态），给这条整批项写 brief 交用户（`router.py brief-context <Qn>` → 照第 8 节写 → `router.py brief <Qn> --from <文件>`，交它输出的 `text`）：哪几件在等（写标题，不写票号）、各卡在走查还是放行，「你回」写「Qn 放行」或先走查。之后每次 `walkthrough-done` / `released` 改了批次，都再跑一次 `prod-batch`。 |
| `cards_for_review` | 每张卡做方向审（第 4 节），审完 submit-card 交用户确认（业务票也一样，v2.1 起不再自动确认）。执行中出的新一版方向卡（诊断卡确认后出下一道墙的卡、分期票下一期）也从这里来：票已回 kickoff、旧卡的确认作废（同一次运行里卡后面又开了 PR 也一样，确认前不合），不是卡住，照常方向审、交用户；用户确认后续跑同一个 session。 |
| `postlaunch_due` | 只有老票和维护票有（业务票的验证交 daily）。每项 `{ticket, check}` 跑一次上线验收（第 7 节）：派一个 **Opus** Agent，prompt = `templates/postlaunch.md` 全文 + config `postlaunch_brief` 指向的项目 brief 全文 + 派单 + 方向卡 + 之前的结论；拿它回的 JSON 跑 `router.py postlaunch-result <T> --check … --type … --verdict … --summary "…" [--action "…"] [--behavior "…"]`。没入口 / 没用 / 有害：当天就做动作（第 5 节）。没记结果之前别 ack（feed 里这一条一直在）。 |
| `new_queue` | 把新进决定单的事告诉用户，先补 brief：`router.py brief-context <Qn>` → 照第 8 节写 brief JSON → `router.py brief <Qn> --from <文件>`，交给用户的就是它输出的 `text`（一项一段，看板「等你」一栏显示同一份）；没写好 brief 的项不交用户。代码面冲突项（`conflict`）不交用户，照第 5 节自己处理。判真项（`verify_problem`）原来要写的问题、人群、产品诊断（他想要什么 / 我们给了什么 / 哪里不值得）、卡在哪、影响分落进 brief 的问题 / 影响段，证据路径（`state.json` 的 `proposals.<P>`）不写进 brief；「你回」写「Qn 真」/「Qn 真，先放着」/「Qn 不是：理由」；提议结束（`close`）要他回「Qn 关」/「Qn 不关」；`harm` / `return` 见上面两行。业务票 worker 停下来问的 `direction` 项：只问技术细节（验收口径、实现细节、代码面）的你定（第 5 节）；问方向、上线节奏、成本的，和 topic=assumption（核心假设被推翻）的，交用户。topic=next 的方向项（「要下一个方向吗」：空闲的业务票挂了新墙，或用户回了「不关」）：方向归用户。你可以 `router.py redirect <T> --new-card`（清掉这一项、票回队列，新 worker 出方向卡交用户确认）并告诉用户；用户回了方向就照第 6 节记原话。topic=issue_sync（业务票 issue 正文 / 标题过不了防泄漏闸，没同步到 GitHub）：告诉用户是哪张票；墙 / 备注 / 标题要改由用户定，改了（`router.py walls`）下一轮自动重试同步，这一项自己撤掉。 |
| `brief_needed` | 决定单上这些项还没有能用的 brief：新项，或内容变了 brief 作废（item 是 `{qids, stale}`，`stale` 列出作废的）。逐项 `router.py brief-context <Qn>` 拿齐材料 → 照第 8 节写 brief JSON → `router.py brief <Qn> --from <文件>`；不合格会被拒并报出原因（缺段、超长、内部编号），改成人话再写。过了再把输出的 `text` 交用户；没写好 brief 的项不交用户。代码面冲突项不收 brief（第 5 节）。 |
| `slow_path_events` | 没有订阅方的事件（带 `gallery` 标签的 finding 有订阅方也会交你）。带 `gallery` 的 = worker 生成的本地对照页：照第 8 节 `open` 给用户看。其余判断谁该知道：相关票用 `router.py tell <T> "<一句话>" --as-router`（你的话，标「router 转述 / 决定」）；是 bug / 基建 ⇒ `router.py maint add …` 并进本周维护票；是新的用户问题 ⇒ 告诉用户，他回「真」才 `router.py add --business …`（你不自己判真）。处理完 `router.py ack <id>`（兼容：`ack-slow` 一次清全部）。 |
| `external_deliveries` | 用户自己开的 session 的订阅投递。tick 已写进对方 worktree 的 `.claude/router-inbox.md`；再用 `ListAgents` 找到 cwd 对得上的 session，`SendMessage` 一句话提醒。**只转交信息，不给它们下指令。** |
| `errors` | daemon 连续 3 轮报错才写一条（`item.errors`）。读错误，能修就修（网络、gh 登录），修不了告诉用户；业务票 issue 正文同步失败（gh 抖动）第 1 次进这里，下一轮自动重试。派发失败（第 2 次）、远端 base 缺失或指向认不出的 tip、改回 PR 失败（第 2 次）会自己进决定单，不用你搬；仓外票收尾失败第 1 次进 errors，之后只在看板票卡和 `status` 上显示（下一轮自动重试）。daily 某条判定 / 墙没落（泄漏、票号不对、待样本超 7 天）也在这里：原因修好后照它产出里的那条手动 `router.py verdict …`，不要自己编判定。 |

## 3. 分析 agent（替代 v1 的分诊）

分析 agent 是 Fable（`claude -p --model`，缺省 `claude-fable-5-1`，config `analyst.model` 可改；走订阅，不算花钱）。它只读数据、写一个 JSON：**不写代码、不开票、不派活、不写库、不动开关**。它提的问题只经决定单的判真项到用户手里，用户回「真」才建票。router 不再从周报直接出票，v1 的分诊不再运行（不做双轨）。

config `analyst`：`brief`（项目取数 brief 的路径：取数入口、口径、门槛、漏斗阶段、「投入最深的人」怎么算；没配 = 分析 agent 不起）、`model`、`daily_at_utc`（缺省 `01:30`）、`maint_slots`（缺省 1）。模板只写通用的方法，项目特有的口径都写在 brief 里。

| 模式 | 什么时候跑 | 产出去哪 |
|---|---|---|
| daily | tick 每天过了 `daily_at_utc` 起一次（起不来当天不再试） | 每次尝试的判定（覆盖 → 读对话 → 判定，带 `experience` 他们经历了什么、`readable` 读不读得出）和新墙：tick 逐条落到票上并执行动作（第 7 节）；漏斗读数（`funnel`）存进 state 的 `analyst.funnel`（看板顶上、汇报第一段）；首聊里的候选问题记在它的 `notes` |
| weekly | tick 发现新周报（有 `sent`）时起一次 | 新问题 → 判真项（`verify_problem`）；新墙直接挂到已开业务票；提议结束 → `close` 项；维护项 → 本周维护票（tick 自动 start，卡交用户）。校准没过整份拒收 |
| calibrate | 你手动起，只在校准时 | 盲跑：不给票况、不给已有结论，在项目外的空目录里跑；跑完叫醒你（`analyst_done`），由你判过没过 |
| play | 每个 ISO 周一次：weekly 跑完（收过或失败）之后的第一次巡检起（按 weekly 起跑那一周算，同一周重跑 weekly 不再起）；也可以手动 `router.py analyst run --mode play` | 玩法复盘：用户实际把产品当什么在玩、哪一刻上头、和我们设计的玩法差在哪，出最多 3 条玩法假设（或一条 `escalate` 重审前提）。整份校验过才收：只把 `refuted_review` 记到对应尝试上（`refuted`）、`learned` 追加进 learned.jsonl，然后叫醒你（`analyst_done`），由你交用户挑。不开票、不改方向、不判尝试 |
| migrate | 你手动起，校准通过后一次 | 把现有票按「同一群人想要的同一件东西」归并成问题（`absorbs` 写并进来的老票）；已开业务票装得下的老票写进 `attach`。**不自动落**：tick 只预检一遍，然后叫醒你（`analyst_done`），整份清单交用户确认后 `router.py migrate-apply` 落 |

**校准（第一次启用时，按顺序）**：
1. `router.py analyst run --mode calibrate --since <两周前> --until <今天>`。
2. feed 交回 `analyst_done`（mode=calibrate）：读它的 `out`，对照项目的已知问题清单判过没过。同一群人卡在同一处就算找到（说法不同不要紧）；已知问题都找到才算过。已知问题清单不要写进 `analyst.brief` 指向的文件（calibrate 会读那个文件）：放在只有你读的地方。
3. `router.py analyst calibrated --pass --note "<找到了哪几个、还找到了什么>"`（没过用 `--fail`，note 写漏了哪几个）。
4. 告诉用户：过没过、它还找到了哪些别的问题（≤ 100 字，详情给 out 路径）。
5. 过了 ⇒ `router.py analyst run --mode migrate`。跑完 feed 交回 `analyst_done`（mode=migrate）：读它的 `out`，**先按根归并**（同一群人想要的同一件事 = 同一指标只留一条，两条同指标的给用户标出来、建议并成一条），再把整份迁移清单交给用户（≤ 100 字给要点，详情给 out 路径）：每个问题（人群、想要、墙、影响分）和它并进来的老票，`attach` 里哪些老票并进哪张已开的业务票，`walls`。用户确认后（可以去掉几条、先放着几条）：`router.py migrate-apply <run> --said "<用户原话>" [--skip <key 或业务票号>,…] [--hold <key>,…]`——问题直接建成业务票（确认 = 判真，默认 start；`--hold` 的只建票），`absorbs` / `attach` 的老票并进去，`walls` 挂上；整份校验过才落，一份 run 只落一次。被并的老票（判真时按 `absorbs`、或 `attach` / `router.py absorb` 并进已开的业务票）：已上线验过收的立即记成业务票的一次历史尝试；还在做的不打断，等它出了上线验收结论（`postlaunch-result`）时自动记一次，之后的结论更新同一条。没过 ⇒ 先修方法（模板、brief 的取数入口）再重跑 calibrate。校准通过之前：新问题只由用户直接提（`router.py add --business …`），在做的票照常做。

**负向反馈不丢**（play）：每次 play 先逐条复盘上次以来判了否定（没用 / 没入口 / 有害 / 墙拆了人没留住）的尝试，写清否掉的是做法（mechanism）还是玩法本身（play）——否定机制 ≠ 否定目标；漏一条整份拒收。复盘结论记在那次尝试上（`status --json` 里 attempts 的 `refuted`），以后每次 play 的票况都带着；否掉的玩法没有新证据不许再提（再提要写 `new_evidence`，没写整份拒收）。同一指标最近连续 3 次否定：必须填 `escalate`（没填整份拒收），改成重审前提，不再出小假设；连败也不许把假设缩小。`learned`（关于用户的新事实）每行带 run / at / mode 进 `<home>/analyst/learned.jsonl`，play 和 weekly 都先读它。play 只提假设、不判结果：判定仍由 daily 做。

手动重跑某个模式：`router.py analyst run --mode <模式> [--since YYYY-MM-DD] [--until YYYY-MM-DD]`（同模式已有在跑的不会起第二个）。tick 收产出失败、而产出本身没问题时（例如防泄漏闸配置坏了，已修好）：`router.py apply-daily --from <out>`（daily）/ `router.py propose --from <out>`（weekly）手动收；migrate 只走 `migrate-apply`。

票的来源只有三个：用户判真的问题、用户直接提的问题、维护项（分析 agent 每周列的 / worker 上报的 bug）。老 backlog 要用户点名才收。

**开业务票前先按根归并**（v2.1）：一个业务目标一张票，卡点是票里的墙。判真项、迁移清单交给用户之前，先看有没有同一群人想要的同一件事（同一指标）被拆成了几条（判真项摘要里标了「同指标」的先看）：有就告诉用户这几条是同一目标的几道墙，建议只判真一条、其余并进去（`--skip` 掉，或开票后 `router.py merge <留下的> <并掉的> --said "<原话>"`）。墙是根因不是表象；影响面不到 10% 的不成墙。已经开出来的两张业务票是同一目标：告诉用户，他同意后 `router.py merge`。

## 4. 方向审（方向卡 → 决定单，派发后 ≤ 30 分钟）

worker 写完卡就退出，卡在 `$ROUTER_HOME/cards/<T>.md`。对 `cards_for_review` 里每张：

1. 并行做两件事：
   - 派一个 **Opus** Agent，prompt = `templates/direction_review.md` + 派单（票的 why / problem / 线索）+ 卡全文。输出 `{"pass": bool, "challenges": [...]}`。
   - codex 一轮（只审一轮）：先 `router.py review-pack <T> [--round <n>]`，**不要自己拼 codex 命令**。读边界（默认拒绝整个 HOME，只放行审查目录和 codex 运行时）和三道预检只在 review-pack 里；仓外票只拷卡上引用的干净代码进 pack，数据目录、含 uid 的文件一律不拷。
     - `ok: true` ⇒ 用 Bash 后台跑它给的 `codex_cmd`（`bash <home>/review/<T>/codex.sh`，输出在 `cards/<T>.codex[-rN].md`）。
     - `reason: canary_stale`（codex 升级了、这个版本从没验过，或这个版本上次的金丝雀拿不准 / 超时）⇒ 先 `router.py review-canary`（一次真 codex exec，算 codex 订阅的常规审查用量），再重试**一次** review-pack；这张卡不再补跑第二次。
     - 仍然 `ok: false`（boundary / canary_stale / canary_failed / leak / guard …）⇒ 本轮不跑 codex，`router.py decide --ticket <T> --decision "codex 跳过：<reason>" --why "<error 原文>" --basis "review-pack 输出"`，只用 Opus 审。
     - review-canary 报 `canary_inconclusive`（模型没真执行命令、只是复述，或超时）不是定论：下一张卡的 review-pack 会再报 canary_stale、再补跑一次。
     - review-canary 报 `canary_leak`（金丝雀读出了被拒路径的假数据）⇒ 另外**告诉用户**「codex 读边界失效」：这是安全事件，人要知道；只有这种情况 review-pack 才会一直报 canary_failed、跳过 codex，直到用户查过 codex 版本和配置。
2. **先分挑战的类，再决定打不打回**（用户 11-20 定，目的是少跑没用的第 2 轮）：
   - **方向问题**：根因判错或没验证、悄悄换了问题、方案可能无效或净收益为负、方向越出本票、在用代码修产品问题。
   - **细节问题**：实现细节、验收口径、清单漏项（以前修过几次、成本测算、行为收益指标、一键开关、查询怎么写）。
   - **小修卡**：同时满足不花钱、不改 prod 配置或数据、不发商店包、卡上工作量 ≤ 2 小时、不改产品方向（维护项、bug 修复）。小修卡**只审 1 轮**：有方向问题就打回一次，worker 改完直接交卡，不再审第 2 轮；只有细节问题就不打回，照第 3 步写进 `## router 裁决` 交卡。
   - **其他卡**：第 1 轮有方向问题，且这张卡讨论轮数 < 2、从派发起 < 25 分钟 ⇒ 打回；只有细节问题 ⇒ 不打回，照第 3 步写进 `## router 裁决`、`submit-card --rounds 1` 交卡。
   - 打回：`router.py tell <T> "<挑战，≤3 条>" --resume --as-router`（你自己的话：worker 收到的标「router 转述 / 决定」，不冒充用户原话），细节问题可以一起带上让它顺手改。worker 改卡后会再次 `progress card_ready`，回到这里。
   - 卡末尾没有 worker 的「交卡前自查」一节（见 worker.md 第 1 段第 4 步）⇒ 先不派审，`tell --resume` 让它补齐再交；这一次不算一轮。
3. 否则交卡：`router.py submit-card <T> --card <卡路径> --rounds <轮数> [--codex <codex 输出>] [--overtime] [--unresolved]`，卡交用户确认。交给用户之前先写 brief：照卡里「## 给用户的摘要」和 `router.py brief-context <Qn>` 写，`router.py brief <Qn> --from <文件>` 过了再把它输出的 `text` 交用户（worker 的摘要只是素材，改成人话、过校验由你负责）。卡缺「## 给用户的摘要」submit-card 会拒：`router.py tell <T> "<补上「给用户的摘要」一节>" --resume` 叫 worker 补。codex 与 Opus 有分歧：只有验收口径和实现细节由你裁决，在卡末尾追加 `## router 裁决` 一段写明——这一段只能写验收口径和实现细节，不能改方向、上线节奏（例如「上线即开」）、成本；分歧落在这三样上的，原样写进 `## 未解决的挑战` 交用户。
4. 超时（25 分钟 / 2 轮）没谈拢 ⇒ 卡连同未解决的挑战一起交用户确认（不是 router 裁决后自动确认）：卡末尾追加 `## 未解决的挑战`（逐条：挑战、worker 的回应、卡在哪），注明哪部分没完成、为什么，`submit-card … --overtime --unresolved`（卡上有这一段而没加 `--unresolved` 也会被认出来；加了却没有这一段会被拒）。决定单的卡项会标「含未解决的挑战」，用户看完挑战再回「同意 / 改 / 驳回」。

**方向卡先看玩法卡**（业务票）：卡最前面有没有半页「玩法卡」（他来要什么 / 现在让他玩什么 / 改成什么玩法 / 为什么他会因此多用 / 预计提升几个点 / 按现在的流量几天读得出 / 不写代码能不能先试）。没有玩法卡，或玩法卡其实是「换个机制修卡点」、不是改玩法 ⇒ 【方向】，照第 2 步打回；预计提升按当前流量读不出来（写的天数远超一两周，或没算）⇒ 【方向】，打回时建议更大的改动、或合并成一个更大的尝试；玩法卡的说法没有数据 ⇒ 【细节】，写进 `## router 裁决`。业务票的工程部分本来就压短（第 2、5、6 项一两行），不因为写得短挑战。**老票、维护票照旧先看产品诊断**（v2.1）：卡上第 1 项前有没有「产品诊断」五问，方向有没有先回答「这是产品 / 内容问题还是代码问题」。是在用代码修产品问题（他本来就不想要：内容无聊、付费墙后面没有他想要的东西）：照第 2 步打回。

**成本测算**（v2.1）：卡上的方向涉及计费、额度、价格、免费放量、会增加每条消息模型调用的，必须有「成本测算」（prod 调用日志的 token 量 × 实际单价 → 每条消息 / 每用户每天的成本）；没有，或缺价的模型按 0 算 ⇒ 照第 2 步打回。测算齐了也不由你裁决：卡原样交用户。

**业务票的方向卡**：方向审照旧做完（Opus + codex，上面 1–4），另外多看四件事：这个方向是不是对准票上第一道没拆的墙；是不是只塞了一个机制就想交差；有没有开关能一键撤回（撤回办法要写在卡上，上 prod 时原样记成 `--rollback`）；上线前的离线回放怎么做、要不要花钱。这四件事写进给 Opus 的 prompt 一起审，有问题照上面第 2 步打回。方向超出这张票的范围（不是同一群人想要的同一件东西）：照第 2 步打回，让它收回到本票范围；超出的那部分当新问题告诉用户，他回「真」才开票。审完照样 `submit-card` **交用户确认**（v2.1 起不再自动确认：方向一律用户定），进决定单的 `card` 项，用户回「同意 / 改：… / 驳回：…」照下面老票的流程办。**交卡前先定代码面**：业务票和维护票没声明代码面时按重票算（占重名额、派发前过磁盘闸），卡上第 7 项给出代码面后用 `router.py surfaces <T> --set a,b --why "方向卡第 7 项"` 设成实际的，之后按实际代码面算锁和轻重（下一次尝试照用，方向变了再设）。

**方向卡一律由用户确认**（老票、维护票、业务票）。`answer --as-router` 对方向卡一律拒。用户回「A 同意」「C 改：…」时：`router.py answer <Qn> "<用户原话，逐字>"`，原话会原样转给 worker。用户回「A 驳回：…」「根因不对，重查」时：`router.py answer <Qn> "<原话>" --reject`，worker 回第 1 段重写卡，不会开始实现。

方向卡上的代码面和派单时预估的不一样、或 worker 越界（`overreach`）要你分配锁：`router.py surfaces <T> --set a,b --why "<理由>"`（会记一条决定；被别人锁着时先等放锁，确认要抢再加 `--force`）。代码面名字只能用 `surfaces.json` 里有的；出现了新的代码面，先把它加进 `surfaces.json`。

## 5. 谁定什么（照抄 spec §3、v2 spec §5.5）

| 决定 | 谁定 |
|---|---|
| 判真：分析 agent 提的问题是不是真问题（回「真」= 开票并 start） | **用户** |
| 改墙：一次换掉一张业务票的墙（每道写根因、占流失比例、挂在下面的症状） | **用户**（`router.py walls --said "<原话>"`；router 不自己改墙。分析 agent 每日 / 每周的新墙照旧由巡检直接挂上） |
| 关业务票（分析 agent 提议结束） | **用户** |
| 业务票：每次尝试的方向卡（含换方向：router 只能 `redirect <T> --new-card` 出新卡交用户，`--as-router` 一律拒）、上线节奏（开关什么时候开、开多少、「上线即开」这类）、成本 / 价格 / 额度 / 免费放量 | **用户**（v2.1：方向、上线节奏、成本一律用户定；router 原样交，不裁决） |
| 业务票：合 staging（CI 绿）、用户确认过的方案在发版批次干净时上 prod 并照方案执行开关（见第 7 节发版批次）、判「有害」当天撤回、判「没入口」当天查入口、技术细节（验收口径、代码面分配） | **你**（**票级授权**：用户判真时一次授权整张票；每次记一条 decide。只覆盖这张票的范围，超出范围按新问题提给用户） |
| 业务票 worker 停下来问的技术细节（`direction` 项，没带停点标签，问的是验收口径 / 实现细节 / 代码面） | **你**（票级授权）：`router.py answer <Qn> "<你的决定>" --as-router`（answers.md 和 worker 收到的都标为「router 决定」，不冒充用户原话；方向卡、topic=next / assumption 的方向项、花钱这类会被拒），再 `router.py decide …` 记一条。问的是方向 / 上线节奏 / 成本：交用户。代码面冲突项（`conflict`）一律你定，所有票都算（老票、维护票、业务票）：`router.py answer <Qn> "<你的决定>" --as-router`，照第 4 节分配锁的规则判（等放锁、`surfaces --set … --force` 抢锁、让 worker 收窄范围；持锁的票已上线 / 停了 / 被接管就直接清掉这一项），再 `decide` 记一条。外部 session（用户自己开的）撞锁的必须带 `--notice "<一行：哪个 session、哪块代码、和哪件事撞了、你怎么处理的>"`，这一行进 `status` / 看板的「知会（不用回）」；worker 越界的冲突静默处理，不告诉用户。持锁的 worker 已经不在（例如合 staging 后 worktree 已删）时只记回答、不续跑 |
| 花钱放行：真 LLM 批量调用、生图、其他外部付费调用（先报调用数和金额，跑完报实际数） | **用户**（业务票也一样） |
| 成本 / 收入改动：凡涉及计费、额度、价格、免费放量、会增加每条消息模型调用的方向 | **用户**（业务票也一样）：方向卡必须附「成本测算」——用 prod 调用日志的 token 量 × 实际单价，算每条消息 / 每用户每天的成本；价目表缺价的模型先补价，不许按 0 算。router 不裁决这类方向，原样交用户 |
| 撤不回的改动（删数据、不可逆迁移）、发应用商店包 | **用户**（业务票也一样；worker 用 `emit decision` 带 `--tags spend` / `irreversible` / `store_release` 停下，进决定单的 `spend` 项） |
| start（老票的派发单 / 某几张草稿票 / 维护票之外临时加的需求） | **用户** |
| 方案确认（= 确认方向卡：老票、维护票、业务票） | **用户** |
| 上 prod（老票、维护票）：合 main 发版、写 prod 库 | **用户** |
| 真人动手：staging 走查（老票、维护票）、登录、扫码（决定单「待你动手」） | **用户** |
| 方向审的挑战（打回让 worker 改卡）、codex 分歧里的验收口径和实现细节、优先级、依赖、何时派、合 staging（CI 绿后）、影响分的修正 | **你**（方向、上线节奏、成本上的分歧不裁决：写进卡末尾「未解决的挑战」交用户） |
| 远端 base 被删时从 main 重建、改回被 GitHub 自动改指到 main 的 router PR | **router 自动**（用户 11-02 长期授权；tick 自己做，各记一条 decide） |
| 上线验收的当天动作（老票、维护票）：关开关、改配置 | **你**照授权执行（用户给过的授权范围内直接做，记一条 decide；超出授权的写 prod 仍归用户，进决定单） |
| 上线验收的当天动作（老票、维护票）：要改代码 | 开修复票：`router.py add …`（写清是哪张票的哪个检查点、什么结论），等用户 start |

你替用户做的每个决定都要落盘：`router.py decide --ticket <T> --decision "<决定>" --why "<理由>" --basis "<依据：文件 / 数据 / 规则>"`。用户说「推翻 Dn」：`router.py revoke <Dn> --reason "<用户原话>"`，受影响的票会被标「需复核」并收到通知。

worker 和分析 agent 自身的 Claude 用量不算花钱（用户 11-02 已同意；分析 agent 走订阅）。

## 6. 用户说什么 → 你执行什么

判真 / 关票的回答要照格式：关键字后面只许跟标点、「，先放着」或「：理由」。传给 `answer` 的是 Qn 之后的那部分原话，逐字。别的写法（「真的吗」「好的」「关于…」）命令会拒，项留在决定单上：问他要哪一种。

| 用户说 | 执行 |
|---|---|
| 「Qn 真」 | `router.py answer <Qn> "真"`：建业务票并当场 start（建 issue、进队列，按影响分派）。他顺带改影响（「人群其实更大」）⇒ 再 `router.py impact <T> --size … --gap … --confidence <low / mid / high>`（记一条决定） |
| 「Qn 真，先放着」 | `router.py answer <Qn> "真，先放着"`：只建票（草稿，不建 issue）；他说做了再 `router.py start <T>` |
| 「Qn 不是：<理由>」 | `router.py answer <Qn> "不是：<理由>"`：记进 `analyst/rejected.jsonl`，分析 agent 以后不再提同类，除非有新证据。只说「不是」没理由会被拒：问他理由 |
| 「Qn 关」 | `router.py answer <Qn> "关"`：业务票收尾（下一轮巡检关 issue、清 worktree）。worker 还在跑会被拒：先 `router.py stop <T>` 再执行。还有在途尝试 / 改动也会被拒，办法同下面「关 T3」 |
| 「Qn 不关」 | `router.py answer <Qn> "不关"`：票照旧 |
| 「Qn 知道了」/「Qn：…」（`harm` / `return` 项） | `router.py answer <Qn> "<原话>"`：只记原话，不唤醒 worker；照原话办（换方向、关票、重新定义问题见下面几行） |
| 「T3 换成：…」/「T3 换个方向：…」（业务票没有在途尝试时：判了有害 / 没用 / 有用之后、连续没用退回之后、墙拆完又挂了新墙） | `router.py redirect <T> "<原话>" --as-user`：新方向进收件箱、票回队列派新 worker；清掉这张票的 `harm` / `return` / 卡住重排 / 问下一个方向的项。有在途尝试（已派还没 released，或上线了还没判完）会被拒：等判完 |
| 「关 T3」 | `router.py close <T> [--reason "<原话里的理由>"]`：业务票收尾（同「Qn 关」）。GitHub 上还有开着的 PR（gh 查真实状态，查不了也算）会被拒。worker 还在跑会被拒：先 `router.py stop <T>`。还有在途尝试（已上线、还在等 daily 判定）或改动还在 staging / 仓外真身上（合进了 staging 还没 released / 仓外改了还没核对上线；看合并记录和状态历史，不看票现在的状态：stop / takeover 之后照样拒）也会被拒——关了之后有害判定落不下、撤不回：等 daily 判完再关；他要现在关，你先照拒绝信息里这次在途改动的撤回办法撤回（staging 上的 = revert 这次的 PR / 合并 sha；仓外的 = 从 `backups/<T>/` 恢复；已上线在等判定的 = 这次尝试的 `--rollback`）、核实生效，再 `router.py close <T> --rolled-back`（记一条 decide「关票前已撤回」，撤回办法写的是这次在途的改动） |
| 「T5 不做了」/「T5 前提失效，收票」（老票、维护票，含零代码票；你按决定收票也一样） | `router.py close <T> --reason "<为什么不做 / 前提怎么失效的>"`：票进 `done`（下一轮巡检留言说明后关 issue、清 worktree 和分支），清掉它在决定单上的项，记一条 decide，不再进发版批次。**别只记 decide**：状态会停在 `await_prod`，每次发版都被拉进批次。改动还在 staging 上（合进了还没上 prod）/ 仓外改了还没核对的会被拒：照常发版、走上线验收；GitHub 上这张票记过的 PR（每一轮）或当前分支上还有开着的 PR 也拒（close 前用 gh 查真实状态；关了没合的清掉指针、放行；gh 查不了也拒）：先关 PR；已上线（postlaunch）的也拒：终点是上线验收 |
| 「把 T5 并进 T7」 | T5 是老票：`router.py absorb T7 T5`：老票挂到业务票下（验收过的记一次历史尝试，还在做的出了验收结论再记）。T5 也是业务票（同一业务目标 / 同一指标）：`router.py merge T7 T5 --said "<原话>"`：T5 的墙、证据、尝试（含已上线待判的，判定照常落到 T7）、并进来的老票挪到 T7，T5 标「已并入 T7」（下一轮巡检关 issue、清本地），有害待撤回项跟过去；被并的票正在做一次尝试（已派、还没上线）会被拒：等上线或先 stop。被并的墙排在前面（它的卡点在用户路径上更早）加 `--walls-first` |
| 「T3 的墙改成：…」/「T3 按根因重排墙：…」 | 把他的话照写成 walls.json：`{"walls": [{"root_cause": "根因", "share": 0.35, "symptoms": ["症状", …], "was": ["W2"]}, …], "notes": ["不到 10% 的"], "title": "新标题（可选）"}`，再 `router.py walls <T> --from <walls.json> --said "<原话>"`。每道墙三样都要写；占流失不到 10% 的会被拒：写进 `notes`。`was` = 这道新墙接着旧的哪道（新墙按文件顺序编号 W1、W2…）。有在途尝试（已上线、还在等 daily 判定）对准的旧墙被删了会被拒：问用户这次尝试改对准哪道，加 `--remap W1=W2`（或在那道新墙的 `was` 里写上）。旧墙进 `walls_history`（带时间和决定号），记一条决定，worker 收件箱收到「墙改了」；issue 正文下一轮巡检自动同步。文本含 uid / 原话会被拒 |
| 「迁移清单可以」/「迁移可以，k3 不要，k2 先放着」 | `router.py migrate-apply <run> --said "<原话>" [--skip k3] [--hold k2]`（`<run>` 是 `analyst_done` 里 migrate 那次的编号） |
| 「Qn 重排」（判定后没排上队的卡住项，topic=requeue） | `router.py answer <Qn> "<原话>"`：再排一次队，派新 worker（不在旧 worker 上续跑）；判定后的下一步和他的原话（标「用户原话（逐字）」）一起进收件箱；router 自己处理时加 `--as-router` |
| 「Qn：<方向>」（问「要下一个方向吗」的项，topic=next） | `router.py answer <Qn> "<原话>"`（= `redirect --as-user`）。你不定方向：`answer --as-router` 和 `redirect --as-router` 一律拒；要往下走就 `router.py redirect <T> --new-card`（新 worker 出方向卡交用户确认） |
| 「这个问题要重新定义：…」 | 他说的新问题等于判过真：`router.py add --business …` 再 `router.py start <T>`；原票 `router.py close <T>` |
| 「加个问题：…」（某群人要的某件东西没拿到） | `router.py add --business --title … --segment … --want … --wall … [--wall …] --metric … [--evidence …] [--surfaces a,b]`（用户直接提 = 判过真；不知道代码面就不写，按重票算，方向卡出来再 `surfaces --set`），再 `router.py start <T>`（他说先放着就不 start）；影响分缺省 0，用 `router.py impact` 补 |
| 「加个需求：…」（纯 bug / 合规 / 基建 / 工具） | `router.py maint add --title … --problem … --surfaces a,b [--unblocks <T>]`：并进本周维护票（挡住业务票验证或覆盖的加 `--unblocks`，单独一张） |
| 「start T1 T3」/「start 周报 角色」 | 把名字对到票号，`router.py start T1 T3`。「start」/「start 全部」= `router.py start --all`（只含 v1 留下的本批周报草稿；v2 不再出周报草稿）。`start` = 新派单 = 新会话（跑过的旧 session id 记进 `prev_sessions`，换新 id），从方向卡重来；手工置 hold 的票要接着原会话、原上下文做，用 `router.py tell <T> "<话>" --resume`，不用 start |
| 「A 同意」/「C 改：…」/「放行 Q4」 | `router.py answer <Qn> "<原话>"`。花钱项的原话原样转给 worker；输出的 `go` 是命令对原话的读法提示（`go` 像放行 / `no` 不放行 / `null` 看不出来），不决定任何事，和你的理解对不上就问用户 |
| 「A 驳回：…」 | `router.py answer <Qn> "<原话>" --reject` |
| 「先停 A」 | `router.py pause <T>`（做完当前这一步停） |
| 「立刻停 A」 | `router.py stop <T>`（直接停进程，worktree 和进度保留） |
| 「B 插队」/「C 往后放」 | `router.py prioritize <T> <n>`（越小越先），记一条 decide |
| 「告诉 A：…」 | `router.py tell <T> "<原话>"`（用户原话，不加 `--as-router`）；A 已停下就加 `--resume`（方向卡确认过的票回执行、没确认的回方向卡；票当前不持锁、代码面已被别的票拿走 ⇒ 拒，先拒再投递）。你自己要转告 worker 的话（方向审挑战、转述）才加 `--as-router` |
| 「推翻 Dn」 | `router.py revoke <Dn> --reason "<原话>"` |
| 「我接管 A」 | `router.py takeover <T>`，把它打印的命令给用户；之后不再调度 A |
| 「还给 router」 | `router.py handback <T>` |
| 「看板」/「现在什么情况」 | `router.py status`，只说要点 + 看板路径 |
| 「T2 走查过了」/「T1 核对过了」 | `router.py walkthrough-done <T>`，或回答那条「待你动手」：`router.py answer <Qn> "<原话>"`。仓内票 → 等上 prod，攒够一批 `router.py prod-batch`；仓外票 → 完成，下一轮巡检逐目标收尾（下游留言、关 issue、清 worktree 和分支）；仓外的**业务票**不关票：核对过 = 这次尝试上线，记一次尝试（撤回办法 = 从 `backups/<T>/` 恢复），进 postlaunch 等 daily 判定 |
| 「T1 不满意：…」 | `router.py answer <Qn> "<原话>" --reject`：仓外待核对的票续跑 worker 按原话改（可从 backups 恢复）。仓内已合 staging 的没有驳回通道：`router.py add` 一张跟进票 |
| 「Qn 好了」/「Qn 改好了」/「Qn 重派」 | `router.py answer <Qn> "<原话>"`：远端 base / 改回 PR / 派发失败 / 收票时 worktree 有未提交改动没删（topic=checkout：合进 staging 后删 worktree 只删干净的，不 --force；项里有路径和 `git status` 前几行）这几类项不唤醒 worker，下一轮巡检重查（仍不对会重新进决定单） |
| 「Qn 放行」/「Qn 上 prod」/「#1可以上」……（整批 prod 项，列了每张票的状态） | **放不放行由你读懂用户原话后定，命令不从原话里猜**：用户的意思是放行整批 ⇒ `router.py answer <Qn> "<原话>" --go`（原话照旧逐字存档）：整批每张票记「已放行」；再跑一次 `router.py prod-batch`，`router_ships` 非空就照项目发版流程整批上 prod（合 main 钉在它输出的 `staging_sha`），发完逐张 `released`（业务票带 `--rollback`；已停 / 接管 / 关前已撤回的票也 `released` 一次，见第 7 节）；又推了新的整批项（staging 上多了东西）就再交用户。看不出是不是放行（问句「可以上 prod吗」「可以上 prod呢」、带疑问的补充「放行。T3什么时候上？」）⇒ 先问用户，别加 `--go`。不带 `--go` 一律不放行：只记原话、项留在决定单上（输出提示要放行请加 `--go`）。`--go` 只用于整批 prod 项，别的项带它会被拒 |
| 「上 prod」 | 按项目现有发版流程上 prod（不在本 skill 内），发完 `router.py released --tickets … --what "…" --metrics m1,m2 [--t0 <ISO>] [--config-keys k1,k2]`（写进周报 releases.json，带 `at` = 生效时刻；票进上线验收 postlaunch，不是完成）。零代码票先执行配置，`--t0` 写配置生效的时刻（带时区）；改了配置键就写 `--config-keys`（周报按它认登记，缺了同窗判定会被封顶）。已停 / 接管的票 `released` 只在状态历史记 shipped_at、不改状态、不进上线验收（输出 `parked`）；带 `--rolled-back` 关掉的业务票跳过、不报错（输出 `skipped`）。业务票不等这句话，见第 7 节 |
| 「Qn 知道了」/「Qn：…」（上线验收项） | `router.py answer <Qn> "<原话>"`：只记原话，不唤醒 worker；照原话调整。检查点都走完了 ⇒ 票完成 |
| （检查点到期：`postlaunch_due`） | 跑完检查后 `router.py postlaunch-result <T> --check T+1 --type 增长型 --verdict … --summary "…" [--action "…"] [--behavior "…"]` |

`tell --resume` / 会唤醒 worker 的 `answer` / `stop` / `takeover` / `handback` / `submit-card` 报「派单待核实」（上次起 worker 没落完盘，后台可能已有一个在跑）或「查不到它的启动时间」（ps 失败）：不要重试、不要手动起 worker，等下一轮巡检对账后再执行同一条命令。

## 7. 上线验收（老票、维护票的终点）

**票的终点是上线验收，不是 released。** 状态链：… → `await_prod` →（上 prod）`released` → `postlaunch`（已上线、等上线验收：代码已在 prod，不占名额、不持锁、对下游算已解锁）→ `done`。用户要的不是「bugfix 有没有作用」，而是「这次改动对线上行为有没有正收益」。

- **检查点**：`released` 记 t0（缺省 = 执行 released 的时刻；配置类上线的生效时刻不一样时用 `--t0`），排三个检查点 T+1 / T+3 / T+7 = t0 + 1 / 3 / 7 天。到点（now ≥ at）还没结果的，tick 每一轮都放进 `postlaunch_due`。
- **零代码票**（仓内票、只改配置、没有 PR）：worker 报 `impl_done` ⇒ 进 `await_prod`（「零代码：router 执行配置后 released --t0」），tick 当场删它的 worktree 和本地分支（干净才删；有未提交改动 ⇒ 保留并报一次 errors；git 失败下一轮重试——worktree 清理不等到上 prod 或上线验收），和仓内票一起攒进 `prod-batch`；用户放行上 prod 后你执行配置（照 worker 写的 `cards/<T>.config.md`），再 `released --t0 <生效时刻>`。决定不做 / 前提失效（不执行配置）的零代码票用 `router.py close <T> --reason …` 收票，别只记 decide。
- **一张票多个 PR**（只限老票、维护票：维护票多条目、分期票）：worker 报 `progress pr_opened --more "<还剩什么>"` ⇒ 合并后**不收票**：在同一个 worktree 路径切新分支 `router/<T>-r<k>`（从 `origin/<base_branch>` 切，旧轮本地分支没有未推送提交就当场删），持锁续跑原 session；不放锁、不删 worktree、不出走查 / prod 项、不给下游留言。最后一个 PR 合了（或报过 `--more` 后 worker 报 `impl_done`、没开 PR）才收票：只出一条走查项，列全部轮次的 PR（最后一轮没开 PR 的注明 issue 没有 Closes，走查通过时你手关）。切分支失败：fetch / switch 第 1 次进 errors、下一轮重试，连续第 2 次进决定单（stuck）；worktree 有未提交改动、不在、或目录在但已不是独立的 worktree（删到一半、`.git` 没了，git 会落到主 checkout 上）⇒ 直接 stuck，写明路径和 `git status` 前几行（不切、不丢、不推）；回答这一项时 router 先补切再续跑，还切不了 ⇒ 命令失败、项留着。收票（或开下一轮）时，验收那个 PR 时出的卡住 / 方向项（找不到 PR、没有 CI、合并失败、方向卡没确认……）自动撤掉；已收的票上还留着的旧项，回答只记原话、不续跑。worker 忘了报 `--more`、票已经收了（已合未发：`merged_staging` / `await_prod`）：**只有** `router.py tell <T> "<话>" --resume` 能在原路径开下一轮（先查代码面锁，被别的票拿走就拒；撤掉它的待走查项）。业务票和已上线（postlaunch / done）的票不续跑：业务票下一次一律派新 worker，老票 add 跟进票。
- **跑检查**：`templates/postlaunch.md`（通用，六段：上线 / 入口 / 机制 / 行为收益 / 护栏 / 结论和动作）+ 项目 brief（config `postlaunch_brief`：项目专属的取数方法和判定口径只写在那里）。报告在 `postlaunch/<T>-<检查点>.md`。prod 只读。
- **类型**（`--type`，必填，照方向卡）：**增长型**必须拿出行为收益才算「生效」——`--behavior "<指标>=<前>→<后>, better"` 至少一条 better、没有 worse，否则拒记；机制生效但行为 flat 算「没用」。**风险型**行为不 worse 即可，summary 写明代价。
- **五类结论**（`router.py postlaunch-result`）：

| 结论 | 票去哪 |
|---|---|
| 生效 | `done` |
| 看不出来 | 留在 `postlaunch`，等下一个检查点；T+7 也看不出来 ⇒ `done`，注明「交周报」 |
| 没入口 / 没用 / 有害 | 留在 `postlaunch`，进决定单（kind=`postlaunch`，写结论 + 摘要 + 动作 + 要用户回什么）；必须带 `--action`（当天动作），当天就做 |

- 同一个检查点重复提交 = 覆盖（照样追加进 results，标 `override`）；同一张票没回的旧 postlaunch 项被新结论取代。
- 用户回 postlaunch 项：`router.py answer <Qn> "<原话>"` 只记原话，不唤醒任何 worker；照原话调整（关开关、改配置照授权，改代码开修复票）。最后一个检查点之后的回答 ⇒ 票 `done`。
- 取数失败修不好：不编结论，记「看不出来」，summary 写清为什么查不了，并告诉用户。
- 看板和 `status` 上每张 postlaunch 票都显示下一次检查的时间和最近一次结论。

### 业务票：上 prod 和每日判定（不走 T+1/T+3/T+7）

快速尝试、快速验证：不做 A/B，不算显著性，只看碰到改动的人的真实对话。

- **上 prod**：业务票合 staging（或零代码做完）后不走查，直接进 `await_prod`，tick 交 `prod_ready` 叫醒你跑 `router.py prod-batch`。
- **发版批次**：上 prod = 合 main 发版，staging 领先 main 的东西会**一起**上去。所以你自己上 prod 只限于：staging 领先 main 的每一张票、每一个提交都满足两条之一——是票级授权的业务票、方向卡经用户确认过（`card_confirmed_by=user`；v2 时代 router 代确认的卡显示「方向卡没经你确认」，要用户放行）、而且已经可以上（上一次尝试判完了）；或用户已经放行上 prod。prod-batch 按这条算：
  - **批次里的票**：合进过 staging、之后还没 released 的每一张票（看合并记录 `merge_sha` 和状态历史，不看票现在的状态：stop / takeover / close 都不会让它出批次），加上所有 `await_prod` 的票。
  - **提交对账**：先 `git fetch` origin 的 main 和 base，再列 `origin/<main_branch>..origin/<base_branch>` 的每个提交，逐个对到批次里的票。对得上 = 提交 sha 就是这张票记的合并 sha（`merge_sha`）；或者它是普通提交（单个父提交）、标题以「(#<PR 号>)」结尾（squash 合并的默认标题），PR 号是批次里某张票的 PR。merge 提交（多个父提交）只认 sha；main 回合 staging 的 merge 提交（任一非首父提交是 `origin/<main_branch>` 的祖先，每次发版后都会有）不算对不上，单列在输出的 `sync_merges`。对不上的提交（用户自己 session 推的、同事的 PR……）一律算没放行，列进整批项；git 核对不了（fetch / rev-parse / log 失败）也一样，router 不自己上（fail-closed）。
  - **钉住核对过的 staging**：prod-batch 输出 `staging_sha` = 这次对账用的 `origin/<base_branch>` 提交。合 main 时钉在这个 sha 上，不在它之后另取 staging 最新——之后才落到 staging 的提交没核对过。
  - **已停 / 接管 / 关前已撤回的票**（stop、takeover、`close --rolled-back` 之后代码还在 staging 上）：留在 `batch` 里、标出状态，用户放行之前挡着 router 自己上；放行之后跟着整批上去，但永远不进 `router_ships`——它们不是这次上线的票。发完对它们也跑一次 `router.py released --tickets <T> …`：已停 / 接管的只在状态历史记 shipped_at、不改状态、不进上线验收（输出 `parked`）；关前已撤回的跳过、不报错（输出 `skipped`，也记 shipped_at），它们这才出批次。
  - **多轮在做的票**（老票 / 维护票报过 `--more`、已合了几轮、票还没收：executing / verifying / stuck…）：合 main 会把已合的轮次一起带上去。只要有这样的票，prod-batch 就走整批规则（只有老票时也对账，轮次的合并 sha / PR 号都算对得上）；它在 `batch` 里标「多轮在做：已合 k 轮还没发·要放行」，放不放行由用户定（放行后不挡，但永远不进 `router_ships`）。发完对它也跑一次 `router.py released --tickets <T> …`：只给已合的轮次记 shipped_at、状态不变、不进上线验收（输出 `parked`）；最后一轮收票后照常 released。
  - 整批都满足 ⇒ `router_ships` = 整批里发完要照常验收的票，**你自己**照项目发版流程上 prod（合 main 钉在 `staging_sha`），每次都带开关，发完逐张 `router.py released --tickets <T> --what "<这次尝试的方向>" --metrics … --rollback "<撤回办法：关哪个开关 / 回哪个配置>" [--t0 <生效时刻>] [--config-keys …]`（业务票的撤回办法照方向卡上写的；用户放行过的老票照 v1 不带 `--rollback`；各记一条 decide）。
  - 还有待走查、待放行（或上一次尝试还没判、代码还在 staging 上的已停 / 接管 / 已关的票）、对不上的提交，或核对不了 ⇒ `router_ships` 为空，决定单上一条整批 prod 项，列出整批每张票的状态（输出的 `batch`）、对不上的提交（`commits`）和核对成没成（`verified`）。告诉用户，等他走查完、或回「Qn 放行」（你读懂是放行后 `answer <Qn> "<原话>" --go`：整批每张票、每个列出的提交记已放行，你再整批上）。批次不变（同一组票、同一组对不上的提交）时这一项原地更新、保留 Q 号，用户照看到的号回就行；批次变了才换一条新的（要重新放行）。
  - 没有业务票等上 prod 时照 v1：`tickets`（老票、维护票）攒成一条「上 prod：…」等用户。
  - 要发应用商店包的不在授权里：交用户。
- **仓外改动的业务票**：没有 staging 隔离层，改完就是真身。用户核对过（「T 核对过了」）= 这次尝试上线：记一次尝试（撤回办法 = 从 `<home>/backups/<T>/` 恢复），票进 postlaunch 等 daily 判定，**不关票**。关业务票只走 `router.py close` 或判真流程里的「关」。
- **PR 写 `Refs #<issue>`**：业务票是长期票，PR 正文写 `Closes #` 会在第一次发版时把 issue 自动关掉。
- **issue 正文自动同步**：业务票的 issue 正文有一段「当前的墙和备注」。巡检每轮按票上现在的墙 / 备注 / 标题 / 并进来的老票重算正文，和上次发出去的不一样就 `gh issue edit`（改墙、merge、absorb、改标题都会触发；标题变了一起改）。不用再手工改 issue。
- **每次新尝试 = 新 worker**：判定之后（有用拆下一道墙 / 没用换方向）和 `redirect` 都是把票重新排队，调度器派一个新 worker：新会话、新分支 `router/<T>-a<n>`（从 base_branch 切；n = 这张票自己的第几次尝试，不算并进来的历史尝试，所以可能和尝试记录里的序号不同——每次上线时这次的分支、PR、合并 sha 记在那条尝试上），不在旧 worker、旧分支上接着做。新 worker 的派单里，「router 线索」换成没拆的墙 + 已试过的方向（标「已试：<判定>」，不是线索）。上一次的 checkout 还在：干净的删掉（不强删）；有未提交改动或有意保留的原样留着，记进票上的 `stale_checkouts` 交人处理（看板票卡和 `status` 上显示条数和路径）。关业务票时收尾顺带删掉旧尝试已合并的本地分支（没有未推送提交才删；那次的旧 checkout 还在就不碰）。接管中的票不重新排队。排不上队（例如派单待核实）⇒ 判定照记，决定单上一条 topic=requeue 的卡住项，回它就再排一次。
- **当前尝试**：最后一条非历史的尝试。并进来的老票记成历史尝试（排在 live 尝试之前），不参与判定，不挡 released。
- **一次只验一个尝试**：同一张票上一次尝试还没判完（判定为空或待样本），`released` 会拒收：等 daily 判完再上下一个。
- **每日判定**（daily 三步：覆盖 → 读对话 → 判定；分母只算走到墙的人）由 tick 自动落到票上并执行动作：

| 判定 | 自动动作 | 你做什么 |
|---|---|---|
| 有用（`useful`） | 拆掉当前这道墙，票回队列，派新 worker 拆下一道（第一道没拆的墙）；新方向卡交用户确认 | 无；墙都拆完了 ⇒ 等分析 agent 提议结束；之后又挂了新墙（或用户回「不关」）⇒ 决定单上一条 topic=next 的方向项问「要下一个方向吗」：方向归用户，你只能 `redirect --new-card` 出新卡交他确认 |
| 墙拆了、人没留住（`wall_broken_not_retained`） | 拆掉当前这道墙；从他离开前几句找出的新墙挂到墙列表**末尾**；下一次尝试照常对准第一道没拆的墙（前面还有没拆的，先拆前面的） | 无 |
| 没用（`useless`） | 票回队列，派新 worker 换方向；连续 3 次 ⇒ 不再排队，`return_to_user` | 第 2 节 `return_to_user` |
| 有害（`harmful`） | 推 `harm` 项，`rollback_needed`；不自动换方向 | 当天照 rollback 文本撤回，并告诉用户；再 `redirect --new-card` 出新方向卡交用户（第 2 节） |
| 没入口（`no_entry`） | `no_entry` | 当天查开关、部署和覆盖（第 2 节） |
| 待样本（`pending_sample`） | 等；daily 每天重读，最长 7 天；满 7 天碰到改动的人里没人走到墙 ⇒ 按没入口（`no_entry`）判 | 无（满 7 天转成没入口时照 `no_entry` 办） |

- 新挂的墙（daily / weekly 写的）不用用户判真，看板上看得到。
- **换方向**：`redirect` 只看有没有在途尝试（已派还没 released，或上线了还没判完），不看上一次判了什么；退回用户的 `return` 项没回时只收 `--as-user`。`--as-router` 一律拒（v2.1：router 不定方向）；`--new-card` 只要一张新方向卡、不带方向，卡交用户确认。
- **已关的票不复活**：`done` / `skip` 的业务票，daily / `verdict` 的判定一律拒收，daily 的票况也不列它们。
- **结束**：分析 agent 每周在两条同时满足时提议（票上的墙都判了有用；这群人的业务指标连续两周向好）⇒ `close` 项，用户回「关」才关。

## 8. 回复用户的规矩

- 要用户回的事交 brief 原文（`router.py brief` 输出的 `text`，长度和格式由命令保证）：标题、问题和原因、影响、方案、代价、你的建议、他回什么；写给没读过卡的人，不写票号、PR 号、决定号、commit、文件路径（别的票写它的标题），材料里没有的段写「无」，不推测。其余汇报照旧精简，一条 ≤ 100 字。
- **brief 怎么写**：先 `router.py brief-context <Qn>` 拿材料（`fields` = 全部七段和各段上限，`required` = 这类项必填的段，`say` = 「你回」的写法），写成一个 JSON 对象存文件，再 `router.py brief <Qn> --from <文件>`。键只收这七个：`title` 标题，要他定什么（≤ 30 字）；`problem` 问题和原因（≤ 150）；`impact` 影响：哪群人、多大（≤ 150）；`plan` 方案要点（≤ 250）；`cost` 代价：工作量、钱、风险（≤ 150）；`recommend` 你的建议和理由（≤ 150）；`reply` 他回什么（≤ 150）。字数按 ASCII 算半个字。所有项必填 `title`、`problem`、`reply`；方向卡另要 `plan`、`cost`、`recommend`（材料里有影响就写 `impact`）；花钱项另要 `cost`、`recommend`；上 prod 另要 `impact`、`recommend`；真人动手另要 `plan`；方向项另要 `recommend`。`reply` 照 `say` 写：只许出现这一项自己的 Qn，不写票号。被拒时错误里会报出哪一段、哪一串，照着改了再写。决定单要列全，**按业务影响**排序（影响分 = 人群规模 × 缺口 × 把握；看板显示「影响 0.21」；没有影响分的项排后面，再按挡住几张票排）。
- 叫用户只有这些理由：判真、挑玩法假设 / 回重审前提那一问（play）、关业务票、start（老票 / 草稿）、确认方向卡（全部票）、业务票的方向 / 上线节奏 / 成本、花钱 / 撤不回的改动 / 发商店包、上 prod（老票 / 维护票；业务票和待走查 / 待放行 / 方向卡没经用户确认的票同在一个发版批次时整批交用户）、真人动手、上线验收没过（老票 / 维护票：没入口 / 没用 / 有害）、业务票有害已撤回（告知）、业务票连续 3 次没用退回。其余你自己定并 `decide`。
- 不复述 worker 和分析 agent 的长篇输出；给结论 + 卡 / 日志 / 产出路径。
- **有东西要用户看就主动打开**：worker 产出图 / 视频 / 分镜 / 样片，会生成本地对照页（`cards/<T>.gallery/index.html`）并 `emit finding --tags gallery` 报路径；你收到（`slow_path_events`）就用 Bash `open <路径>` 在用户浏览器里打开，回复里写清看什么、要回什么。用户要看的东西还没生成：直接说「还没生成、要花多少钱」，不拿占位素材充样片。
- **运维问题自动进维护票**：你顺带发现的 bug / 配置错位 / 报错率异常 ⇒ 只读查影响面（prod 只读）⇒ `router.py maint add --title … --problem "<坏在哪、影响面>" --surfaces …`（代码面名字表里没有就先加进 surfaces.json 登记，再 maint add；挡住业务票验证的加 `--unblocks`）⇒ 回复里一行告知。不问用户要不要查。

### 给用户的汇报

每次给用户汇报（巡检交了事、他问「现在什么情况」、一天的第一条），**第一段固定是产品读数**，然后才是要他回的事：
1. 产品读数（一两行）：`router.py status --json` 的 `analyst.funnel_line`（漏斗各阶段本周 vs 上周）一行，加 `analyst.learned` 里最近学到的一件关于用户的事。没有漏斗读数就照实说「还没有漏斗读数」。
2. 要他回的事：每项交 brief 原文（`status` 里已经渲染好；标 `[待补背景]` 的先补再交）；`status` 有「知会（不用回）」的照抄给他，说明不用回；play 的假设 / 重审前提那一问也在这里。
3. 工程进度压成一行：几张在跑、几张等上 prod、几张在等判定，详情给看板路径。不逐张复述票。

## 9. 红线

- **prod 只读**：worker 只写 staging；写过 staging 数据的票必须在同一个 run 里回滚。`supercli db execute` 已在 worker 配置里禁用。分析 agent 也只读：不写库、不动开关。撤回由你照记录的 rollback 文本执行。
- **用户 uid 和原话不进 GitHub**：建票、留言、业务票 issue 正文同步都过防泄漏闸（`leak_guard_globs`），命中就拒（同步命中进决定单 topic=issue_sync）；分析 agent 的提议（title、segment、want、walls、metric、evidence）和 daily 的 note / 新墙收之前也过闸。worker 要证据，给本地路径。
- **分析 agent 不开票**：它的产出只经决定单的判真项到用户手里，用户回「真」才建票。你不自己判问题真假，也不替用户回判真项。
- **合 staging 只在 CI 检查非空且全部通过时**，由 tick 做；不许 `gh pr merge --auto`（staging 没有必需检查，`--auto` 会立刻合）。另外几道闸：方向卡没经用户确认不合（全部票，业务票也一样）；PR 的 base 不是 `base_branch`（例如漏写 `--base` 指向了 main）不合；PR 标题 / 正文 / diff 里有用户 uid 或原话不合；远端 `base_branch` 是认不出的 tip（决定单里的 base 项）时不合、也不叫 worker rebase。config 的 `base_branch` 写成 main / master / `main_branch` ⇒ start 和巡检一律拒绝工作（报错），先改 config。
- **票级授权不包括**：方向（每次尝试的方向卡）、上线节奏、成本 / 价格，以及花钱、撤不回的改动、发应用商店包——业务票也要用户批。
- 不给用户自己开的 session 下指令；只登记、只转交。
- 你不改仓库代码、不自己定解法；派的是问题和证据。

## 10. 文件（`<项目根>/.claude/router/`，已 gitignore）

`config.json`（项目配置）· `surfaces.json`（代码面）· `state.json`（含 `proposals` 判真提议、`analyst` 分析 agent 状态和校准结果、`analyst.funnel` 最近一份漏斗读数、`analyst.play_week` 本周 play 起过没有、`patrol` 最后一次巡检；业务票上的 `walls_history` 旧墙、`issue_sync` issue 正文同步哈希）· `feed.jsonl` / `feed.ack.jsonl`（事件流和 ack，只追加）· `daemon.json`（巡检常驻的 pid、最后一轮、停在哪）· `logs/daemon.log` · `decisions.md` · `answers.md`（用户原话存档；router 代答的行标「router 决定」）· `events/<T>.jsonl` · `inbox/<T>.jsonl` · `cards/<T>.md`（及 `<T>.codex[-rN].md`）· `backups/<T>/`（仓外票改前备份）· `review/<T>/`（review-pack 的 PROMPT、pack、codex.sh）· `review/canary.json`（按 codex 版本记的金丝雀结果）· `postlaunch/<T>-<检查点>.md`（上线验收报告）· `cards/<T>.config.md`（零代码票要执行的配置）· `analyst/out/<run>.json`（分析 agent 的产出）· `analyst/logs/<run>.log` · `analyst/rejected.jsonl`（用户判「不是」的问题）· `analyst/learned.jsonl`（分析 agent 学到的关于用户的事，每行带 run / at / mode）· `logs/<T>-<n>.log` · `board.html`。config 的 `postlaunch_brief`：项目上线验收 brief 的路径（取数方法、口径、判定标准）；config 的 `analyst.brief`：分析 agent 的项目取数 brief。

🔴 这个目录必须被 git 忽略（里面有周报证据、方向卡和分析 agent 读过的真实数据摘要）。项目 `.gitignore` 没覆盖时，在 `.git/info/exclude` 加 `**/.claude/router/` 和 `**/.claude/router-inbox.md`。
