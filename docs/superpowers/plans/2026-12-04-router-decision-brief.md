# router 决策摘要（decision brief）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每个要用户拍板的决定单项都带一份由代码校验的人话摘要（brief），status / 看板只把有摘要的项交给用户；代码面冲突归 router，外部 session 撞锁给用户一行知会。

**Architecture:** 新的纯函数模块 `brief.py` 管校验、渲染、指纹；`store.queue_view` 读时给每项挂上 brief 视图（指纹对不上 = 过期 = 没有）；`router.py` 加 `brief` / `brief-context` 两个命令并改 status、answer、submit-card、prod 项；`board.py` 只把有 brief 的项放进「等你」；`tick.py` 用新唤醒键 `brief_needed` 叫 router 补摘要，并维护外部撞锁的知会。

**Tech Stack:** Python 3 标准库（router 脚本没有第三方依赖），pytest。

**Spec:** `docs/superpowers/specs/2026-12-04-router-decision-brief-design.md`（用户 12-04 批准）。执行者先读 spec 第 5 节。

## Global Constraints

- 工作目录：worktree `~/works/claude-skills/.claude/worktrees/router-brief`，分支 `feat/router-decision-brief`。**不碰主 checkout `~/works/claude-skills`**（live，有别的 session 的未提交改动）。
- 测试命令（在 worktree 根目录）：`python3 -m pytest tests/router -q -p no:cacheprovider`。
- 只用标准库。脚本之间平铺 import（`import store`），`brief.py` 不许 import `store`（store 要 import 它）。
- 旧 `state.json` 必须照常读：所有新字段（`brief`、`brief_asked`、`external`、`conflict_key`、`notices`）一律 `.get`。
- 长度上限：`title` ≤ 30 字；`plan` ≤ 250 字；其余每段 ≤ 150 字；知会 ≤ 150 字。字数口径：ASCII 字符算 0.5，其余算 1。
- 内部编号一律拒：票号 `T\d+`、决定号 `D\d+`、墙号 `W\d+`、决定单号 `Q\d+`、`PR #?\d+`、裸 `#\d{3,}`、7–40 位十六进制 sha、`router 裁决`、文件路径（含 `/` 加扩展名，或以 `~/`、`.claude/` 开头）。例外：`reply` 里可以有这一项自己的 Qn；知会里可以有那个外部 worktree 名。
- brief 和知会的文字不进 Lark（`notify.py` 不改）、不进 GitHub。
- 每次提交信息末尾加一行 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。不推送、不开 PR。
- 现有测试（基线 729 个，12-04 实测全过，约 6 分钟）全过；为了新行为而改旧测试时，只改夹具（给项加 brief、给卡加摘要一节），不放宽旧断言。

## Review Focus

1. 旧 `state.json` 一上线就有 35 个没 brief 的项：tick 第一轮只交**一条** `brief_needed` 事件（列出全部 Qn），不是 35 条；status / 看板不崩。→ Task 5 测试 `test_tick_reports_legacy_items_in_one_brief_needed_event`。
2. `--from` 的 brief 文件坏了（不是 JSON、不是对象、段不是字符串、多了未知段）→ 报清楚的错，项不动。→ Task 2 测试 `test_brief_rejects_malformed_file`。
3. brief 文字里有 HTML（`<script>`）→ 看板转义。→ Task 4 测试 `test_board_escapes_brief_text`。
4. 字数正好卡在上限（30 个汉字的标题过；30 个汉字加 1 个 ASCII 不过）。→ Task 1 测试 `test_validate_length_boundary`。
5. 外部撞锁在 router 回答之前已经消失（老项 Q696 这种）：知会照收，下一轮 tick 就移走，不常驻。→ Task 6 测试 `test_notice_dropped_when_collision_gone`。

---

### Task 1: `brief.py`：校验、渲染、指纹（纯函数）

**Files:**
- Create: `skills/router/scripts/brief.py`
- Test: `tests/router/test_brief.py`

**Interfaces:**
- Produces:
  - `FIELDS = ("title", "problem", "impact", "plan", "cost", "recommend", "reply")`
  - `LABELS = {"problem": "问题", "impact": "影响", "plan": "方案", "cost": "代价", "recommend": "router 建议", "reply": "你回"}`
  - `REQUIRED: dict[str, tuple[str, ...]]`：所有 kind 都有 `title, problem, reply`；另加 `card: plan, cost, recommend`；`spend: cost, recommend`；`prod: impact, recommend`；`handson: plan`；`direction: recommend`；其余 kind 不加。
  - `width(text: str) -> float`
  - `internal_ids(text: str, allow: tuple[str, ...] = ()) -> list[str]`：先把 `allow` 里的串从文本里去掉，再返回命中的内部编号原串（去重，按出现顺序）。
  - `validate(item: dict, data: object) -> list[str]`：`item` 是 queue_view 的一项（有 `id`、`kind`）；返回中文错误列表，空 = 合格。
  - `fingerprint(item: dict) -> str`：`sha1(json.dumps([kind, ticket, summary, batch_key], ensure_ascii=False))` 的前 12 位 hex；`batch_key` 没有就是 `None`。
  - `render(item: dict, brief: dict, card_path: str | None = None) -> str`
  - `check_notice(text: str, worktree: str | None) -> list[str]`

