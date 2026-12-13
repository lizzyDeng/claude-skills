"""listener.handle / backfill：假 api 对象。夹具全是合成的。"""
import pytest

import lark_api
import listener
import store

OFFLINE = "已存下，总管不在线，回来后处理"


class FakeApi:
    def __init__(self, merged=None, names=None, merged_error=False, listed=None, list_error=False, images=None):
        self.images = images or {}                       # image_key → (bytes, content_type) 或要抛的异常
        self.image_calls = []
        self.replies = []
        self.merged = merged or []
        self.names = names or {}
        self.merged_error = merged_error
        self.listed = listed or []
        self.list_error = list_error
        self.list_calls = []
        self.merged_calls = 0

    def reply_text(self, message_id, text):
        self.replies.append((message_id, text))
        return f"om_bot{len(self.replies)}"

    def merged_items(self, message_id):
        self.merged_calls += 1
        if self.merged_error == "boom":
            raise RuntimeError("unexpected")
        if self.merged_error:
            raise lark_api.LarkError(99991672, "no permission")
        return self.merged

    def user_names(self, ids):
        return {i: n for i, n in self.names.items() if i in ids}

    def message_image(self, message_id, key):
        self.image_calls.append((message_id, key))
        r = self.images.get(key, (b"\x89PNG\r\n\x1a\nfake", "image/png"))
        if isinstance(r, BaseException):
            raise r
        return r

    def list_chat_messages(self, chat_id, start_ms):
        self.list_calls.append((chat_id, start_ms))
        if self.list_error:
            raise lark_api.LarkError(99991672, "no permission")
        return self.listed


def m(mid, sender="ou_owner", chat_type="p2p", kind="text", text="帮看下 staging 401", sender_type="user",
      create_time="1700000000000"):
    return {"message_id": mid, "chat_id": "oc_p", "chat_type": chat_type, "sender_open_id": sender,
            "sender_type": sender_type, "create_time": create_time, "root_id": None, "parent_id": None,
            "kind": kind, "text": text}


NOW_MS = 1700000000000 + 3600_000


@pytest.fixture
def owner():
    store.write_json(store.OWNER, {"open_id": "ou_owner", "chat_id": "oc_p", "bound_at": 1700000000000 - 60_000})


@pytest.fixture
def online():
    store.heartbeat(store.CONSUMER)


def test_group_message_dropped_silently(owner, online):
    api = FakeApi()
    assert listener.handle(m("om_g", chat_type="group"), api) == "dropped_not_p2p"
    assert api.replies == [] and store.read_inbox() == []


def test_bot_or_app_sender_dropped(owner, online):
    api = FakeApi()
    assert listener.handle(m("om_x", sender_type="app"), api) == "dropped_not_p2p"
    assert store.read_inbox() == []


def test_stranger_dropped_silently(owner, online):
    api = FakeApi()
    assert listener.handle(m("om_s", sender="ou_stranger"), api) == "dropped_not_owner"
    assert api.replies == [] and store.read_inbox() == []


def test_unbound_drops_everything(online):
    api = FakeApi()
    assert listener.handle(m("om_s"), api) == "dropped_not_owner"
    assert api.replies == [] and store.read_inbox() == []


def test_bind_records_pending_confirm():
    store.write_json(store.OWNER, {"pending": True})
    api = FakeApi()
    assert listener.handle(m("om_b", sender="ou_me"), api) == "bind_pending_confirm"
    assert store.read_json(store.OWNER, {}) == {"pending_confirm": "ou_me", "chat_id": "oc_p"}
    assert api.replies == [("om_b", "收到绑定请求，请在终端运行 relay.py bind --confirm")]
    assert store.read_inbox() == []


def test_owner_message_stored(owner, online):
    api = FakeApi()
    assert listener.handle(m("om_1"), api) == "stored"
    [e] = store.read_inbox()
    assert (e["id"], e["text"]) == ("R1", "帮看下 staging 401")


def test_duplicate_event(owner, online):
    api = FakeApi()
    assert listener.handle(m("om_1"), api) == "stored"
    assert listener.handle(m("om_1"), api) == "duplicate"
    assert len(store.read_inbox()) == 1


