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