- [ ] **Step 1: 写失败测试**

```python
import brief

ITEM = {"id": "Q875", "kind": "card", "ticket": "T209", "summary": "s"}
OK = {"title": "确认方案：周报连错了库", "problem": "周报连着旧库，结论是假的", "impact": "无",
      "plan": "改连新库；加新鲜度检查", "cost": "约 30 分钟，不花钱", "recommend": "同意",
      "reply": "「Q875 同意」/「Q875 驳回：…」"}

def test_width_counts_ascii_as_half():
    assert brief.width("ab中") == 2.0

def test_validate_accepts_complete_card_brief():
    assert brief.validate(ITEM, OK) == []

def test_validate_requires_fields_per_kind():
    errs = brief.validate(ITEM, {k: v for k, v in OK.items() if k != "plan"})
    assert any("plan" in e for e in errs)
    assert brief.validate({**ITEM, "kind": "postlaunch"}, {"title": "a", "problem": "b", "reply": "c"}) == []
    assert brief.validate(ITEM, {**OK, "cost": ""})          # 空串 = 缺

def test_validate_length_boundary():
    assert brief.validate(ITEM, {**OK, "title": "字" * 30}) == []
    assert brief.validate(ITEM, {**OK, "title": "字" * 30 + "a"})
    assert brief.validate(ITEM, {**OK, "plan": "字" * 250}) == []
    assert brief.validate(ITEM, {**OK, "problem": "字" * 151})

def test_validate_rejects_each_internal_id_and_names_it():
    for text, hit in (("解锁T197", "T197"), ("D912", "D912"), ("W2", "W2"), ("PR #1468", "1468"),
                      ("PR1468", "1468"), ("#1468", "#1468"), ("f887a8899", "f887a8899"),
                      ("router 裁决", "router 裁决"), ("cards/x.md", "cards/x.md"), ("~/x", "~/x"),
                      (".claude/router", ".claude/"), ("Q876", "Q876")):
        errs = brief.validate(ITEM, {**OK, "problem": f"看 {text} 这里"})
        assert errs and any(hit in e for e in errs), text
    assert brief.validate(ITEM, {**OK, "problem": "开口率掉了 1234567 人次"}) == []   # 纯数字不当 sha

def test_validate_reply_may_name_own_qid_only():
    assert brief.validate(ITEM, {**OK, "reply": "「Q875 同意」"}) == []
    assert brief.validate(ITEM, {**OK, "reply": "「Q876 同意」"})
    assert brief.validate(ITEM, {**OK, "problem": "见 Q875"})   # 自己的 Qn 也只许在 reply 里

def test_validate_refuses_conflict_unknown_fields_and_non_strings():
    assert brief.validate({**ITEM, "kind": "conflict"}, OK)
    assert brief.validate(ITEM, {**OK, "extra": "x"})
    assert brief.validate(ITEM, {**OK, "title": 3})
    assert brief.validate(ITEM, ["not", "a", "dict"])

def test_render_matches_spec_format_and_skips_missing_optional():
    txt = brief.render({**ITEM, "kind": "card"}, {**OK, "impact": ""}, card_path="/p/cards/T209.md")
    assert txt.splitlines() == ["Q875 · 确认方案：周报连错了库", "问题：周报连着旧库，结论是假的",
                                "方案：改连新库；加新鲜度检查", "代价：约 30 分钟，不花钱", "router 建议：同意",
                                "你回：「Q875 同意」/「Q875 驳回：…」", "卡：/p/cards/T209.md"]

def test_fingerprint_changes_with_summary_ticket_or_batch_key():
    fp = brief.fingerprint(ITEM)
    assert fp == brief.fingerprint(dict(ITEM)) and len(fp) == 12
    assert fp != brief.fingerprint({**ITEM, "summary": "s2"})
    assert fp != brief.fingerprint({**ITEM, "ticket": "T1"})
    assert fp != brief.fingerprint({**ITEM, "batch_key": "k"})

def test_check_notice():
    good = "你的 session t168-base 改了 boyfriend-backend，和「缩略图」那件事撞了；已让 worker 等你改完再接着做"
    assert brief.check_notice(good, "t168-base") == []
    assert brief.check_notice("", "t168-base")
    assert brief.check_notice(good.replace("t168-base", "某个"), "t168-base")     # 没写是哪个 session
    assert brief.check_notice(good + "（T168）", "t168-base")
    assert brief.check_notice("字" * 151, None)
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `python3 -m pytest tests/router/test_brief.py -q -p no:cacheprovider`
Expected: FAIL，`ModuleNotFoundError: No module named 'brief'`

- [ ] **Step 3: 实现 `skills/router/scripts/brief.py`**

正则由你定（spec 第 8 节：宁可多拒）。注意中文和字母之间 Python 的 `\b` 不算边界：用 `(?<![A-Za-z0-9])` / `(?![A-Za-z0-9])` 做边界；sha 要求 7–40 位 `[0-9a-f]` 且至少含一个字母和一个数字，避免把纯数字当 sha。错误文案带命中的原串，例如 `problem 里有内部编号「T197」：改成人话`。`render` 第一行 `f"{id} · {title}"`，之后按 `problem, impact, plan, cost, recommend, reply` 的顺序输出 `f"{LABELS[k]}：{v}"`（值为空或缺就跳过），`card_path` 有值时最后加 `f"卡：{card_path}"`。

- [ ] **Step 4: 跑测试，确认通过**

Run: `python3 -m pytest tests/router/test_brief.py -q -p no:cacheprovider`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add skills/router/scripts/brief.py tests/router/test_brief.py
git commit -m "feat(router): brief module — validate, render, fingerprint"
```

