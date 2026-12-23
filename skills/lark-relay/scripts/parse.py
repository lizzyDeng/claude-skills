"""把 Lark 的两种消息形状统一成一个 dict：

- 长连接事件 im.message.receive_v1 的 event 部分（message.message_type / message.content / sender.sender_id.open_id）
- 「获取会话历史消息」接口的一项（msg_type / body.content / sender.id），用于补齐

统一后的键：message_id, chat_id, chat_type, sender_open_id, sender_type, create_time, root_id, parent_id, kind, text
群消息多一个 mention_ids（@ 了谁的 open_id）：listener 用它认是不是 @ 机器人，认完就去掉，不进 inbox。
有图（图片消息、富文本里的图）时多一个 image_keys（按出现顺序）：listener 拿它下载，下载完就去掉，不进 inbox。
"""
import json

_LOCALES = ("zh_cn", "en_us", "ja_jp")


def _mention_names(mentions) -> dict:
    return {m.get("key"): m.get("name") for m in (mentions or []) if m.get("key") and m.get("name")}


def _post_lines(obj: dict, names: dict) -> list:
    obj = _post_body(obj)                                # 有的形状外面包一层语言
    lines = []
    if obj.get("title"):
        lines.append(obj["title"])
    for para in obj.get("content") or []:
        parts = []
        for el in para or []:
            tag = el.get("tag")
            if tag == "text":
                parts.append(el.get("text", ""))
            elif tag == "a":
                parts.append(f"{el.get('text', '')}({el.get('href', '')})")
            elif tag == "at":
                parts.append("@" + (el.get("user_name") or names.get(el.get("user_id")) or el.get("user_id", "")))
            elif tag == "img":
                parts.append("[图片]")
            elif tag == "emotion":
                parts.append("[表情]")
            elif tag == "media":
                parts.append("[视频]")
            elif "text" in el:
                parts.append(str(el["text"]))
        lines.append("".join(parts))
    return lines


def _post_body(obj: dict) -> dict:
    for loc in _LOCALES:
        if isinstance(obj.get(loc), dict) and "content" in obj[loc]:
            return obj[loc]
    return obj


def image_keys(msg_type: str, content: str) -> list:
    """图片消息的 image_key；富文本（post）里每个 img 的 image_key，按出现顺序。没有图 / 解析不了 ⇒ []。"""
    try:
        obj = json.loads(content)
    except (TypeError, ValueError):
        return []
    if not isinstance(obj, dict):
        return []
    if msg_type == "image":
        k = obj.get("image_key")
        return [k] if isinstance(k, str) and k else []
    if msg_type != "post":
        return []
    paras = _post_body(obj).get("content")
    keys = []
    for para in paras if isinstance(paras, list) else []:
        for el in para if isinstance(para, list) else []:
            k = el.get("image_key") if isinstance(el, dict) and el.get("tag") == "img" else None
            if isinstance(k, str) and k:
                keys.append(k)
    return keys


def content_text(msg_type: str, content: str, mentions=None) -> str:
    try:
        obj = json.loads(content)
    except (TypeError, ValueError):
        return "[无法解析]"
    if not isinstance(obj, dict):
        return "[无法解析]"
    names = _mention_names(mentions)
    if msg_type == "text":
        text = obj.get("text", "")
        for key, name in names.items():
            text = text.replace(key, "@" + name)
        return text
    if msg_type == "post":
        return "\n".join(_post_lines(obj, names))
    if msg_type == "image":
        return "[图片]"
    if msg_type == "file":
        return f"[文件 {obj.get('file_name', '')}]".replace(" ]", "]")
    if msg_type == "merge_forward":
        return "[合并转发]"
    return f"[{msg_type}]"


def _with_images(msg: dict, content: str) -> dict:
    keys = image_keys(msg["kind"], content)
    if keys:
        msg["image_keys"] = keys
    return msg


def _mention_ids(mentions) -> list:
    """事件里 id 是 {"open_id": …}，历史消息接口里直接是 open_id。"""
    ids = [m.get("id") for m in (mentions or []) if isinstance(m, dict)]
    ids = [i.get("open_id") if isinstance(i, dict) else i for i in ids]
    return [i for i in ids if isinstance(i, str) and i]


def _with_mentions(msg: dict, mentions) -> dict:
    if msg.get("chat_type") not in (None, "p2p"):
        msg["mention_ids"] = _mention_ids(mentions)
    return msg


def normalize(event: dict) -> dict:
    m = event.get("message") or {}
    s = event.get("sender") or {}
    kind = m.get("message_type") or ""
    return _with_mentions(_with_images({
        "message_id": m.get("message_id"),
        "chat_id": m.get("chat_id"),
        "chat_type": m.get("chat_type"),
        "sender_open_id": (s.get("sender_id") or {}).get("open_id"),
        "sender_type": s.get("sender_type"),
        "create_time": m.get("create_time"),
        "root_id": m.get("root_id") or None,
        "parent_id": m.get("parent_id") or None,
        "kind": kind,
        "text": content_text(kind, m.get("content") or "{}", m.get("mentions")),
    }, m.get("content") or "{}"), m.get("mentions"))


def normalize_listed(item: dict, chat_type: str = "p2p") -> dict:
    s = item.get("sender") or {}
    kind = item.get("msg_type") or ""
    content = (item.get("body") or {}).get("content") or "{}"
    return _with_mentions(_with_images({
        "message_id": item.get("message_id"),
        "chat_id": item.get("chat_id"),
        "chat_type": chat_type,
        "sender_open_id": s.get("id") if s.get("id_type", "open_id") == "open_id" else None,
        "sender_type": s.get("sender_type"),
        "create_time": item.get("create_time"),
        "root_id": item.get("root_id") or None,
        "parent_id": item.get("parent_id") or None,
        "kind": kind,
        "text": content_text(kind, content, item.get("mentions")),
    }, content), item.get("mentions"))
