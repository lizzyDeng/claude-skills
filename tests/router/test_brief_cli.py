"""决策摘要（brief）的命令层：brief / brief-context / status / answer --notice。夹具全是合成文本。"""
import json

from test_router_cli import proj, seed, _write_state  # noqa: F401  (proj 是 fixture)

CARD_OK = {"title": "确认方案：周报口径拆成三项", "problem": "周报把三种口径算成一个数，结论对不上",
           "impact": "无", "plan": "拆成三项分别统计；加口径版本号", "cost": "约半天，不花钱",
           "recommend": "同意", "reply": "「Q1 同意」/「Q1 驳回：…」"}


def _q(proj, kind, summary="T1 方向卡 v1：周报口径", **kw):
    s = seed(proj, T1=("await_card", ["a"], {"title": "周报口径",
                                             "card": {"path": str(proj.home / "cards" / "T1.md")}}))
    s["queue"] = [{"id": "Q1", "ticket": "T1", "kind": kind, "summary": summary, "created_at": "t",
                   "notified_at": "t", **kw}]
    s["seq"]["queue"] = 1
    _write_state(proj, s)
    return s


def _put(proj, data, name="b.json"):
    p = proj.tmp / name
    p.write_text(json.dumps(data, ensure_ascii=False))
    return str(p)


def test_brief_writes_and_status_json_shows_it(proj):
    _q(proj, "card")
    out = proj.out("brief", "Q1", "--from", _put(proj, CARD_OK))
    assert out["text"].startswith("Q1 · ") and out["text"].endswith("cards/T1.md")
    item = proj.out("status", "--json")["queue"][0]
    assert item["brief"]["title"] == CARD_OK["title"] and item["brief_text"] == out["text"]
    assert item["brief_stale"] is False and proj.state()["queue"][0]["brief"]["basis"] == item["basis"]


def test_brief_rewrite_overwrites(proj):
    _q(proj, "card")
    proj.out("brief", "Q1", "--from", _put(proj, CARD_OK))
    proj.out("brief", "Q1", "--from", _put(proj, {**CARD_OK, "title": "确认方案：第二版"}))
    item = proj.out("status", "--json")["queue"][0]
    assert item["brief"]["title"] == "确认方案：第二版" and item["brief_text"].startswith("Q1 · 确认方案：第二版")


def test_brief_rejects_bad_and_leaves_item_untouched(proj):
    _q(proj, "card")
    r = proj.run("brief", "Q1", "--from", _put(proj, {**CARD_OK, "problem": "解锁 T197"}), check=False)
    assert r.returncode == 1 and "T197" in r.stdout and "brief" not in proj.state()["queue"][0]


def test_brief_rejects_malformed_file(proj):
    _q(proj, "card")
    for raw in ("{not json", "[1, 2]", '{"title": 3}'):
        p = proj.tmp / "b.json"
        p.write_text(raw)
        assert proj.run("brief", "Q1", "--from", str(p), check=False).returncode == 1, raw
    assert proj.run("brief", "Q1", "--from", str(proj.tmp / "missing.json"), check=False).returncode == 1
    assert "brief" not in proj.state()["queue"][0]


def test_brief_rejects_unknown_qid_and_conflict(proj):
    _q(proj, "conflict")
    assert proj.run("brief", "Q1", "--from", _put(proj, CARD_OK), check=False).returncode == 1
    assert proj.run("brief", "Q9", "--from", _put(proj, CARD_OK), check=False).returncode == 1


def test_brief_goes_stale_when_item_content_changes(proj):
    _q(proj, "card")
    proj.out("brief", "Q1", "--from", _put(proj, CARD_OK))
    s = proj.state()
    s["queue"][0]["summary"] = "变了"
    _write_state(proj, s)
    item = proj.out("status", "--json")["queue"][0]
    assert item["brief"] is None and item["brief_text"] is None and item["brief_stale"] is True


def test_worker_cannot_run_brief(proj):
    _q(proj, "card")
    r = proj.run("brief", "Q1", "--from", _put(proj, CARD_OK), env={"ROUTER_TICKET": "T1"}, check=False)
    assert r.returncode == 2 and "worker 不许调用" in r.stdout