---

### Task 2: 决定单视图挂 brief + `router.py brief` 命令

**Files:**
- Modify: `skills/router/scripts/store.py`（`queue_view`，约 639 行）
- Modify: `skills/router/scripts/router.py`（新 `cmd_brief`；`build_parser`；`ROUTER_ONLY` 第 33 行）
- Test: `tests/router/test_brief_cli.py`（新建；`from test_router_cli import proj, seed, _write_state  # noqa: F401`）

**Interfaces:**
- Consumes: Task 1 的 `brief.validate / fingerprint / render`。
- Produces:
  - `store.queue_view(state)` 每项多四个键：`basis`（当前指纹）、`brief`（存的 brief 且 `brief["basis"] == basis` 时是那份 dict，否则 `None`）、`brief_stale`（存了 brief 但指纹对不上 ⇒ `True`）、`brief_text`（`brief` 不为 None 时 `brief.render(v, brief, card_path)`，否则 `None`）。`card_path` = card 项那张票的 `t["card"]["path"]`，没有就 `None`。指纹用 `queue_view` 改写后的 summary（start 项的「几张」）。
  - CLI：`router.py brief <Qn> --from <brief.json>` → `{"ok": true, "qid": "Qn", "text": "<渲染文本>"}`；写进 `state.queue[i]["brief"] = {七段里给了的, "at": now, "basis": 指纹}`，再画一次看板（`render_board(env, st)`）。不合格 ⇒ `Fail("brief 不合格", errors=[...])`，state 不动。
  - `brief` 和 `brief-context` 加进 `ROUTER_ONLY`。

- [ ] **Step 1: 写失败测试**

`_q(proj, kind, **kw)` 辅助：`seed(proj, T1=("await_card", ["a"], {"title": "周报口径", "card": {"path": str(proj.home / "cards" / "T1.md")}}))` 后往 state 里放一项 `{"id": "Q1", "ticket": "T1", "kind": kind, "summary": "T1 方向卡 v1：周报口径", "created_at": "t", "notified_at": "t"}`，`seq.queue = 1`。`_put(proj, data)` 把 dict 写成临时 JSON 文件返回路径。