def test_offline_notice_when_consumer_stale(owner):
    api = FakeApi()
    assert listener.handle(m("om_1"), api) == "stored_offline_notified"
    assert api.replies == [("om_1", OFFLINE)]
    store.heartbeat(store.CONSUMER)
    assert listener.handle(m("om_2"), api) == "stored"
    assert len(api.replies) == 1


def test_merge_forward_expanded_with_names(owner, online):
    api = FakeApi(merged=[{"sender_open_id": "ou_w", "text": "401 了"}, {"sender_open_id": "ou_z", "text": "急"}],
                  names={"ou_w": "小王"})
    assert listener.handle(m("om_m", kind="merge_forward", text="[合并转发]"), api) == "stored"
    [e] = store.read_inbox()
    assert e["items"] == [{"sender": "小王", "text": "401 了"}, {"sender": "某人", "text": "急"}]
    assert e["text"] == "[合并转发]"


def test_merge_forward_fetch_failure_marked(owner, online):
    api = FakeApi(merged_error=True)
    assert listener.handle(m("om_m", kind="merge_forward", text="[合并转发]"), api) == "stored"
    [e] = store.read_inbox()
    assert e["items"] == [] and e["text"] == "[合并转发]（子消息拉取失败）"


def test_backfill_skips_already_stored(owner, online):
    listener.handle(m("om_1", create_time="1700000000000"), FakeApi())
    api = FakeApi(listed=[m("om_1", create_time="1700000000000"), m("om_2", create_time="1700000005000"),
                          m("om_bot", sender="ou_app", sender_type="app")])
    assert listener.backfill(api, now_ms=NOW_MS) == 1
    assert [e["message_id"] for e in store.read_inbox()] == ["om_1", "om_2"]


def test_backfill_window_starts_at_bind_or_24h(owner):
    api = FakeApi()
    listener.backfill(api, now_ms=NOW_MS)
    assert api.list_calls == [("oc_p", 1700000000000 - 60_000)]          # 绑定之前的不补（绑定那句不算）
    later = NOW_MS + 3 * 86400_000
    listener.backfill(api, now_ms=later)
    assert api.list_calls[-1] == ("oc_p", later - 86400_000)             # 最多往回看 24 小时


def test_backfill_needs_bound_owner():
    api = FakeApi()
    assert listener.backfill(api, now_ms=NOW_MS) == 0
    store.write_json(store.OWNER, {"pending": True})
    assert listener.backfill(api, now_ms=NOW_MS) == 0 and api.list_calls == []


def test_backfill_permission_error_returns_zero(owner, online):
    listener.handle(m("om_1"), FakeApi())
    assert listener.backfill(FakeApi(list_error=True), now_ms=NOW_MS) == 0


def test_backfill_survives_bad_message(owner, online):
    api = FakeApi(merged_error="boom",
                  listed=[m("om_bad", kind="merge_forward", text="[合并转发]"), m("om_ok")])
    assert listener.backfill(api, now_ms=NOW_MS) == 1                      # 一条坏的不挡后面的，也不让进程崩
    assert [e["message_id"] for e in store.read_inbox()] == ["om_ok"]


def test_duplicate_merge_forward_not_reexpanded(owner, online):
    api = FakeApi(merged=[{"sender_open_id": "ou_w", "text": "x"}])
    listener.handle(m("om_m", kind="merge_forward", text="[合并转发]"), api)
    assert listener.handle(m("om_m", kind="merge_forward", text="[合并转发]"), api) == "duplicate"
    assert api.merged_calls == 1                                         # 补齐每 5 分钟一次，不能每次重拉子消息


def test_watchdog_step():
    st = {}
    assert listener.watchdog_step(st, True, 1000.0) == "heartbeat"
    assert listener.watchdog_step(st, False, 1010.0) == "wait"
    assert listener.watchdog_step(st, False, 1010.0 + 299) == "wait"
    assert listener.watchdog_step(st, True, 1400.0) == "heartbeat"      # 连回来了：重新计时
    assert listener.watchdog_step(st, False, 1500.0) == "wait"
    assert listener.watchdog_step(st, False, 1800.0) == "exit"          # 断了 5 分钟：退出让 launchd 重启


