#!/usr/bin/env python3
"""常驻监听（launchd 拉起，KeepAlive）：长连接收机器人私聊，只认机主，落进 inbox.jsonl。

- 非私聊、非真人（机器人自己、应用）→ 丢；没绑机主或不是机主 → 丢。都不回复，日志只记 message_id。
- 绑定中（owner.json pending）：第一个发消息的人记成 pending_confirm，回一句让机主去终端确认。
- 合并转发：拉子消息 + 发言人名字（通讯录权限没开就写「某人」）。
- 图片（图片消息、富文本里的图）：存下这条之前拉到 <home>/media/<message_id>[-<第几张>].<扩展名>（扩展名看 Content-Type），
  text 里那张图写成「[图片 <绝对路径>]」，路径另列在 images 里。拉不到（没开 im:resource、超时 15 秒、超过 20 MB……）
  ⇒ 写「[图片，下载失败：原因]」，消息照存。只拉新消息（去重之后），补齐不会反复下载。
- 叫醒总管：总管跑在 Herdr 里（dispatcher.json 有 hc 终端、终端还活着）⇒ 后台线程 hc send 一句固定的话叫它跑
  relay feed（原文不进终端），一阵子只叫一次；叫过 5 分钟还有没 ack 的再叫。不在 Herdr 里 ⇒ 照旧靠 feed --follow。
  起因：11-24 两次 Monitor 到期的通知叫不醒空闲的总管；hc send 等于替用户打字，空闲也会醒。
- 总管不在线（Herdr 里它的终端没了；不在 Herdr 里则看 feed --follow 的消费心跳过期）：引用原消息回一句「已存下」。
- 补齐：启动时、长连接重连后、之后每 5 分钟，拉私聊里「绑定时刻 / 24 小时前」较晚者之后的消息，按 message_id 去重。
  launchd 的进程在 Mac 睡眠时是挂起不是重启，SDK 自己重连不会补，所以不能只在启动时补。
- 看门狗：心跳只在长连接真的连着时写；断开超过 5 分钟就退出，让 launchd 重启（重启也会补齐）。

日志只写 message_id / kind / 结果，不写正文、token、secret。lark-oapi 只在 run_ws 里 import。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lark_api  # noqa: E402
import parse  # noqa: E402
import store  # noqa: E402

STALE_S = 180
HEARTBEAT_S = 10
BACKFILL_EVERY_S = 300
BACKFILL_WINDOW_MS = 24 * 3600 * 1000
DISCONNECT_EXIT_S = 300
COALESCE_S = 1.0          # 补齐一次会存下好几条：攒一下，只叫一次
REPING_S = 300            # 叫过 5 分钟还有没 ack 的：再叫（当时它可能卡在权限框上、正在压缩……）
HC_TIMEOUT_S = 90         # hc send 会等用户在那个终端里没打完的草稿，最长 60 秒
HC_EXIT = {9: "blocked", 3: "offline", 11: "offline"}   # hc 退出码：9 blocked，3 not_found，11 finished
IMAGE_TAG = "[图片]"         # parse 给每张图留的占位
IMAGES_PER_MSG_MAX = 9      # 一条消息最多拉几张（每张最多等 15 秒，都在长连接回调里）
_IMAGE_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/pjpeg": ".jpg",
              "image/gif": ".gif", "image/webp": ".webp", "image/bmp": ".bmp", "image/heic": ".heic",
              "image/heif": ".heif", "image/tiff": ".tiff"}
OFFLINE_TEXT = "已存下，总管不在线，回来后处理"
BIND_TEXT = "收到绑定请求，请在终端运行 relay.py bind --confirm"


def log(event: str, **fields) -> None:
    d = store.home() / "logs"
    d.mkdir(exist_ok=True)
    os.chmod(d, 0o700)
    p = d / "listener.log"
    new = not p.exists()
    line = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "event": event, **fields}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    if new:
        os.chmod(p, 0o600)


def _reply(api, message_id: str, text: str) -> None:
    try:
        api.reply_text(message_id, text)
    except lark_api.LarkError as e:
        log("reply_failed", message_id=message_id, code=e.code)


# ---- hc 叫醒 ----

def _hc() -> str:
    """launchd 给的 PATH 里没有 ~/.local/bin。"""
    return os.environ.get("LARK_RELAY_HC") or shutil.which("hc") or str(Path.home() / ".local" / "bin" / "hc")


def _terminal():
    return store.read_json(store.DISPATCHER, {}).get("terminal")


def wake_text() -> str:
    relay = Path(__file__).resolve().with_name("relay.py")
    return f"【lark-relay】有新消息：跑 LARK_RELAY_HOME={store.home()} python3 {relay} feed，按 lark-relay skill 第 2 节处理。"


def dispatcher_in_herdr() -> bool:
    """总管登记了 hc 终端，而且那个终端还活着。"""
    t = _terminal()
    if not t:
        return False
    try:
        r = subprocess.run([_hc(), "get", t, "--json"], capture_output=True, text=True, timeout=10)
        return r.returncode == 0 and json.loads(r.stdout).get("state") == "live"
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False


def wake() -> str:
    """hc send 一句固定的话。woke / no_terminal / blocked（总管卡在权限框上）/ offline / failed。"""
    t = _terminal()
    if not t:
        return "no_terminal"
    try:
        r = subprocess.run([_hc(), "send", t, wake_text()], capture_output=True, text=True, timeout=HC_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return "failed"
    return "woke" if r.returncode == 0 else HC_EXIT.get(r.returncode, "failed")


_wake_lock = threading.Lock()
_wake_wanted = threading.Event()
_waker = None
_last_ping = None


def request_wake() -> None:
    """不在长连接的回调里等 hc send：交给后台线程。"""
    global _waker
    with _wake_lock:
        _wake_wanted.set()
        if _waker is None:
            _waker = threading.Thread(target=_wake_loop, daemon=True)
            _waker.start()


def _wake_loop() -> None:
    global _waker, _last_ping
    while True:
        time.sleep(COALESCE_S)
        _wake_wanted.clear()
        _last_ping = time.time()
        try:
            result = wake()
        except Exception as e:  # noqa: BLE001  —— 叫醒失败不能把 listener 带挂
            result = type(e).__name__
        log("wake", result=result)
        with _wake_lock:                                  # 退出和 request_wake 拿同一把锁：不会漏掉刚来的请求
            if not _wake_wanted.is_set():
                _waker = None
                return


def reping_due(pending: int, last_ping, now: float) -> bool:
    return pending > 0 and (last_ping is None or now - last_ping >= REPING_S)


_backfill_lock = threading.Lock()


def _expand_merged(msg: dict, api) -> dict:
    try:
        items = api.merged_items(msg["message_id"])
    except lark_api.LarkError as e:
        log("merged_failed", message_id=msg["message_id"], code=e.code)
        return {**msg, "items": [], "text": msg["text"] + "（子消息拉取失败）"}
    names = api.user_names(sorted({i["sender_open_id"] for i in items if i.get("sender_open_id")}))
    return {**msg, "items": [{"sender": names.get(i.get("sender_open_id")) or "某人", "text": i["text"]} for i in items]}


# ---- 图片 ----

def image_ext(content_type: str, data: bytes) -> str:
    """扩展名看 Content-Type；Lark 回 octet-stream 之类认不出的，看文件头；还认不出 ⇒ .bin。"""
    ext = _IMAGE_EXT.get((content_type or "").split(";")[0].strip().lower())
    if ext:
        return ext
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return ".bin"


def image_fail_reason(err: Exception) -> str:
    """写进 feed 的一句短原因。"""
    if not isinstance(err, lark_api.LarkError):
        return type(err).__name__
    if err.code in lark_api.NO_SCOPE or "scope" in err.msg.lower():
        return "无权限 im:resource"
    if err.code == lark_api.TIMEOUT:
        return f"超时 {lark_api.RESOURCE_TIMEOUT_S} 秒"
    if err.code == lark_api.TOO_LARGE:
        return f"超过 {lark_api.RESOURCE_BYTES_MAX // (1024 * 1024)} MB"
    if err.code == -1:
        return "网络错误"
    return f"lark {err.code}"


def _media_dir() -> Path:
    d = store.home() / "media"
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def _save_image(api, message_id: str, key: str, stem: str) -> str:
    """拉一张图，存成 <home>/media/<stem><扩展名>（600，先写临时文件再改名）。文件名不用用户给的任何名字。"""
    data, ctype = api.message_image(message_id, key)
    d = _media_dir()
    path = d / f"{stem}{image_ext(ctype, data)}"
    fd, tmp = tempfile.mkstemp(dir=d, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return str(path)


def _fill_images(text: str, labels: list) -> str:
    """text 里的「[图片]」按顺序换成每张图的结果。个数对不上（用户自己打了「[图片]」这几个字）⇒ 原文不动，结果接在后面。"""
    if text.count(IMAGE_TAG) == len(labels):
        parts = text.split(IMAGE_TAG)
        return parts[0] + "".join(label + rest for label, rest in zip(labels, parts[1:]))
    return "\n".join([text, *labels]) if text else "\n".join(labels)


def _attach_images(msg: dict, api) -> dict:
    msg = dict(msg)
    keys = msg.pop("image_keys", None) or []
    mid = msg.get("message_id")
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", str(mid or ""))[:120] or "msg"   # message_id 只留安全字符：不会跳出 media/
    labels, paths = [], []
    for i, key in enumerate(keys, 1):
        if i > IMAGES_PER_MSG_MAX:
            labels.append(f"[图片，没下载：一条最多拉 {IMAGES_PER_MSG_MAX} 张]")
            continue
        try:
            p = _save_image(api, mid, key, stem if len(keys) == 1 else f"{stem}-{i}")
        except Exception as e:  # noqa: BLE001  —— 一张图拉不到只影响这一张，消息照存
            reason = image_fail_reason(e)
            log("image_failed", message_id=mid, n=i, code=getattr(e, "code", None), reason=reason)
            labels.append(f"[图片，下载失败：{reason}]")
            continue
        log("image_saved", message_id=mid, n=i)
        paths.append(p)
        labels.append(f"[图片 {p}]")
    msg["text"] = _fill_images(msg.get("text") or "", labels)
    msg["images"] = paths
    return msg


def _with_images(msg: dict, api) -> dict:
    """拉图失败无论怎么失败，都不能让这条消息丢掉。"""
    try:
        return _attach_images(msg, api)
    except Exception as e:  # noqa: BLE001
        rest = {k: v for k, v in msg.items() if k != "image_keys"}
        label = f"[图片，下载失败：{type(e).__name__}]"
        return {**rest, "text": _fill_images(rest.get("text") or "", [label] * len(msg.get("image_keys") or [])),
                "images": []}


def _outcome(msg: dict, result: str) -> str:
    log("handle", message_id=msg.get("message_id"), kind=msg.get("kind"), outcome=result)
    return result


def handle(msg: dict, api) -> str:
    if msg.get("chat_type") != "p2p" or msg.get("sender_type") != "user":
        return _outcome(msg, "dropped_not_p2p")
    owner = store.read_json(store.OWNER, {})
    if owner.get("pending"):
        store.write_json(store.OWNER, {"pending_confirm": msg["sender_open_id"], "chat_id": msg.get("chat_id")})
        _reply(api, msg["message_id"], BIND_TEXT)
        return _outcome(msg, "bind_pending_confirm")
    if not owner.get("open_id") or owner["open_id"] != msg.get("sender_open_id"):
        return _outcome(msg, "dropped_not_owner")
    if store.has_message(msg.get("message_id")):
        return _outcome(msg, "duplicate")                 # 先去重：补齐会反复看到已经存过的消息
    if msg.get("kind") == "merge_forward":
        msg = _expand_merged(msg, api)
    if msg.get("image_keys"):
        msg = _with_images(msg, api)                      # 去重之后才拉：补齐每 5 分钟看一遍，不能每次重下
    entry = store.append_message(msg)
    if entry is None:
        return _outcome(msg, "duplicate")
    if dispatcher_in_herdr():
        request_wake()
        return _outcome(msg, "stored")
    age = store.age(store.CONSUMER)
    if age is None or age > STALE_S:
        _reply(api, msg["message_id"], OFFLINE_TEXT)
        return _outcome(msg, "stored_offline_notified")
    return _outcome(msg, "stored")


def backfill(api, now_ms=None) -> int:
    """补齐漏掉的消息。同一时刻只跑一份（重连回调和定时器可能撞上），撞上了就跳过。"""
    owner = store.read_json(store.OWNER, {})
    if not owner.get("open_id") or not owner.get("chat_id"):
        return 0
    if not _backfill_lock.acquire(blocking=False):
        return 0
    try:
        now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
        start = max(int(owner.get("bound_at") or 0), now_ms - BACKFILL_WINDOW_MS)
        try:
            listed = api.list_chat_messages(owner["chat_id"], start)
        except lark_api.LarkError as e:
            log("backfill_failed", code=e.code)
            return 0
        n = 0
        for m in listed:
            try:
                if handle(m, api) in ("stored", "stored_offline_notified"):
                    n += 1
            except Exception as e:  # noqa: BLE001  —— 一条坏的不挡后面的，也不让进程崩
                log("handle_error", message_id=m.get("message_id"), error=type(e).__name__)
        if n:
            log("backfill", stored=n)
        return n
    finally:
        _backfill_lock.release()


def watchdog_step(state: dict, connected: bool, now: float) -> str:
    """连着 → heartbeat；断开不到 5 分钟 → wait；断开满 5 分钟 → exit（交给 launchd 重启）。"""
    if connected:
        state.pop("down_since", None)
        return "heartbeat"
    since = state.setdefault("down_since", now)
    return "exit" if now - since >= DISCONNECT_EXIT_S else "wait"


def _supervise(api, is_connected) -> None:
    state = {}
    last_backfill = time.time()                          # main 启动时已经补过一次
    while True:
        try:
            action = watchdog_step(state, is_connected(), time.time())
            if action == "heartbeat":
                store.heartbeat(store.LISTENER, pid=os.getpid())
            elif action == "exit":
                log("watchdog_exit")
                os._exit(1)
            if _terminal() and reping_due(len(store.pending()), _last_ping, time.time()):
                request_wake()
            if time.time() - last_backfill >= BACKFILL_EVERY_S:
                last_backfill = time.time()
                backfill(api)
        except Exception as e:  # noqa: BLE001  —— 看门狗自己不能死
            log("supervise_error", error=type(e).__name__)
        time.sleep(HEARTBEAT_S)


def run_ws(app_id: str, app_secret: str, api) -> None:
    import lark_oapi as lark

    def on_message(data) -> None:
        try:
            d = json.loads(lark.JSON.marshal(data))
            handle(parse.normalize(d.get("event") or {}), api)
        except Exception as e:  # noqa: BLE001  —— 一条坏消息不能把长连接带挂
            log("handle_error", error=type(e).__name__)

    handler = lark.EventDispatcherHandler.builder("", "").register_p2_im_message_receive_v1(on_message).build()
    # WARNING：INFO 会打带鉴权参数的连接 URL，DEBUG 会打消息正文
    client = lark.ws.Client(app_id, app_secret, event_handler=handler, domain=lark.LARK_DOMAIN,
                            log_level=lark.LogLevel.WARNING)

    def on_reconnecting() -> None:
        log("ws_reconnecting")

    def on_reconnected() -> None:
        log("ws_reconnected")
        threading.Thread(target=backfill, args=(api,), daemon=True).start()

    client.on_reconnecting = on_reconnecting
    client.on_reconnected = on_reconnected
    # 连没连着：看 SDK 的 _conn（lark-oapi 1.8.0 断开时置 None）。升级 SDK 时要复核
    threading.Thread(target=_supervise, args=(api, lambda: client._conn is not None), daemon=True).start()
    log("ws_start")
    client.start()


def main() -> int:
    app_id, secret = store.load_credentials()
    api = lark_api.Lark(app_id, secret)
    backfill(api)
    run_ws(app_id, secret, api)
    return 0


if __name__ == "__main__":
    sys.exit(main())