```python
def test_brief_writes_and_status_json_shows_it(proj):
    _q(proj, "card")
    out = proj.out("brief", "Q1", "--from", _put(proj, CARD_OK))
    assert out["text"].startswith("Q1 · ") and out["text"].endswith("cards/T1.md")
    item = proj.out("status", "--json")["queue"][0]
    assert item["brief"]["title"] == CARD_OK["title"] and item["brief_text"] == out["text"]
    assert item["brief_stale"] is False and proj.state()["queue"][0]["brief"]["basis"] == item["basis"]

def test_brief_rewrite_overwrites(proj): ...        # 第二次写 title 不同 → status 里是新的

def test_brief_rejects_bad_and_leaves_item_untouched(proj):
    _q(proj, "card")
    r = proj.run("brief", "Q1", "--from", _put(proj, {**CARD_OK, "problem": "解锁 T197"}), check=False)
    assert r.returncode == 1 and "T197" in r.stdout and "brief" not in proj.state()["queue"][0]

def test_brief_rejects_malformed_file(proj):
    _q(proj, "card")
    for raw in ("{not json", "[1, 2]", '{"title": 3}'):
        p = proj.tmp / "b.json"; p.write_text(raw)
        assert proj.run("brief", "Q1", "--from", str(p), check=False).returncode == 1
    assert "brief" not in proj.state()["queue"][0]

def test_brief_rejects_unknown_qid_and_conflict(proj):
    _q(proj, "conflict")
    assert proj.run("brief", "Q1", "--from", _put(proj, CARD_OK), check=False).returncode == 1
    assert proj.run("brief", "Q9", "--from", _put(proj, CARD_OK), check=False).returncode == 1

def test_brief_goes_stale_when_item_content_changes(proj):
    _q(proj, "card"); proj.out("brief", "Q1", "--from", _put(proj, CARD_OK))
    s = proj.state(); s["queue"][0]["summary"] = "变了"; _write_state(proj, s)
    item = proj.out("status", "--json")["queue"][0]
    assert item["brief"] is None and item["brief_text"] is None and item["brief_stale"] is True

def test_worker_cannot_run_brief(proj):
    _q(proj, "card")
    r = proj.run("brief", "Q1", "--from", _put(proj, CARD_OK), env={"ROUTER_TICKET": "T1"}, check=False)
    assert r.returncode == 2
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `python3 -m pytest tests/router/test_brief_cli.py -q -p no:cacheprovider`
Expected: FAIL（`invalid choice: 'brief'`）

- [ ] **Step 3: 实现**：`store.queue_view` 加四个键（见 Interfaces）；`router.py` 加 `cmd_brief(a, env)` 和 parser（`s = sub.add_parser("brief"); s.add_argument("qid"); s.add_argument("--from", dest="source", required=True)`），读文件时 JSON 解析失败 ⇒ `Fail`；视图取 `store.queue_view(st)` 里 id 对上的那一项。

- [ ] **Step 4: 跑这个文件和全套，确认通过**

Run: `python3 -m pytest tests/router -q -p no:cacheprovider`
Expected: 全 PASS（queue_view 只是多了键）

- [ ] **Step 5: 提交** `git commit -m "feat(router): store briefs on queue items, brief command"`

---

### Task 3: `router.py brief-context`（只读材料包）

**Files:**
- Modify: `skills/router/scripts/router.py`（新 `cmd_brief_context` + parser）
- Test: `tests/router/test_brief_cli.py`

**Interfaces:**
- Consumes: `store.queue_view`、`store.ticket_kind`、`events.read_all(home, tid)`、`board._say(q)`、现有 `_card_direction(text)`。
- Produces: `router.py brief-context <Qn>` → 一行 JSON：
  ```
  {"ok": true,
   "item": {"id", "kind", "topic", "ticket", "summary", "basis"},
   "required": [...brief.REQUIRED 里这类要的段...],
   "say": "<board._say 的现有回法，给 reply 参考>",
   "ticket": {"title", "kind", "status", "problem", "why", "segment", "want", "walls_open": [墙文字…]} | null,
   "mentioned": {"T197": {"title": "...", "problem": "<problem 第一行>"}},
   "card": {"summary": "<## 给用户的摘要 一节全文>"} | {"direction": "...", "workload": "..."} | null,
   "events": ["<最近 5 条事件的 summary>"]}
  ```
  `mentioned` = summary 里出现的、不是本项票号的 `T\d+`，state 里有的才列。`card` 只对 card 项给；卡里没有「给用户的摘要」一节时退回 `direction = _card_direction(卡文)`、`workload` = 卡里第 7 项（以 `7.` 或 `**7.` 开头的那段，到下一个编号项为止）。只读：用 `env.locked()` 读 state，不存盘。

- [ ] **Step 1: 写失败测试**

```python
def test_brief_context_translates_other_ticket_numbers(proj):
    # T209 的卡项，summary 里写「解锁 T197」；T197 是标题「开了口但接不住」的票
    ...
    ctx = proj.out("brief-context", "Q1")
    assert ctx["mentioned"]["T197"]["title"] == "开了口但接不住" and "T209" not in ctx["mentioned"]
    assert ctx["required"] == ["title", "problem", "reply", "plan", "cost", "recommend"]

def test_brief_context_reads_card_summary_section(proj):
    # 卡文含「## 给用户的摘要\n问题：甲\n…\n## 交卡前自查\n…」
    assert proj.out("brief-context", "Q1")["card"]["summary"].startswith("问题：甲")

def test_brief_context_falls_back_to_direction_and_workload(proj):
    # 卡文只有 **3. 方案方向** 和 **7. 要改的代码面、预估工作量** 两项
    c = proj.out("brief-context", "Q1")["card"]
    assert "拆 tells" in c["direction"] and "半天" in c["workload"]

def test_brief_context_is_read_only(proj):
    before = (proj.home / "state.json").read_text()
    proj.out("brief-context", "Q1")
    assert (proj.home / "state.json").read_text() == before