def test_log_has_no_message_text(owner, online):
    listener.handle(m("om_1", text="机密正文xyz-42"), FakeApi())
    listener.handle(m("om_s", sender="ou_stranger", text="陌生人正文abc-7"), FakeApi())
    log = (store.home() / "logs" / "listener.log").read_text()
    assert "om_1" in log and "stored" in log
    assert "机密正文xyz-42" not in log and "陌生人正文abc-7" not in log


# ---- hc 叫醒：总管跑在 Herdr 里时，listener 用 hc send 推一句固定的话，替掉 Monitor + cron 心跳 ----
# 11-24 两次：Monitor 到期的通知叫不醒空闲的总管，用户在终端打「？」才续上。hc send 等于替用户打字，空闲也会醒。

@pytest.fixture
def fake_hc(tmp_path, monkeypatch):
    """假 hc：每次调用的参数一行记进 hc.log；get 按 FAKE_HC_STATE 回（missing = 找不到，退出 3），send 按 FAKE_HC_SEND_RC 退出。"""
    log = tmp_path / "hc.log"
    exe = tmp_path / "hc"
    exe.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_HC_LOG"\n'
                   'if [ "$1" = get ]; then [ "$FAKE_HC_STATE" = missing ] && exit 3; '
                   'printf \'{"state": "%s"}\\n\' "$FAKE_HC_STATE"; exit 0; fi\n'
                   'if [ "$1" = send ]; then exit "${FAKE_HC_SEND_RC:-0}"; fi\n')
    exe.chmod(0o755)
    monkeypatch.setenv("LARK_RELAY_HC", str(exe))
    monkeypatch.setenv("FAKE_HC_LOG", str(log))
    monkeypatch.setenv("FAKE_HC_STATE", "live")
    return log


@pytest.fixture
def in_herdr():
    store.write_json(store.DISPATCHER, {"name": "aon-plugin-73", "terminal": "t9"})


def sends(log):
    return [l for l in log.read_text().splitlines() if l.startswith("send ")] if log.exists() else []


def test_wake_pings_dispatcher_terminal_with_fixed_text(fake_hc, in_herdr):
    store.append_message(m("om_1", text="机密正文xyz-42"))
    assert listener.wake() == "woke"
    [line] = sends(fake_hc)
    assert line.startswith("send t9 【lark-relay】") and "feed" in line     # 只叫它去跑 relay feed
    assert "机密正文xyz-42" not in line                                      # 原文不进终端：hc send 等于用户本人打字


def test_wake_without_terminal_does_nothing(fake_hc):
    store.write_json(store.DISPATCHER, {"name": "aon-plugin-73"})          # 总管不在 Herdr 里：照旧走 Monitor
    assert listener.wake() == "no_terminal"
    assert sends(fake_hc) == []


@pytest.mark.parametrize("rc,result", [(9, "blocked"), (3, "offline"), (11, "offline"), (1, "failed")])
def test_wake_reports_why_send_failed(fake_hc, in_herdr, monkeypatch, rc, result):
    monkeypatch.setenv("FAKE_HC_SEND_RC", str(rc))
    assert listener.wake() == result


def test_handle_dispatcher_in_herdr_requests_wake_instead_of_offline_reply(owner, fake_hc, in_herdr, monkeypatch):
    calls = []
    monkeypatch.setattr(listener, "request_wake", lambda: calls.append(1))
    api = FakeApi()
    assert listener.handle(m("om_1"), api) == "stored"                     # 没挂 Monitor（没有消费心跳）也算在线
    assert api.replies == [] and calls == [1]


@pytest.mark.parametrize("state", ["missing", "finished"])
def test_handle_dispatcher_terminal_gone_replies_offline(owner, fake_hc, in_herdr, monkeypatch, state):
    monkeypatch.setenv("FAKE_HC_STATE", state)
    calls = []
    monkeypatch.setattr(listener, "request_wake", lambda: calls.append(1))
    api = FakeApi()
    assert listener.handle(m("om_1"), api) == "stored_offline_notified"
    assert api.replies == [("om_1", OFFLINE)] and calls == []


