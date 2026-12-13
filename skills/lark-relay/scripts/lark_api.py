"""Lark（国际版）开放平台 HTTP 客户端：只用标准库。http 可注入（测试用）。

token、secret 不打印、不写日志。
"""
import json
import os
import socket
import threading
import time
import uuid
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode

import parse

BASE = "https://open.larksuite.com"
_TOKEN_PATH = "/open-apis/auth/v3/tenant_access_token/internal"
_EXPIRED = {99991663, 99991661, 99991668}
_TIMEOUT = 15
RESOURCE_TIMEOUT_S = 15                  # 拉一张图：整体 15 秒
RESOURCE_BYTES_MAX = 20 * 1024 * 1024    # 拉一张图：最多 20 MB
TIMEOUT = -2                             # 本地错误码：超时
TOO_LARGE = -3                           # 本地错误码：超过大小上限
NO_SCOPE = {99991672, 99991679}          # 应用 / 用户身份没开所需权限（msg 里会列出要哪个 scope）


class LarkError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(f"lark {code}: {msg}")
        self.code = code
        self.msg = msg


def _urllib_http(method, url, headers, body):
    """body 是 dict ⇒ JSON；是 bytes ⇒ 原样发（multipart 之类，Content-Type 由 headers 给）。"""
    data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json; charset=utf-8", **headers})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:              # Lark 的 4xx 也带 JSON（code/msg），照常解析
        raw = e.read()
        if not raw:
            raise LarkError(-1, f"http {e.code}") from None
    except (urllib.error.URLError, OSError) as e:
        raise LarkError(-1, str(e)) from None
    try:
        return json.loads(raw)
    except ValueError:
        raise LarkError(-1, "invalid json response") from None


def _error_from(raw: bytes, status) -> LarkError:
    """Lark 的错误应答（JSON 带 code / msg）→ LarkError；不是 JSON ⇒ http <状态码>。"""
    try:
        r = json.loads(raw)
    except ValueError:
        r = None
    if isinstance(r, dict) and r.get("code") not in (None, 0):
        return LarkError(int(r["code"]), str(r.get("msg", "")))
    return LarkError(-1, f"http {status}")


def _urllib_download(url, headers, timeout_s, max_bytes):
    """GET 二进制 → (bytes, content_type)。

    整体 timeout_s 秒：真正的请求放在后台线程里，调用方最多等 timeout_s（一次 read 卡住也不会多等）；
    超过 max_bytes 立刻停（先看 Content-Length，再边读边数）。Lark 的错误（4xx，或 200 但回 JSON）→ LarkError。
    """
    deadline = time.monotonic() + timeout_s

    def fetch():
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as r:
                ctype = r.headers.get("Content-Type") or ""
                length = (r.headers.get("Content-Length") or "").strip()
                if length.isdigit() and int(length) > max_bytes:
                    raise LarkError(TOO_LARGE, f"over {max_bytes} bytes")
                chunks, total = [], 0
                while True:
                    if time.monotonic() > deadline:
                        raise LarkError(TIMEOUT, f"timed out after {timeout_s}s")
                    chunk = r.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise LarkError(TOO_LARGE, f"over {max_bytes} bytes")
                    chunks.append(chunk)
        except urllib.error.HTTPError as e:          # 没权限之类：4xx + JSON
            try:
                raw = e.read(64 * 1024)
            except OSError:
                raw = b""
            raise _error_from(raw, e.code) from None
        except (TimeoutError, socket.timeout):
            raise LarkError(TIMEOUT, f"timed out after {timeout_s}s") from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, (TimeoutError, socket.timeout)):
                raise LarkError(TIMEOUT, f"timed out after {timeout_s}s") from None
            raise LarkError(-1, str(e.reason)) from None
        except OSError as e:
            raise LarkError(-1, str(e)) from None
        data = b"".join(chunks)
        if "json" in ctype.lower():                   # 200 但回 JSON：也是错误
            raise _error_from(data, 200)
        return data, ctype

    box = {}

    def run():
        try:
            box["ok"] = fetch()
        except BaseException as e:  # noqa: BLE001  —— 原样交回调用方
            box["err"] = e

    t = threading.Thread(target=run, name="lark-download", daemon=True)
    t.start()
    t.join(max(0.0, deadline - time.monotonic()))
    if t.is_alive():                                  # 线程自己会在下一次 read 超时 / 过了 deadline 时退出
        raise LarkError(TIMEOUT, f"timed out after {timeout_s}s")
    if "err" in box:
        raise box["err"]
    return box["ok"]