```

- [ ] **Step 2: 跑测试，确认失败**（`invalid choice: 'brief-context'`）
- [ ] **Step 3: 实现 `cmd_brief_context(a, env)`**
- [ ] **Step 4: 跑 `tests/router/test_brief_cli.py`，确认通过**
- [ ] **Step 5: 提交** `git commit -m "feat(router): brief-context command"`

---

### Task 4: status 文本 / JSON 和看板按 brief 显示

**Files:**
- Modify: `skills/router/scripts/router.py`（`cmd_status`，约 2940 行）
- Modify: `skills/router/scripts/board.py`（`_queue_row`、`render`、`CSS`）
- Modify: `tests/router/conftest.py`（新辅助 `brief_all`）
- Test: `tests/router/test_board.py`、`tests/router/test_brief_cli.py`

**Interfaces:**
- Consumes: Task 2 的 queue_view 键。
- Produces:
  - `conftest.brief_all(state) -> state`：给 `state["queue"]` 里每个非 conflict 项直接写一份 brief（`title` = 原 summary，`problem` = "x"，`reply` = `board._say(视图项)`，`basis` = 视图指纹），绕过校验，只给测试用。
  - status 文本「决定单：」下：有 `brief_text` 的项逐行缩进 2 格输出，项之间空一行；没有的非 conflict 项一行 `f"  {id} [待补背景] {kind}：{summary[:60]}（挡 {blocks} 张）"`；conflict 项一行 `f"  {id} [router 处理] conflict：{summary[:60]}"`。
  - 看板「等你」：只放 `brief_text` 不为 None 且 kind ≠ conflict 的项；每项第一行粗体 `Qn · title`，下面各段一行一个，`say` 框里放 `brief.reply`；顶部「等你」计数 = 这些项的个数。「等你」框下面，有缺 brief 的项或 conflict 项时加一行灰字 `router 正在补背景：n 项 · router 在处理：m 项`（为 0 的那半句不写），不列内容。

- [ ] **Step 1: 写失败测试**

```python
# test_board.py
def test_board_shows_only_briefed_items_under_waiting():
    st = make_state(T1=("await_card", ["a"]), T2=("queued", ["b"]))
    st["queue"] = [_qi("Q1", "T1", "card", "卡一"), _qi("Q2", "T2", "stuck", "卡二"), _qi("Q3", "T2", "conflict", "撞了")]
    brief_one(st, "Q1", title="确认方案：卡一", reply="「Q1 同意」")
    html = render(st, [], {}, NOW)
    wait = html[html.index("<h2>等你</h2>"):html.index("<h2>全部 issue</h2>")]
    assert "Q1 · 确认方案：卡一" in wait and "「Q1 同意」" in wait
    assert "卡二" not in wait and "撞了" not in wait
    assert "router 正在补背景：1 项" in wait and "router 在处理：1 项" in wait
    assert '<b>1</b><span>等你</span>' in html

def test_board_escapes_brief_text(): ...   # title="<script>x</script>" → 不出现原样，出现 &lt;script&gt;

# test_brief_cli.py
def test_status_text_renders_brief_and_marks_missing(proj):
    # Q1 有 brief，Q2 没有，Q3 是 conflict
    txt = proj.run("status").stdout
    assert "  Q1 · " in txt and "  你回：" in txt
    assert "  Q2 [待补背景] stuck：" in txt and "  Q3 [router 处理] conflict：" in txt
```

（`_qi`、`brief_one` 是 test_board.py 里的小辅助：`brief_one` 和 `conftest.brief_all` 一样写 brief 和指纹，只给一项。）

- [ ] **Step 2: 跑测试，确认新测试失败**
- [ ] **Step 3: 实现** status 文本和看板（样式沿用 `.decide`，新加的 CSS 自定）。
- [ ] **Step 4: 修旧测试的夹具**：跑 `python3 -m pytest tests/router -q -p no:cacheprovider`。凡是因为「等你」里断言的项没有 brief 而失败的旧测试（主要在 `test_board.py`），在 `render(...)` 之前加一行 `brief_all(st)`，断言不动。status 文本旧断言（如 `test_router_cli.py:608` 的「派发单已备好（3 张）（挡 3 张）」）应该照样过；不过就停下来报告，不改断言。
- [ ] **Step 5: 全套通过后提交** `git commit -m "feat(router): status and board show briefs; unbriefed items stay with router"`

---

### Task 5: 摘要过期叫醒 router（`brief_needed`）+ v1 prod 项不再每次重推

**Files:**
- Modify: `skills/router/scripts/tick.py`（`WAKE_KEYS` 第 37 行、`_empty_res`、`Run` 新方法、`run()` 的步骤元组约 1530 行）
- Modify: `skills/router/scripts/router.py`（`_prod_item`，约 2233 行）
- Modify: `skills/router/SKILL.md`（第 2 节表格加 `brief_needed` 一行：现有 `test_skill_v2_sections` 要求每个唤醒键都有一行）
- Test: `tests/router/test_tick.py`、`tests/router/test_router_cli.py`

**Interfaces:**
- Produces:
  - `tick.WAKE_KEYS` 在 `"new_queue"` 后面加 `"brief_needed"`；`_empty_res()` 加 `"brief_needed": []`。
  - `Run.step6b_briefs(self)`，在 `run()` 的步骤元组里放在 `step6_dispatch` 和 `step7_board_and_notify` 之间：对 `store.queue_view(self.state)` 里 kind ≠ conflict、`brief` 为 None 的每项，原项的 `brief_asked` ≠ 视图 `basis` 时：把 `brief_asked` 设成 `basis`；这一项不在本轮 `self.res["new_queue"]` 里才收进 `qids`。`qids` 非空 ⇒ `self.res["brief_needed"] = [{"qids": [...], "stale": [其中 brief_stale 为 True 的 Qn]}]`（一轮只一条事件）。
  - `_prod_item`：不需要整批（`not _needs_batch(st)`）且 `ready` 非空时，决定单里已有一条没有 `batch` 的 prod 项、summary 和这次要写的 `f"上 prod：{' '.join(ready)}"` 一样 ⇒ 保留它（Qn 不变），不删不重推。
  - SKILL.md 第 2 节表格新行：`| \`brief_needed\` | 决定单上这些项还没有能用的 brief（新项、或内容变了 brief 作废，item 里 \`stale\` 列出作废的）。逐项 \`router.py brief-context <Qn>\` → 写 brief JSON → \`router.py brief <Qn> --from …\`，过了再把输出的 \`text\` 交用户。 |`

