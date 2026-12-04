"""决策摘要（brief）：校验、渲染、指纹、知会。夹具全是合成文本。"""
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


def test_reply_error_points_to_own_qid():
    errs = brief.validate(ITEM, {**OK, "reply": "「T209 同意」"})
    assert any("T209" in e and "Q875" in e for e in errs), errs
