"""群里 @ 机器人：默认关；机主 @ 的结果回群里，别人 @ 的私聊机主。夹具全是合成的。"""
import json

import pytest

import lark_api
import listener
import parse
import store
from test_relay_cli import OK_REPLY, fake_http, reply_args, run  # noqa: F401

NOW = 1700000000000
BOT = "ou_bot"


class Api:
    def __init__(self, **errors):
        self.errors, self.replies, self.calls = errors, [], []
        self.before = [msg("om_a", "ou_li", at=NOW - 2000, text="staging 又 401 了", mentions=()),
                       msg("om_b", "ou_owner", at=NOW - 1000, text="长" * 600, mentions=())]
        self.chat_msgs, self.quoted = {}, None

    def _do(self, name, value):
        self.calls.append(name)
        if name in self.errors:
            raise lark_api.LarkError(self.errors[name], "x")
        return value

    def bot_open_id(self): return self._do("bot", BOT)
    def chat_name(self, c): return self._do("name", "发版群")
    def chat_member_names(self, c): return self._do("members", {"ou_li": "小李", "ou_owner": "老板"})
    def messages_before(self, c, mid, ms, n): return self._do("before", self.before)
    def get_message(self, mid): return self._do("get", self.quoted)
    def list_chats(self): return self._do("chats", [{"chat_id": c, "name": c} for c in self.chat_msgs])
    def message_image(self, mid, key): return self._do("image", (b"\x89PNG\r\n\x1a\nx", "image/png"))

    def list_chat_messages(self, c, start, chat_type="p2p"):
        self.start = start
        return self._do("list", self.chat_msgs.get(c, []))

    def reply_text(self, mid, text):
        self.replies.append((mid, text))
        return "om_r"


def msg(mid, sender="ou_owner", at=NOW, text="@机器人 看下", mentions=(BOT,), parent=None, sender_type="user"):
    return {"message_id": mid, "chat_id": "oc_g", "chat_type": "group", "sender_open_id": sender,
            "sender_type": sender_type, "create_time": str(at), "root_id": None, "parent_id": parent, "kind": "text",
            "text": text, "mention_ids": list(mentions)}


@pytest.fixture(autouse=True)
def fresh():
    listener._bot.clear()
    listener._group_backfill.clear()
    store.write_json(store.OWNER, {"open_id": "ou_owner", "chat_id": "oc_p", "bound_at": NOW - 60_000})


@pytest.fixture
def on():
    store.write_json(store.GROUPS, {"enabled_at": NOW - 50_000})
    store.heartbeat(store.CONSUMER)


def test_off_by_default_never_touches_groups():
    api = Api()
    assert listener.handle(msg("om_1"), api) == "dropped_not_p2p"
    assert listener.backfill_groups(api) == 0
    assert api.calls == [] and store.read_inbox() == []


def test_owner_mention_is_stored_with_context(on):
    api = Api()
    assert listener.handle(msg("om_1"), api) == "stored"
    [e] = store.read_inbox()
    assert e["from_owner"] is True and e["sender"] == "老板" and e["chat_name"] == "发版群" and e["group_errors"] == []
    assert e["context"][0] == {"sender": "小李", "text": "staging 又 401 了"}
    assert len(e["context"][1]["text"]) == listener.CONTEXT_CHARS + 1
    assert "mention_ids" not in e
    assert listener.handle(msg("om_1"), api) == "duplicate"


@pytest.mark.parametrize("mentions", [(), ("ou_li",), ("all",)])
def test_not_mentioned_is_neither_read_nor_logged(on, mentions, relay_home):
    api = Api()
    assert listener.handle(msg("om_1", mentions=mentions), api) == "dropped_not_mentioned"
    assert store.read_inbox() == [] and set(api.calls) <= {"bot"}
    assert not (relay_home / "logs" / "listener.log").exists()


def test_other_bots_in_group_are_ignored(on, relay_home):
    assert listener.handle(msg("om_1", sender_type="app"), Api()) == "dropped_not_user"
    assert store.read_inbox() == [] and not (relay_home / "logs" / "listener.log").exists()


def test_other_people_are_marked_and_never_answered_in_group():
    store.write_json(store.GROUPS, {"enabled_at": NOW})          # 总管不在线
    api = Api()
    assert listener.handle(msg("om_1", "ou_li"), api) == "stored"
    assert store.read_inbox()[0]["from_owner"] is False and api.replies == []
    assert listener.handle(msg("om_2"), api) == "stored_offline_notified"
    assert [m for m, _ in api.replies] == ["om_2"]


def test_other_people_replying_do_not_join_the_owners_task(on):
    api = Api()
    listener.handle(msg("om_1"), api)
    listener.handle(msg("om_2", "ou_li", parent="om_1"), api)
    listener.handle(msg("om_3", parent="om_2"), api)
    a, b, c = store.read_inbox()
    assert b["followup_of"] is None and b["related_to"] == a["id"]
    assert c["followup_of"] == b["id"]                          # 机主回复别人那条说「处理一下」：算那件事的追问


def test_missing_permissions_keep_the_message(on):
    api = Api(name=99991672, members=99991672, before=230027)
    assert listener.handle(msg("om_1"), api) == "stored"
    e = store.read_inbox()[0]
    assert e["sender"] == "机主" and e["context"] == []
    assert e["group_errors"] == ["群名：无权限 im:chat:readonly", "人名：无权限 im:chat:readonly", "前文：无权限 im:message.group_msg"]


def test_quoted_message_and_its_image(on):
    api = Api()
    api.quoted = {**msg("om_q", "ou_li", text="[图片]"), "image_keys": ["img_1"]}
    listener.handle(msg("om_1", parent="om_q"), api)
    q = store.read_inbox()[0]["quoted"]
    assert q["sender"] == "小李" and q["images"][0].endswith("om_q.png")