- [ ] **Step 1: 写失败测试**

```python
# test_tick.py（用现有 tick 测试的 fake / Run 写法）
def test_tick_reports_legacy_items_in_one_brief_needed_event(...):
    # state 里 3 个旧项（无 brief、无 brief_asked）→ 一轮 tick：res["brief_needed"] == [{"qids": ["Q1","Q2","Q3"], "stale": []}]
    # 再跑一轮：res["brief_needed"] == []
def test_tick_reports_again_when_brief_goes_stale(...):
    # 有合格 brief 的项 → 不报；改它的 summary → 下一轮报，stale == [它]
def test_tick_skips_conflict_and_new_queue_items(...):
    # conflict 项不报；本轮 self.queue(...) 新推的项不进 brief_needed，但 brief_asked 已设，下一轮也不报

# test_router_cli.py
def test_prod_batch_keeps_v1_prod_item_when_ready_unchanged(proj):
    # 老票 T1 在 await_prod；连跑两次 prod-batch → 决定单里只有一条 prod 项，两次 Qn 相同
```

- [ ] **Step 2: 跑测试，确认失败**
- [ ] **Step 3: 实现** tick 新步骤、WAKE_KEYS、`_prod_item` 保留逻辑、SKILL.md 表格行。
- [ ] **Step 4: 跑全套，确认通过**（含 `test_docs.py` 的唤醒键对表测试）
- [ ] **Step 5: 提交** `git commit -m "feat(router): wake router when briefs are missing or stale; keep v1 prod item"`

---

### Task 6: 代码面冲突归 router + 外部撞锁的知会

**Files:**
- Modify: `skills/router/scripts/router.py`（`_check_as_router` 约 536 行、`cmd_answer` 约 558 行、answer 的 parser 约 3035 行、`cmd_status`）
- Modify: `skills/router/scripts/tick.py`（`step1_external` 约 485 行）
- Modify: `skills/router/scripts/board.py`（`render`）
- Test: `tests/router/test_brief_cli.py`、`tests/router/test_tick.py`、`tests/router/test_board.py`

**Interfaces:**
- Consumes: Task 1 的 `brief.check_notice`。
- Produces:
  - `_check_as_router`：`q["kind"] == "conflict"` ⇒ 直接放行，不看票的类型（老票、维护票、业务票都行）。其余规则不变。
  - `tick.Run.step1_external`：推冲突项后在那一项上写 `external = Path(wt).name`、`conflict_key = key`（key 就是现有的 `f"{wt}|{surf}|{tid}"`）。每轮算完 `current` 后：`state["notices"] = [n for n in state.get("notices", []) if n.get("key") in current]`。
  - answer 加 `--notice <一行>`。外部撞锁项 = `q.get("external")`，或（老项）summary 匹配 `^外部 session (\S+) 改了 (T\d+) 锁着的代码面 (\S+)`。规则：
    - 外部撞锁项 + `--as-router` 没带 `--notice` ⇒ `Fail`，项留着；
    - 带了 ⇒ `brief.check_notice(text, worktree 名)` 不过 ⇒ `Fail`；过了 ⇒ `state["notices"].append({"qid", "key", "worktree", "text", "at"})`。老项的 key：在 `state.get("conflicts_reported", [])` 里找 worktree 名、代码面、票号都对上的那条，找不到就是 `None`（下一轮 tick 会移走）；
    - 非外部撞锁项带 `--notice`，或不带 `--as-router` 却带 `--notice` ⇒ `Fail`；
    - worker 越界的冲突项（不是外部撞锁）`--as-router` 不要求 `--notice`。
  - status 文本末尾（「票：」之前）有知会时加 `知会（不用回）：` 和每条 `f"  {text}"`；status JSON 顶层加 `"notices": state.get("notices", [])`。
  - 看板：有知会时，在「等你」之后加 `<h2>知会（不用回）</h2>`，一条一行（转义）。