def test_request_wake_coalesces_a_burst_into_one_ping(fake_hc, in_herdr, monkeypatch):
    monkeypatch.setattr(listener, "COALESCE_S", 0.2)
    for _ in range(3):                                                     # 补齐一次存下好几条
        listener.request_wake()
    listener._waker.join(5)
    assert len(sends(fake_hc)) == 1


def test_reping_due():
    assert not listener.reping_due(pending=0, last_ping=None, now=1000.0)
    assert listener.reping_due(pending=2, last_ping=None, now=1000.0)      # listener 刚重启、还有没处理的
    assert not listener.reping_due(pending=2, last_ping=1000.0 - 299, now=1000.0)
    assert listener.reping_due(pending=2, last_ping=1000.0 - 300, now=1000.0)   # 5 分钟还没 ack：再叫一次


# ---- 图片：存下这条之前拉到 <home>/media/，路径写进 feed 那一行；拉不到就写原因，消息照存 ----

import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

import parse  # noqa: E402
import relay  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"p" * 64
TOKEN = "tok-never-logged-123"


def image_event(mid="om_img1", msg_type="image", content=None):
    """合成的 im.message.receive_v1 event：机主私聊发来一张图。"""
    return {"sender": {"sender_id": {"open_id": "ou_owner"}, "sender_type": "user"},
            "message": {"message_id": mid, "chat_id": "oc_p", "chat_type": "p2p", "message_type": msg_type,
                        "create_time": "1700000000000",
                        "content": content or json.dumps({"image_key": "img_v3_a"})}}


class Resp:
    def __init__(self, data, ctype):
        self.headers = {"Content-Type": ctype, "Content-Length": str(len(data))}
        self._buf = io.BytesIO(data)

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def real_api(monkeypatch):
    """真的 lark_api.Lark：token 走假 http，下载走假 urlopen（按顺序取 queue 里的应答 / 异常）。"""
    queue = []

    def fake_urlopen(req, timeout=None):
        assert "/resources/" in req.full_url and req.full_url.endswith("?type=image")
        r = queue.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    api = lark_api.Lark("cli_x", "sec", http=lambda *a: {"code": 0, "tenant_access_token": TOKEN, "expire": 7200})
    api.queue = queue
    return api


def media():
    return store.home() / "media"


def feed_lines(capsys):
    capsys.readouterr()
    assert relay.main(["feed"]) == 0
    return [json.loads(l) for l in capsys.readouterr().out.splitlines()]


def test_image_downloaded_and_path_on_feed_line(owner, online, real_api, capsys):
    real_api.queue.append(Resp(PNG, "image/png"))
    assert not media().exists()
    assert listener.handle(parse.normalize(image_event()), real_api) == "stored"
    path = media() / "om_img1.png"
    assert path.read_bytes() == PNG
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    [line] = feed_lines(capsys)
    assert line["text"] == f"[图片 {path}]" and line["images"] == [str(path)]
    assert line["msg_type"] == "image" and "image_keys" not in line
    assert TOKEN not in (store.home() / "logs" / "listener.log").read_text()


def test_image_permission_error_keeps_message_with_reason(owner, online, real_api, capsys):
    body = {"code": 99991672, "msg": "Access denied. One of the following scopes is required: [im:resource]"}
    real_api.queue.append(urllib.error.HTTPError("https://x", 400, "Bad Request", {},
                                                 io.BytesIO(json.dumps(body).encode())))
    assert listener.handle(parse.normalize(image_event()), real_api) == "stored"
    [line] = feed_lines(capsys)
    assert line["text"] == "[图片，下载失败：无权限 im:resource]" and line["images"] == []
    assert not list(media().glob("om_img1*"))
    log = (store.home() / "logs" / "listener.log").read_text()
    assert '"image_failed"' in log and "99991672" in log