class Lark:
    def __init__(self, app_id: str, app_secret: str, base: str = BASE, http=None, download=None):
        self._id = app_id
        self._secret = app_secret
        self._base = base.rstrip("/")
        self._http = http or _urllib_http
        self._download = download or _urllib_download
        self._tok = None
        self._tok_until = 0.0

    def token(self) -> str:
        if self._tok and time.time() < self._tok_until:
            return self._tok
        r = self._http("POST", self._base + _TOKEN_PATH, {}, {"app_id": self._id, "app_secret": self._secret})
        if r.get("code") != 0 or not r.get("tenant_access_token"):
            raise LarkError(int(r.get("code", -1)), str(r.get("msg", "token failed")))
        self._tok = r["tenant_access_token"]
        self._tok_until = time.time() + int(r.get("expire", 7200)) - 60
        return self._tok

    def call(self, method: str, path: str, body=None, params=None, headers=None) -> dict:
        url = self._base + path + ("?" + urlencode(params, doseq=True) if params else "")
        for attempt in (0, 1):
            r = self._http(method, url, {"Authorization": "Bearer " + self.token(), **(headers or {})}, body)
            code = r.get("code")
            if code == 0:
                return r.get("data") or {}
            if code in _EXPIRED and attempt == 0:
                self._tok = None                     # token 过期 / 失效：清缓存重拿一次
                continue
            raise LarkError(int(code if code is not None else -1), str(r.get("msg", "")))
        raise AssertionError("unreachable")

    def _reply(self, message_id: str, msg_type: str, content: dict) -> str:
        d = self.call("POST", f"/open-apis/im/v1/messages/{message_id}/reply",
                      {"msg_type": msg_type, "content": json.dumps(content, ensure_ascii=False)})
        return d.get("message_id", "")

    def reply_post(self, message_id: str, title: str, lines: list, image_keys=()) -> str:
        content = [[{"tag": "text", "text": l}] for l in lines] + [[{"tag": "img", "image_key": k}] for k in image_keys]
        return self._reply(message_id, "post", {"zh_cn": {"title": title, "content": content}})

    def upload_image(self, path: str) -> str:
        """上传一张图（image_type=message），返回 image_key。要应用开了 im:resource 权限。"""
        boundary = "relay" + uuid.uuid4().hex
        with open(path, "rb") as f:
            data = f.read()
        name = os.path.basename(path).replace('"', "")
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="image_type"\r\n\r\nmessage\r\n'
                f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
                f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
        d = self.call("POST", "/open-apis/im/v1/images", body,
                      headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        if not d.get("image_key"):
            raise LarkError(-1, "upload returned no image_key")
        return d["image_key"]

    def reply_text(self, message_id: str, text: str) -> str:
        return self._reply(message_id, "text", {"text": text})

    def message_image(self, message_id: str, image_key: str, timeout_s=None, max_bytes=None) -> tuple:
        """拉用户发来的一张图（获取消息中的资源文件，type=image）→ (bytes, content_type)。
        默认整体 15 秒、最多 20 MB。要应用开着 im:resource（读资源）权限；没开 ⇒ LarkError，code 在 NO_SCOPE 里。"""
        timeout_s = RESOURCE_TIMEOUT_S if timeout_s is None else timeout_s
        max_bytes = RESOURCE_BYTES_MAX if max_bytes is None else max_bytes
        url = (f"{self._base}/open-apis/im/v1/messages/{quote(str(message_id), safe='')}"
               f"/resources/{quote(str(image_key), safe='')}?type=image")
        for attempt in (0, 1):
            try:
                return self._download(url, {"Authorization": "Bearer " + self.token()}, timeout_s, max_bytes)
            except LarkError as e:
                if e.code in _EXPIRED and attempt == 0:
                    self._tok = None                 # token 过期 / 失效：清缓存重拿一次
                    continue
                raise
        raise AssertionError("unreachable")

    def merged_items(self, message_id: str) -> list:
        d = self.call("GET", f"/open-apis/im/v1/messages/{message_id}")
        out = []
        for it in d.get("items") or []:
            if it.get("message_id") == message_id:
                continue
            out.append({"sender_open_id": (it.get("sender") or {}).get("id"),
                        "text": parse.content_text(it.get("msg_type", ""), (it.get("body") or {}).get("content") or "{}",
                                                   it.get("mentions"))})
        return out

    def user_names(self, open_ids: list) -> dict:
        if not open_ids:
            return {}
        try:
            d = self.call("GET", "/open-apis/contact/v3/users/batch",
                          params={"user_ids": list(open_ids), "user_id_type": "open_id"})
        except LarkError:
            return {}                                 # 通讯录权限可能没开：名字拿不到就算了
        return {u["open_id"]: u["name"] for u in d.get("items") or [] if u.get("open_id") and u.get("name")}

    def list_chat_messages(self, chat_id: str, start_ms: int) -> list:
        params = {"container_id_type": "chat", "container_id": chat_id, "start_time": str(int(start_ms) // 1000),
                  "sort_type": "ByCreateTimeAsc", "page_size": "50"}
        out = []
        while True:
            d = self.call("GET", "/open-apis/im/v1/messages", params=params)
            for it in d.get("items") or []:
                m = parse.normalize_listed(it)
                if not m.get("chat_id"):
                    m["chat_id"] = chat_id
                out.append(m)
            if not d.get("has_more") or not d.get("page_token"):
                return out
            params = {**params, "page_token": d["page_token"]}