- [ ] **Step 1: 写失败测试**

```python
def test_as_router_answers_conflict_on_legacy_ticket(proj):
    # T1 是老票（postlaunch），Q1 是 worker 越界的冲突项 → answer Q1 "等放锁" --as-router 成功，不要 --notice

def test_external_conflict_requires_valid_notice(proj):
    # Q1：external="t168-base"、conflict_key="/w/t168-base|boyfriend-backend|T1"
    # 不带 --notice → 1；--notice 里有 T1 → 1；--notice 没写 t168-base → 1
    # 合格 → 0，state["notices"][0]["key"] == "/w/t168-base|boyfriend-backend|T1"，status 文本有「知会（不用回）：」，status --json 的 notices 有它

def test_legacy_external_conflict_recognised_by_summary(proj):
    # 老项 summary="外部 session t168-base 改了 T1 锁着的代码面 boyfriend-backend"，没有 external 字段
    # conflicts_reported 里有 "/w/t168-base|boyfriend-backend|T1" → 不带 --notice 被拒；带了 → key 解析成这条

def test_notice_flag_refused_on_other_items(proj):
    # stuck 项带 --notice → 1；外部撞锁项不带 --as-router 但带 --notice → 1

# test_tick.py
def test_step1_marks_external_conflict_item(...):        # 新推的冲突项有 external 和 conflict_key
def test_notice_dropped_when_collision_gone(...):        # notices 里 key 不在本轮冲突集合（含 key=None）→ 移走；在的留着

# test_board.py
def test_board_lists_notices(): ...                       # state["notices"]=[{"text": "你的 session …"}] → 出现在「知会（不用回）」下
```

- [ ] **Step 2: 跑测试，确认失败**
- [ ] **Step 3: 实现**
- [ ] **Step 4: 跑全套，确认通过**（若有旧测试断言「老票的冲突项 `--as-router` 被拒」，那是本次有意改掉的行为：报告这条断言，再按 spec 5.5 改它）
- [ ] **Step 5: 提交** `git commit -m "feat(router): router owns all code-surface conflicts; notice for external sessions"`

---

### Task 7: 方向卡必须带「给用户的摘要」

**Files:**
- Modify: `skills/router/scripts/router.py`（`cmd_submit_card` 约 1776 行）
- Modify: `skills/router/worker.md`（方向卡模板一节末尾、第 1 段第 4 步）
- Modify: `tests/router/conftest.py`（常量 `CARD_SUMMARY`）+ 所有给 submit-card 写卡的测试夹具
- Test: `tests/router/test_router_cli.py`、`tests/router/test_docs.py`

**Interfaces:**
- Produces:
  - `conftest.CARD_SUMMARY = "\n## 给用户的摘要\n问题：合成\n解决什么：合成\n方案要点：合成\n代价：合成\n要用户定什么：合成\n"`
  - `cmd_submit_card`：卡文没有 `^##\s*给用户的摘要` ⇒ `Fail("方向卡缺「## 给用户的摘要」一节（五行：问题 / 解决什么 / 方案要点 / 代价 / 要用户定什么）：router tell --resume 叫 worker 补")`，在改任何状态之前拒。
  - worker.md：模板末尾「卡末尾写一行：`锚点：…`」之后加一段：`## 给用户的摘要` 放在 `## 交卡前自查` 之前，五行（问题（含原因）/ 解决什么 / 方案要点 / 代价 / 要用户定什么），写给没读过卡的人，不写票号、PR 号、文件路径；缺了 submit-card 会拒。

- [ ] **Step 1: 写失败测试**

```python
def test_submit_card_requires_user_summary_section(proj):
    seed(proj, T1=("kickoff", ["a"]))
    card = proj.tmp / "c.md"; card.write_text("## 方向卡\n**3. 方案方向**\n- x\n")
    r = proj.run("submit-card", "T1", "--card", str(card), check=False)
    assert r.returncode == 1 and "给用户的摘要" in r.stdout and proj.state()["tickets"]["T1"]["status"] == "kickoff"
    card.write_text(card.read_text() + CARD_SUMMARY)
    assert proj.out("submit-card", "T1", "--card", str(card))["ok"]

# test_docs.py
def test_worker_doc_card_has_user_summary_before_self_check():
    text = (SKILL / "worker.md").read_text(encoding="utf-8")
    assert "## 给用户的摘要" in text and text.index("## 给用户的摘要") < text.index("## 交卡前自查", text.index("## 给用户的摘要") - 2000)
    for k in ("问题", "解决什么", "方案要点", "代价", "要用户定什么"):
        assert k in text[text.index("## 给用户的摘要"):]
```