def test_image_timeout_keeps_message_with_reason(owner, online, real_api, capsys):
    real_api.queue.append(TimeoutError("timed out"))
    assert listener.handle(parse.normalize(image_event()), real_api) == "stored"
    [line] = feed_lines(capsys)
    assert line["text"] == "[图片，下载失败：超时 15 秒]" and line["images"] == []


def test_post_images_fill_each_placeholder(owner, online):
    content = json.dumps({"title": "", "content": [
        [{"tag": "text", "text": "看这两张 "}, {"tag": "img", "image_key": "img_1"}],
        [{"tag": "img", "image_key": "img_2"}]]})
    api = FakeApi(images={"img_1": (b"\xff\xd8\xffjpeg", "image/jpeg"),
                          "img_2": lark_api.LarkError(99991672, "scope required")})
    assert listener.handle(parse.normalize(image_event("om_p", "post", content)), api) == "stored"
    [e] = store.read_inbox()
    p1 = media() / "om_p-1.jpg"
    assert e["text"] == f"看这两张 [图片 {p1}]\n[图片，下载失败：无权限 im:resource]"
    assert e["images"] == [str(p1)] and p1.exists()


def test_literal_placeholder_text_does_not_misplace_paths():
    assert listener._fill_images("我打了[图片]几个字\n[图片]", ["A"]) == "我打了[图片]几个字\n[图片]\nA"
    assert listener._fill_images("[图片]", ["A"]) == "A"


def test_backfill_does_not_redownload_images(owner, online):
    api = FakeApi()
    msg = parse.normalize(image_event())
    listener.handle(msg, api)
    api.listed = [parse.normalize(image_event())]
    listener.backfill(api, now_ms=NOW_MS)
    assert len(api.image_calls) == 1                                    # 补齐每 5 分钟一次：去重之后才拉


def test_image_filename_built_from_message_id_only(owner, online):
    api = FakeApi(images={"img_v3_a": (b"RIFF\x00\x00\x00\x00WEBPdata", "image/webp")})
    listener.handle(parse.normalize(image_event("om_../../evil")), api)
    [e] = store.read_inbox()
    [p] = e["images"]
    assert os.path.dirname(p) == str(media()) and os.path.basename(p) == "om_______evil.webp"


def test_image_ext_from_content_type_then_magic():
    assert listener.image_ext("image/jpeg; charset=binary", b"") == ".jpg"
    assert listener.image_ext("application/octet-stream", PNG) == ".png"
    assert listener.image_ext("application/octet-stream", b"\xff\xd8\xff..") == ".jpg"
    assert listener.image_ext("", b"GIF89a..") == ".gif"
    assert listener.image_ext("", b"????") == ".bin"


@pytest.mark.parametrize("err,reason", [
    (RuntimeError("boom"), "RuntimeError"),
    (lark_api.LarkError(lark_api.TOO_LARGE, "big"), "超过 20 MB"),
    (lark_api.LarkError(-1, "dns"), "网络错误"),
    (lark_api.LarkError(234003, "file not in msg"), "lark 234003"),
])
def test_any_download_failure_still_stores_message(owner, online, err, reason):
    api = FakeApi(images={"img_v3_a": err})
    assert listener.handle(parse.normalize(image_event()), api) == "stored"
    [e] = store.read_inbox()
    assert e["text"] == f"[图片，下载失败：{reason}]" and e["images"] == []


def test_media_path_unusable_still_stores_message(owner, online):
    store.home()
    media().write_text("not a dir")                                     # 磁盘这边出错也不丢消息
    assert listener.handle(parse.normalize(image_event()), FakeApi()) == "stored"
    [e] = store.read_inbox()
    assert e["text"].startswith("[图片，下载失败：") and e["images"] == []


def test_attach_images_crash_still_stores_message(owner, online, monkeypatch):
    monkeypatch.setattr(listener, "_attach_images", lambda msg, api: 1 / 0)
    assert listener.handle(parse.normalize(image_event()), FakeApi()) == "stored"
    [e] = store.read_inbox()
    assert e["text"] == "[图片，下载失败：ZeroDivisionError]" and "image_keys" not in e