def test_group_message_cannot_bind_owner(on):
    store.write_json(store.OWNER, {"pending": True})
    assert listener.handle(msg("om_1", "ou_li"), Api()) == "dropped_not_owner"
    assert store.read_json(store.OWNER, {}) == {"pending": True}


def test_backfill_picks_up_missed_mentions_only(on):
    api = Api()
    api.chat_msgs = {"oc_g": [msg("om_1"), msg("om_2", mentions=()), msg("om_3", "ou_li"), msg("om_4", sender_type="app")]}
    assert listener.backfill_groups(api, now_ms=NOW) == 2
    assert api.start == NOW - 50_000                             # 不看打开之前的
    assert listener.backfill_groups(api, now_ms=NOW) == 0


@pytest.mark.parametrize("code,again", [(-1, True), (99991672, False)])
def test_backfill_retries_network_errors_only(on, code, again):
    listener.backfill_groups(Api(chats=code), now_ms=NOW)
    assert listener._group_backfill.is_set() is again


def test_unknown_bot_id_is_retried_by_backfill(on):
    api = Api(bot=-1)
    assert listener.handle(msg("om_1"), api) == "dropped_bot_unknown"
    assert listener._group_backfill.is_set()


def test_mention_ids_from_both_shapes():
    ev = {"message": {"chat_type": "group", "message_type": "text", "content": "{}",
                      "mentions": [{"key": "@_user_1", "id": {"open_id": BOT}, "name": "b"}]}}
    it = {"msg_type": "text", "mentions": [{"key": "@_user_1", "id": BOT, "id_type": "open_id"}]}
    assert parse.normalize(ev)["mention_ids"] == [BOT] == parse.normalize_listed(it, "group")["mention_ids"]


def http_api(responses):
    calls = []

    def http(method, url, headers, body):
        if "tenant_access_token" in url:
            return {"code": 0, "tenant_access_token": "t", "expire": 7200}
        calls.append(url)
        return responses[len(calls) - 1]
    return lark_api.Lark("a", "s", http=http), calls


def test_api_shapes():
    item = lambda i, at, **k: {"message_id": i, "msg_type": "text", "create_time": str(at), "body": {"content": '{"text":"x"}'},
                               "sender": {"id": "ou_li", "id_type": "open_id", "sender_type": "user"}, **k}
    api, calls = http_api([
        {"code": 0, "bot": {"open_id": BOT}},
        {"code": 0, "data": {"items": [item("late", NOW + 1), item("me", NOW), item("b", NOW - 1), item("gone", NOW - 2, deleted=True),
                                       item("a", NOW - 3)]}},
        {"code": 0, "data": {"items": [{"member_id": "u1", "name": "甲"}], "has_more": True, "page_token": "p"}},
        {"code": 0, "data": {"items": [{"member_id": "u2", "name": "乙"}]}}])
    assert api.bot_open_id() == BOT
    assert [m["message_id"] for m in api.messages_before("oc_g", "me", NOW, 20)] == ["a", "b"]
    assert api.chat_member_names("oc_g") == {"u1": "甲", "u2": "乙"} and "page_token=p" in calls[-1]


# ---- 回到哪里 ----

def stored(mid, mine=True, parent=None, chat="group"):
    m = {**msg(mid, "ou_owner" if mine else "ou_li", parent=parent), "chat_type": chat}
    m.pop("mention_ids")
    return store.append_message({**m, "from_owner": mine} if chat == "group" else m)


@pytest.mark.parametrize("mine,kind,where", [(True, "result", "group"), (True, "dispatch", "group"), (True, "ask", "private"),
                                             (True, "stuck", "private"), (False, "result", "private"), (False, "ask", "private")])
def test_reply_destination(fake_http, mine, kind, where):                   # noqa: F811
    stored("om_1", mine)
    code, [o] = run(*reply_args(kind=kind, title="发版群：401"), env=fake_http([OK_REPLY]))
    assert code == 0 and o["where"] == where
    [c] = fake_http.calls()
    if where == "group":
        assert c["url"].endswith("/messages/om_1/reply")
    else:
        assert "receive_id_type=chat_id" in c["url"] and c["body"]["receive_id"] == "oc_p"


@pytest.mark.parametrize("line", ["处理方：kl-router", "要你定：上不上", "交给 kl-router 处理"])
def test_internal_lines_stay_out_of_the_group(fake_http, line):             # noqa: F811
    stored("om_1")
    code, [o] = run(*reply_args(title="发版群：401", lines=("结论：好了", line)), env=fake_http([OK_REPLY]))
    assert code == 2 and line in o["error"] and fake_http.calls() == []


def test_result_returns_to_group_after_private_answer():
    stored("om_1")
    store.add_bot_msg("R1", "om_ask")
    stored("om_2", parent="om_ask", chat="p2p")
    assert run("task", "get", "R1")[1][0]["latest"] == "R1"


def test_result_stays_private_when_owner_approved_someone_elses_ask():
    stored("om_1", mine=False)
    store.add_bot_msg("R1", "om_ask")
    stored("om_2", parent="om_ask", chat="p2p")
    assert run("task", "get", "R1")[1][0]["latest"] == "R2"


def test_groups_switch():
    assert run("groups", "show")[1][0]["groups"] is False
    first = run("groups", "on")[1][0]["enabled_at"]
    assert run("groups", "on")[1][0]["enabled_at"] == first and run("status")[1][0]["groups"] is True
    assert run("groups", "off")[1][0]["groups"] is False