（docs 断言的写法可按 worker.md 实际行文调整，但五个词和「在自查之前」两点要测到。）

- [ ] **Step 2: 跑测试，确认失败**
- [ ] **Step 3: 实现** submit-card 校验和 worker.md。
- [ ] **Step 4: 修旧夹具**：跑全套。所有因为卡里没有这一节而失败的 submit-card 测试（`test_router_cli.py`、`test_business_cli.py` 的 `_CARD`、`test_v21.py`、`test_multipr.py`、`test_e2e_fake.py`、`test_e2e_business.py`、`fake_claude.py` 若它写卡），在卡文末尾拼上 `CARD_SUMMARY`。断言不动。
- [ ] **Step 5: 全套通过后提交** `git commit -m "feat(router): direction cards must carry a user summary section"`

---

### Task 8: SKILL.md 协议改动

**Files:**
- Modify: `skills/router/SKILL.md`（第 1 节启动、第 2 节 `new_queue` 行、第 5 节冲突行、第 8 节）
- Test: `tests/router/test_docs.py`

**Interfaces:**
- Produces（行文自定，下列要点必须出现，测试按这些串断言）：
  - 第 1 节：在「4.」之后新加一步：`status` 里有 `[待补背景]` 的项 ⇒ 先逐项 `router.py brief-context <Qn>` → 写 brief → `router.py brief <Qn> --from <文件>`，补完再给用户汇报；`[router 处理]` 的冲突项照第 5 节自己处理。后面的步骤号顺延。
  - 第 2 节 `new_queue` 行：去掉「一条一行，≤ 100 字」，改为先补 brief（同上三步），交给用户的就是 `router.py brief` 输出的 `text`；判真项原来要写的问题、人群、产品诊断等落进 brief 对应段，证据路径不写进 brief；conflict 项不交用户（第 5 节）。
  - 第 4 节方向审：`submit-card` 之后照卡里「## 给用户的摘要」和 `brief-context` 写 brief，再交用户；卡缺这一节 submit-card 会拒，`tell <T> --resume` 叫 worker 补。
  - 第 5 节冲突行：代码面冲突（`conflict`）一律你定，所有票都算，`answer <Qn> "<决定>" --as-router`；外部 session 撞锁的必须带 `--notice "<一行：哪个 session、哪块代码、和哪件事撞了、你怎么处理的>"`；worker 越界的静默处理。
  - 第 8 节：「每条 ≤ 100 字」改为「要用户回的事交 brief 原文（长度由 `router.py brief` 保证），其余汇报照旧精简」；「给用户的汇报」第 2 点同步改；加一条：知会（`status` 的「知会（不用回）」）照抄给用户，不要他回。

- [ ] **Step 1: 写失败测试**（`test_docs.py`，用现有 `_section`）

```python
def test_skill_brief_protocol():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    s1, s2, s4, s5, s8 = (_section(text, h) for h in ("1.", "2.", "4.", "5.", "8."))
    assert "[待补背景]" in s1 and "brief-context" in s1 and "router.py brief" in s1
    rows = {m.group(1): line for line in s2.splitlines() for m in [re.match(r"^\|\s*`([a-z_]+)`", line)] if m}
    assert "≤ 100 字" not in rows["new_queue"] and "router.py brief" in rows["new_queue"]
    assert "给用户的摘要" in s4 and "router.py brief" in s4
    assert "--notice" in s5 and "所有票" in s5
    assert "每条 ≤ 100 字" not in s8 and "brief" in s8 and "知会" in s8
```

- [ ] **Step 2: 跑 `tests/router/test_docs.py`，确认失败**
- [ ] **Step 3: 改 SKILL.md**（`test_docs_reference_only_existing_subcommands` 会检查文中提到的子命令都存在：`brief`、`brief-context` 在 Task 2、3 已加）
- [ ] **Step 4: 跑全套，确认通过**
- [ ] **Step 5: 提交** `git commit -m "docs(router): brief protocol in SKILL.md"`

---

### Task 9: 收尾验证

- [ ] **Step 1:** 跑全套 `python3 -m pytest tests/router -q -p no:cacheprovider`，Expected：全过，数量 = 基线 + 新增。
- [ ] **Step 2:** 用 aifriends 的真实状态做只读冒烟：`cp ~/works/viber-code/aifriends/.claude/router/state.json <scratch>/proj/.claude/router/` 加最小 config（照 `tests/router/test_router_cli.py` 的 `proj` 夹具），在 worktree 的 `router.py --root <scratch>/proj status` 和 `status --json` 下：不崩；35 项显示为 `[待补背景]` 或 `[router 处理]`；Q696 能被认作外部撞锁项。**不对 live 的 aifriends 目录跑任何写命令。**
- [ ] **Step 3:** `git log --oneline router/product-play..HEAD` 列出本分支提交，交给用户；不推送。
