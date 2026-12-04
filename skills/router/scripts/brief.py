"""决策摘要（brief）：交给用户拍板的决定单项附带的人话摘要。纯函数，不读写 state。

一份 brief 七段（FIELDS），各类项必填段见 REQUIRED；写入时由 validate 校验：缺段、超长、内部编号一律拒。
渲染（status 文本、看板、router 给用户的消息共用 render）：

    Qn · <title>
    问题：… / 影响：… / 方案：… / 代价：… / router 建议：… / 你回：…（没填的可选段不显示）
    卡：<卡路径>（只有 card 项，由调用方给）

fingerprint：brief 写入时记下这一项当时的指纹；项的内容（kind、票、summary、batch_key）变了，指纹对不上 ⇒ brief 作废。
check_notice：外部 session 撞锁时 router 给用户的一行知会，同一套内部编号规则（那个外部 worktree 名放行）。
"""
import hashlib
import json
import re

FIELDS = ("title", "problem", "impact", "plan", "cost", "recommend", "reply")
LABELS = {"problem": "问题", "impact": "影响", "plan": "方案", "cost": "代价", "recommend": "router 建议", "reply": "你回"}
BASE = ("title", "problem", "reply")
_EXTRA = {"card": ("plan", "cost", "recommend"), "spend": ("cost", "recommend"), "prod": ("impact", "recommend"),
          "handson": ("plan",), "direction": ("recommend",)}
_OTHER = ("start", "stuck", "postlaunch", "verify_problem", "close", "harm", "return")
REQUIRED = {**{k: BASE + v for k, v in _EXTRA.items()}, **{k: BASE for k in _OTHER}}
TITLE_MAX, PLAN_MAX, FIELD_MAX = 30, 250, 150
LIMITS = {k: TITLE_MAX if k == "title" else PLAN_MAX if k == "plan" else FIELD_MAX for k in FIELDS}
NOTICE_MAX = 150

_B = r"(?<![A-Za-z0-9])"          # 中文和字母之间 \b 不算边界：自己写边界
_E = r"(?![A-Za-z0-9])"
_ID_PATTERNS = [
    re.compile(_B + r"[TDWQ]\d+" + _E),                                   # 票号 / 决定号 / 墙号 / 决定单号
    re.compile(r"PR\s*#?\s*\d+"),                                         # PR 号
    re.compile(_B + r"#\d{3,}"),                                          # 裸 issue / PR 号
    re.compile(_B + r"(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}" + _E),   # commit sha（纯数字不算）
    re.compile(r"router\s*裁决"),
    re.compile(r"(?:~/|\.claude/)\S*"),                                   # 以 ~/、.claude/ 开头的路径
    re.compile(r"[A-Za-z0-9_.\-~]*/[A-Za-z0-9_.\-/]*\.[A-Za-z][A-Za-z0-9]{0,7}" + _E),   # 带 / 和扩展名的路径
]


def width(text: str) -> float:
    """字数口径：ASCII 算半个字，其余算一个字。"""
    return sum(0.5 if ord(c) < 128 else 1 for c in text)


def internal_ids(text: str, allow: tuple = ()) -> list:
    """text 里的内部编号原串（去重、按出现顺序）；allow 里的串先从文本里去掉。"""
    for a in allow:
        if a:
            text = text.replace(a, " ")
    hits = sorted((m.start(), m.group(0).strip()) for p in _ID_PATTERNS for m in p.finditer(text))
    out = []
    for _, h in hits:
        if h and h not in out:
            out.append(h)
    return out


def required(kind: str) -> tuple:
    return REQUIRED.get(kind, BASE)


def _limit(field: str) -> int:
    return LIMITS[field]


def validate(item: dict, data) -> list:
    """item：queue_view 的一项（有 id、kind）。返回中文错误列表，空 = 合格。"""
    if item.get("kind") == "conflict":
        return ["代码面冲突项不收 brief：这类由 router 自己处理"]
    if not isinstance(data, dict):
        return ["brief 要是一个 JSON 对象（键是 " + "、".join(FIELDS) + "）"]
    errs = []
    unknown = [k for k in data if k not in FIELDS]
    if unknown:
        errs.append(f"不认识的段：{'、'.join(map(str, unknown))}（只收 {'、'.join(FIELDS)}）")
    for k in FIELDS:
        if k in data and not isinstance(data[k], str):
            errs.append(f"{k} 要是字符串")
    for k in required(item.get("kind")):
        v = data.get(k)
        if not isinstance(v, str) or not v.strip():
            errs.append(f"缺 {k}（材料里确实没有就写「无」）")
    for k in FIELDS:
        v = data.get(k)
        if not isinstance(v, str):
            continue
        w = width(v)
        if w > _limit(k):
            errs.append(f"{k} 超长：{w:g} 字，上限 {_limit(k)} 字")
        hits = [h for h in internal_ids(v) if not (k == "reply" and h == item.get("id"))]
        for h in hits:
            if k == "reply":
                errs.append(f"reply 里有内部编号「{h}」：回法只用这一项的 {item.get('id')}（例如「{item.get('id')} 同意」），别写票号")
            else:
                errs.append(f"{k} 里有内部编号「{h}」：改成人话（票写它的标题，别写编号、路径）")
    return errs


def fingerprint(item: dict) -> str:
    raw = json.dumps([item.get("kind"), item.get("ticket"), item.get("summary"), item.get("batch_key")],
                     ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def render(item: dict, brief: dict, card_path=None) -> str:
    lines = [f"{item['id']} · {brief.get('title', '')}"]
    for k in ("problem", "impact", "plan", "cost", "recommend", "reply"):
        v = brief.get(k)
        if isinstance(v, str) and v.strip():
            lines.append(f"{LABELS[k]}：{v}")
    if card_path:
        lines.append(f"卡：{card_path}")
    return "\n".join(lines)


def check_notice(text, worktree) -> list:
    """外部 session 撞锁的一行知会：不空、≤ 150 字、写明是哪个 session、没有内部编号（那个 worktree 名放行）。"""
    if not isinstance(text, str) or not text.strip():
        return ["知会不能为空：写哪个 session、哪块代码、和哪件事撞了、你怎么处理的"]
    errs = []
    w = width(text)
    if w > NOTICE_MAX:
        errs.append(f"知会超长：{w:g} 字，上限 {NOTICE_MAX} 字")
    if worktree and worktree not in text:
        errs.append(f"知会要写明是哪个 session（{worktree}）")
    for h in internal_ids(text, allow=(worktree,) if worktree else ()):
        errs.append(f"知会里有内部编号「{h}」：改成人话（票写它的标题）")
    return errs