# ---- brief-context ----

SUMMARY_CARD = ("## 方向卡\n**3. 方案方向**\n- 拆 tells 为三项\n**4. 为什么不选另一种做法**\ny\n"
                "**7. 要改的代码面、预估工作量**\n- weekly-report，约半天\n**8. 什么情况下会停**\nz\n")


def _ctx_state(proj, card_text):
    s = seed(proj, T209=("await_card", ["a"], {"title": "周报连错库", "problem": "周报连旧库\n第二行",
                                                 "card": {"path": str(proj.home / "cards" / "T209.md")}}),
             T197=("paused", ["b"], {"title": "开了口但接不住", "problem": "新用户开口后聊不下去\n细节"}))
    s["queue"] = [{"id": "Q1", "ticket": "T209", "kind": "card", "summary": "T209 方向卡 v1：维护（解锁 T197）",
                   "created_at": "t", "notified_at": "t"}]
    s["seq"]["queue"] = 1
    _write_state(proj, s)
    card = proj.home / "cards" / "T209.md"
    card.parent.mkdir(exist_ok=True)
    card.write_text(card_text)


def test_brief_context_translates_other_ticket_numbers(proj):
    _ctx_state(proj, SUMMARY_CARD)
    ctx = proj.out("brief-context", "Q1")
    assert ctx["mentioned"] == {"T197": {"title": "开了口但接不住", "problem": "新用户开口后聊不下去"}}
    assert ctx["required"] == ["title", "problem", "reply", "plan", "cost", "recommend"]
    assert ctx["item"]["id"] == "Q1" and ctx["item"]["basis"] and ctx["ticket"]["title"] == "周报连错库"
    assert ctx["say"]


def test_brief_context_reads_card_summary_section(proj):
    _ctx_state(proj, SUMMARY_CARD + "\n## 给用户的摘要\n问题：甲\n解决什么：乙\n\n## 交卡前自查\n- 已做：x\n")
    card = proj.out("brief-context", "Q1")["card"]
    assert card["summary"].startswith("问题：甲") and "交卡前自查" not in card["summary"]


def test_brief_context_falls_back_to_direction_and_workload(proj):
    _ctx_state(proj, SUMMARY_CARD)
    c = proj.out("brief-context", "Q1")["card"]
    assert "拆 tells" in c["direction"] and "半天" in c["workload"] and "什么情况下会停" not in c["workload"]


def test_brief_context_is_read_only(proj):
    _ctx_state(proj, SUMMARY_CARD)
    before = (proj.home / "state.json").read_text()
    proj.out("brief-context", "Q1")
    assert (proj.home / "state.json").read_text() == before
    assert proj.run("brief-context", "Q9", check=False).returncode == 1


_SAY_CASES = [(k, {}) for k in ("card", "start", "spend", "prod", "handson", "stuck", "direction", "postlaunch",
                                  "verify_problem", "close", "harm", "return")] + \
             [("prod", {"batch": [{"ticket": "T1", "state": "ready"}]})] + \
             [("direction", {"topic": t}) for t in ("base", "retarget", "dispatch", "offrepo", "requeue", "next", "checkout")]


def test_brief_context_say_passes_brief_validation_for_every_kind(proj):
    """brief-context 给的回法照抄进 reply 就能过 brief 校验：只用这一项的 Qn，不带票号。"""
    for kind, kw in _SAY_CASES:
        _q(proj, kind, **kw)
        ctx = proj.out("brief-context", "Q1")
        r = proj.run("brief", "Q1", "--from", _put(proj, {**CARD_OK, "reply": ctx["say"]}), check=False)
        assert r.returncode == 0, (kind, kw, ctx["say"], r.stdout)


def test_brief_context_lists_every_field_with_its_limit(proj):
    _q(proj, "card")
    f = proj.out("brief-context", "Q1")["fields"]
    assert f == {"title": 30, "problem": 150, "impact": 150, "plan": 250, "cost": 150, "recommend": 150, "reply": 150}


# ---- status 文本 ----

def test_status_text_renders_brief_and_marks_missing(proj):
    s = _q(proj, "card")
    s["queue"] += [{"id": "Q2", "ticket": "T1", "kind": "stuck", "summary": "卡住了", "created_at": "t", "notified_at": "t"},
                   {"id": "Q3", "ticket": "T1", "kind": "conflict", "summary": "撞了", "created_at": "t", "notified_at": "t"}]
    s["seq"]["queue"] = 3
    _write_state(proj, s)
    proj.out("brief", "Q1", "--from", _put(proj, CARD_OK))
    txt = proj.run("status").stdout
    assert "  Q1 · 确认方案：周报口径拆成三项" in txt and "  你回：「Q1 同意」" in txt
    assert "  Q2 [待补背景] stuck：卡住了（挡 1 张）" in txt and "  Q3 [router 处理] conflict：撞了" in txt


# ---- 代码面冲突归 router；外部 session 撞锁给用户一行知会 ----

KEY = "/w/t168-base|boyfriend-backend|T1"
NOTICE = "你的 session t168-base 改了 boyfriend-backend，和「缩略图」那件事撞了；已让 worker 等你改完再接着做"


def _conflict(proj, summary="T1：要越界：要改 boyfriend-backend", **kw):
    s = seed(proj, T1=("postlaunch", ["boyfriend-backend"], {"title": "缩略图"}))
    s["queue"] = [{"id": "Q1", "ticket": "T1", "kind": "conflict", "summary": summary, "created_at": "t",
                   "notified_at": "t", **kw}]
    s["seq"]["queue"] = 1
    s["conflicts_reported"] = [KEY]
    _write_state(proj, s)


def test_as_router_answers_conflict_on_legacy_ticket(proj):
    _conflict(proj)
    out = proj.out("answer", "Q1", "等持锁的票放锁再接着做", "--as-router")
    assert out["ok"] and proj.state()["queue"] == [] and proj.state().get("notices", []) == []


def test_external_conflict_requires_valid_notice(proj):
    _conflict(proj, summary="外部 session t168-base 改了 T1 锁着的代码面 boyfriend-backend",
              external="t168-base", conflict_key=KEY)
    for extra in ([], ["--notice", NOTICE + "（T1）"], ["--notice", NOTICE.replace("t168-base", "某个")]):
        r = proj.run("answer", "Q1", "让 worker 等", "--as-router", *extra, check=False)
        assert r.returncode == 1 and proj.state()["queue"][0]["id"] == "Q1", extra
    proj.out("answer", "Q1", "让 worker 等", "--as-router", "--notice", NOTICE)
    n = proj.state()["notices"][0]
    assert (n["key"], n["worktree"], n["text"], n["qid"]) == (KEY, "t168-base", NOTICE, "Q1")
    assert "知会（不用回）：" in proj.run("status").stdout and NOTICE in proj.run("status").stdout
    assert proj.out("status", "--json")["notices"][0]["text"] == NOTICE


def test_legacy_external_conflict_recognised_by_summary(proj):
    _conflict(proj, summary="外部 session t168-base 改了 T1 锁着的代码面 boyfriend-backend")
    assert proj.run("answer", "Q1", "让 worker 等", "--as-router", check=False).returncode == 1
    proj.out("answer", "Q1", "让 worker 等", "--as-router", "--notice", NOTICE)
    assert proj.state()["notices"][0]["key"] == KEY


def test_notice_flag_refused_on_other_items(proj):
    _conflict(proj)                                           # worker 越界的冲突项：不收 --notice
    assert proj.run("answer", "Q1", "x", "--as-router", "--notice", NOTICE, check=False).returncode == 1
    _conflict(proj, summary="外部 session t168-base 改了 T1 锁着的代码面 boyfriend-backend", external="t168-base",
              conflict_key=KEY)                               # 不是 router 代答：不收 --notice
    assert proj.run("answer", "Q1", "x", "--notice", NOTICE, check=False).returncode == 1
    assert proj.state()["queue"][0]["id"] == "Q1"
