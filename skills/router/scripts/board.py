"""本地看板 .claude/router/board.html：只读，30 秒自动刷新，router 每次状态变化重写。

版式照抄 docs/superpowers/specs/2026-11-02-router-board-mock.html（CSS 原样复制）。
「解法」一栏在方向卡出来之前显示 router 线索并标「非方案」（spec §5.4）。全部字段 html.escape。
"""
import html
from pathlib import Path

import brief as briefs
import store

CSS = ':root{\n  --bg:#f6f5f1; --card:#fff; --ink:#1f2328; --soft:#5d6670; --faint:#8b939c; --line:#dcd8cf;\n  --you:#6639ba; --you-bg:#f3eefc; --run:#0969da; --run-bg:#e8f1fd; --q:#9a6700; --q-bg:#fdf5dc;\n  --ok:#1a7f37; --ok-bg:#e8f5eb; --off:#6e7781; --off-bg:#eef0f2; --accent:#c2410c;\n  --mono:"SF Mono",Menlo,Consolas,monospace;\n}\n@media (prefers-color-scheme: dark){\n  :root:not([data-theme="light"]){\n    --bg:#15171b; --card:#1d2026; --ink:#e6e6e6; --soft:#a3abb4; --faint:#7d858e; --line:#323840;\n    --you:#b392f0; --you-bg:#241b36; --run:#58a6ff; --run-bg:#14243a; --q:#d4a72c; --q-bg:#2c2510;\n    --ok:#4ac26b; --ok-bg:#142619; --off:#8b949e; --off-bg:#22262c; --accent:#fb923c;\n  }\n}\n:root[data-theme="dark"]{\n  --bg:#15171b; --card:#1d2026; --ink:#e6e6e6; --soft:#a3abb4; --faint:#7d858e; --line:#323840;\n  --you:#b392f0; --you-bg:#241b36; --run:#58a6ff; --run-bg:#14243a; --q:#d4a72c; --q-bg:#2c2510;\n  --ok:#4ac26b; --ok-bg:#142619; --off:#8b949e; --off-bg:#22262c; --accent:#fb923c;\n}\n*{box-sizing:border-box}\nbody{margin:0;background:var(--bg);color:var(--ink);\n  font:15px/1.65 -apple-system,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}\nmain{max-width:1080px;margin:0 auto;padding:28px 16px 64px}\n.mock{background:var(--q-bg);color:var(--q);border:1px dashed var(--q);border-radius:6px;\n  padding:6px 12px;font-size:13px;margin-bottom:16px}\nheader{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 18px;margin-bottom:6px}\nh1{font-size:24px;margin:0}\n.meta{color:var(--faint);font-size:13px}\n.stats{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 6px}\n.stat{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 14px;min-width:96px}\n.stat b{display:block;font-size:22px;line-height:1.2;font-variant-numeric:tabular-nums}\n.stat span{font-size:12.5px;color:var(--soft)}\n.stat.you b{color:var(--you)} .stat.run b{color:var(--run)} .stat.q b{color:var(--q)} .stat.ok b{color:var(--ok)}\n.slots{font-size:13px;color:var(--soft);margin:4px 0 18px}\n.slots .bar{display:inline-flex;gap:3px;vertical-align:middle;margin:0 6px 0 4px}\n.slots .bar i{width:14px;height:10px;border-radius:2px;background:var(--off-bg);border:1px solid var(--line)}\n.slots .bar i.on{background:var(--run);border-color:var(--run)}\nh2{font-size:15px;color:var(--soft);font-weight:600;margin:26px 0 10px;letter-spacing:.02em}\n.decide{background:var(--you-bg);border:1px solid color-mix(in srgb,var(--you) 45%,transparent);\n  border-radius:10px;padding:14px 18px}\n.decide .row{display:flex;gap:12px;align-items:flex-start;padding:8px 0}\n.decide .row+.row{border-top:1px solid color-mix(in srgb,var(--you) 25%,transparent)}\n.decide .what{flex:1}\n.decide .what b{display:block}\n.decide .what small{color:var(--soft)}\n.say{font-family:var(--mono);font-size:12.5px;background:var(--card);border:1px solid var(--line);\n  border-radius:6px;padding:3px 8px;white-space:nowrap;color:var(--you)}\n.tabs{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 12px}\n.tabs button{font:inherit;font-size:13px;background:var(--card);color:var(--soft);border:1px solid var(--line);\n  border-radius:16px;padding:3px 12px;cursor:pointer}\n.tabs button[aria-pressed="true"]{background:var(--ink);color:var(--bg);border-color:var(--ink)}\n.issue{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--line);\n  border-radius:10px;padding:14px 18px;margin:10px 0}\n.issue[data-g="you"]{border-left-color:var(--you)}\n.issue[data-g="run"]{border-left-color:var(--run)}\n.issue[data-g="q"]{border-left-color:var(--q)}\n.issue[data-g="ok"]{border-left-color:var(--ok)}\n.issue[data-g="off"]{border-left-color:var(--off)}\n.ih{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}\n.ih .no{font-family:var(--mono);font-size:13px;color:var(--faint)}\n.ih .t{font-weight:700;font-size:16px}\n.pill{font-size:12px;font-weight:600;padding:1px 9px;border-radius:10px;white-space:nowrap}\n.p-you{background:var(--you-bg);color:var(--you)} .p-run{background:var(--run-bg);color:var(--run)}\n.p-q{background:var(--q-bg);color:var(--q)} .p-ok{background:var(--ok-bg);color:var(--ok)}\n.p-off{background:var(--off-bg);color:var(--off)}\n.tagw{font-size:12px;color:var(--faint);border:1px solid var(--line);border-radius:10px;padding:0 8px}\n.wait{font-size:13px;color:var(--soft);margin:4px 0 10px}\n.wait b{color:var(--ink);font-weight:600}\n.three{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}\n@media (max-width:820px){.three{grid-template-columns:1fr}}\n.cell{background:color-mix(in srgb,var(--line) 22%,transparent);border-radius:8px;padding:10px 12px}\n.cell h4{margin:0 0 4px;font-size:12.5px;color:var(--faint);font-weight:600;letter-spacing:.04em}\n.cell p{margin:0;font-size:14px}\n.cell .src{display:block;margin-top:6px;font-size:12px;color:var(--faint)}\n.cell.sol.pending{border:1px dashed var(--line);background:transparent}\n.foot{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:10px;font-size:12.5px;color:var(--faint)}\n.foot code,code{font-family:var(--mono);font-size:12px;background:color-mix(in srgb,var(--line) 40%,transparent);\n  padding:0 5px;border-radius:4px;word-break:break-all}\n.log{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:6px 16px}\n.log .row{display:grid;grid-template-columns:44px 1fr auto;gap:10px;padding:8px 0;font-size:14px;align-items:baseline}\n.log .row+.row{border-top:1px solid var(--line)}\n.log .id{font-family:var(--mono);color:var(--faint);font-size:12.5px}\n.log small{color:var(--soft)}\n.hidden{display:none}\n.tl{margin:8px 0 0;padding:0;list-style:none;font-size:12.5px;color:var(--soft)}\n.tl li{padding:1px 0}\n.tl .ts{font-family:var(--mono);color:var(--faint);margin-right:6px}\n.p-review{background:var(--q-bg);color:var(--accent)}\n.revoked{text-decoration:line-through;color:var(--faint)}\n.patrol{font-size:13px;color:var(--soft);margin:2px 0 0}\n.patrol-stale{color:#e5534b;font-weight:700}\n.funnel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 16px}\n.funnel table{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}\n.funnel th,.funnel td{text-align:left;padding:4px 8px 4px 0}\n.funnel th{color:var(--faint);font-weight:600;font-size:12.5px}\n.funnel td+td,.funnel th+th{text-align:right}\n.funnel tr+tr td{border-top:1px solid var(--line)}\n.funnel .learned{margin:8px 0 0;padding-left:18px;font-size:13.5px;color:var(--soft)}\n.funnel small{color:var(--faint)}\n.decide .brief p{margin:2px 0;font-size:14px}\n.decide .brief span{color:var(--soft)}\n.pending{color:var(--faint);font-size:13px;margin:6px 2px 0}\n'
JS = "(function(){\n  var hb=document.querySelector('.patrol');\n  if(hb){var at=Date.parse(hb.getAttribute('data-patrol-at')||'');\n    if(!(at>0)||Date.now()-at>180000){hb.classList.add('patrol-stale');\n      var m=at>0?Math.round((Date.now()-at)/60000):null;\n      hb.querySelector('.age').textContent=m===null?' · 还没巡检过':' · 已 '+m+' 分钟没巡检：router.py daemon status';}}\n  var btns=document.querySelectorAll('.tabs button');\n  var items=document.querySelectorAll('#list .issue');\n  btns.forEach(function(b){\n    b.addEventListener('click',function(){\n      var f=b.getAttribute('data-f');\n      btns.forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false')});\n      items.forEach(function(it){\n        var g=it.getAttribute('data-g');\n        it.classList.toggle('hidden', !(f==='all'||f===g));\n      });\n    });\n  });\n})();\n"


GROUP = {store.AWAIT_CARD: "you", store.STUCK: "you", store.TAKEOVER: "you", store.AWAIT_CHECK: "you",
         store.KICKOFF: "run", store.EXECUTING: "run", store.VERIFYING: "run",
         store.POSTLAUNCH: "run",          # 已上线、还没验收完：不算「已完成」
         store.DRAFT: "q", store.QUEUED: "q",
         store.MERGED: "ok", store.AWAIT_PROD: "ok", store.DONE: "ok",
         store.PAUSED: "off", store.HOLD: "off", store.SKIP: "off"}
GROUP_ORDER = {"you": 0, "run": 1, "q": 2, "ok": 3, "off": 4}
PILL = {store.DRAFT: "待 start", store.QUEUED: "排队", store.KICKOFF: "出方向卡", store.AWAIT_CARD: "等你确认方向卡",
        store.EXECUTING: "执行", store.VERIFYING: "验收", store.MERGED: "已合 staging",
        store.AWAIT_CHECK: "仓外已改 · 待你核对", store.AWAIT_PROD: "等上 prod", store.POSTLAUNCH: "已上线 · 等验收",
        store.DONE: "完成", store.PAUSED: "暂停", store.TAKEOVER: "你接管", store.STUCK: "卡住",
        store.HOLD: "暂缓", store.SKIP: "不派"}
KIND = {"start": "派发单", "card": "方向卡", "spend": "花钱放行", "prod": "上 prod", "handson": "待你动手",
        "stuck": "卡住", "conflict": "代码面冲突", "direction": "方向问题", "postlaunch": "上线验收",
        "verify_problem": "提议待判真", "close": "提议结束", "harm": "有害待撤回", "return": "退回给你"}


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


# 带 topic 的项：用户回的话按 topic 定（router.cmd_answer 按 topic 分派）
# requeue / next：回「Tn 换成：…」= redirect（业务票没有在途尝试就收，不看上一次判了什么）
SAY_TOPIC = {"base": "{qid} 好了", "retarget": "{qid} 改好了", "dispatch": "{qid} 重派",
             "offrepo": "{t} 核对过了 / {t} 不满意：…", "requeue": "{qid} 重排 / {t} 换成：…",
             "next": "{qid}：<下一个方向> / {t} 换成：…", "checkout": "{qid} 好了"}


def _say(q) -> str:
    t, qid = q.get("ticket") or "", q["id"]
    if q.get("topic") in SAY_TOPIC:
        return SAY_TOPIC[q["topic"]].format(t=t, qid=qid)
    if q["kind"] == "prod" and q.get("batch"):                 # 整批项（有业务票等上 prod）
        return f"{qid} 放行 / {qid}：…"
    return {"start": "start / start T1 T3",
            "card": f"{t} 同意 / {t} 改：… / {t} 驳回：…",
            "spend": f"放行 {qid} / 不放行 {qid}",
            "prod": "上 prod",
            "handson": f"{t} 走查过了",
            "stuck": f"{t} 续跑 / 我接管 {t}",
            "conflict": f"{qid}：按谁来",
            "direction": f"{qid}：…",
            "postlaunch": f"{qid} 知道了 / {qid}：…",
            "verify_problem": f"{qid} 真 / {qid} 真，先放着 / {qid} 不是：理由",
            "close": f"{qid} 关 / {qid} 不关",
            "harm": f"{qid} 知道了 / {qid}：…",
            "return": f"{t} 换成：… / 关 {t} / {qid}：…"}.get(q["kind"], qid)


def _hhmm(ts: str) -> str:
    return store.hhmm(ts)


def _postlaunch_spans(t, now) -> list:
    """上线验收：下一次检查（时间、是否到期）+ 最近一次结论。"""
    if not t.get("postlaunch"):
        return []
    v, out = store.postlaunch_view(t, now.strftime(store.ISO)), []
    if v["next"]:
        due = "（已到期）" if v["next"]["due"] else ""
        out.append(f'<span>上线验收 · 下次检查：{_e(v["next"]["label"])} · {_e(_hhmm(v["next"]["at"]))} UTC{_e(due)}</span>')
    if v["last"]:
        r = v["last"]
        tag = f'{r.get("type", "")} · ' if r.get("type") else ""
        out.append(f'<span>上线验收 · 最近结论：{_e(r["check"])} {_e(tag)}<b>{_e(r["verdict"])}</b>'
                   f'{"（覆盖）" if r.get("override") else ""}：{_e(str(r.get("summary", ""))[:200])}</span>')
    return out


def _ticket_card(t, evs, now=None) -> str:
    g = GROUP.get(t["status"], "off")
    why, sol = t.get("why", {}), t.get("solution", {})
    tags = [f'<span class="tagw">{"重" if t["weight"] == "heavy" else "轻"}</span>']
    if t.get("origin") == "user":
        tags.append('<span class="tagw">你提的</span>')
    if t.get("review_flag"):
        tags.append('<span class="pill p-review">需复核</span>')
    no = f"#{t['issue']}" if t.get("issue") else t["id"]
    wait = t.get("waiting_for") or ""
    if t.get("merged_into"):                                    # v2.1：并进了另一张业务票
        g = "off"
        tags.append(f'<span class="pill p-off">已并入 {_e(t["merged_into"])}</span>')
        wait = wait or f"已并入 {t['merged_into']}"
    if sol.get("kind") == "card":
        sol_cell = (f'<div class="cell sol"><h4>解法 · {_e(sol.get("source"))}</h4><p>{_e(sol.get("text"))}</p>'
                    f'<span class="src">{_e(t.get("card", {}).get("path", ""))}</span></div>')
    else:
        sol_cell = (f'<div class="cell sol pending"><h4>解法 · 方案待出</h4><p>{_e(sol.get("text") or "（无线索）")}</p>'
                    f'<span class="src">router 线索 · 非方案</span></div>')
    foot = [f'<span>占用：{_e(" · ".join(t["surfaces"]) or "无")}</span>',
            f'<span>依赖：{_e(" ".join(t["blocked_by"]) or "无")}</span>']
    subs = [f"代码面 {s}" for s in t["surfaces"]] + [f"标签 {x}" for x in t.get("tags", [])] + \
           [f"依赖 {b}" for b in t["blocked_by"]]
    foot.append(f'<span>订阅：{_e(" · ".join(subs) or "无")}</span>')
    w = t.get("worker", {})
    if w.get("session_id") and w.get("worktree") and t["status"] not in (store.DONE, store.AWAIT_PROD, store.POSTLAUNCH):
        foot.append(f'<span>接管：<code>{_e("cd " + str(w["worktree"]) + " && claude --resume " + w["session_id"])}</code></span>')
    if t.get("pr"):
        foot.append(f'<span>PR #{_e(t["pr"])}</span>')
    df = t.get("dispatch_fail") or {}
    if df:
        foot.append(f'<span>派发失败 {_e(df.get("count", 1))} 次（阶段 {_e(df.get("phase"))}）：{_e(str(df.get("error", ""))[:120])}</span>')
    foot += _closeout_spans(t.get("closeout"))
    sc = t.get("stale_checkouts") or []
    if sc:                                                      # 业务票重新排队时留下的旧 checkout：要人处理
        foot.append(f'<span>旧 checkout {len(sc)} 条待你处理：{_e("、".join(str(x.get("worktree")) for x in sc))}</span>')
    if now is not None:
        foot += _postlaunch_spans(t, now)
    tl = "".join(f'<li><span class="ts">{_e(_hhmm(e.get("ts", "")))}</span>[{_e(e.get("phase") or e.get("type"))}] '
                 f'{_e(e.get("summary", ""))}</li>' for e in evs[-5:])
    kind = store.ticket_kind(t)
    if kind == "business":
        body = _biz_cells(t)
    elif kind == "maint":
        body = _maint_cells(t)
    else:
        body = f"""<div class="three">
    <div class="cell"><h4>为什么派</h4><p>{_e(why.get("metric"))} · {_e(why.get("users"))}</p><span class="src">{_e(why.get("evidence"))}</span></div>
    <div class="cell"><h4>解决什么问题</h4><p>{_e(t.get("problem"))}</p><span class="src"><code>{_e(t.get("problem_anchor"))}</code></span></div>
    {sol_cell}
  </div>"""
    return f"""<div class="issue" data-g="{g}">
  <div class="ih"><span class="no">{_e(no)} · {_e(t["id"])}</span><span class="t">{_e(t["title"])}</span>
    <span class="pill p-{g}">{_e(PILL.get(t["status"], t["status"]))}</span>{"".join(tags)}</div>
  <div class="wait">{"在等：<b>" + _e(wait) + "</b>" if wait else "&nbsp;"}</div>
  {body}
  <div class="foot">{"".join(foot)}</div>
  {"<ul class='tl'>" + tl + "</ul>" if tl else ""}
</div>"""


def _biz_cells(t) -> str:
    """业务票的卡片主体：人群 / 想要什么 / 墙 / 指标 / 最近 3 次尝试 / 影响分。全部转义。"""
    m = t.get("metric") or {}
    m = m if isinstance(m, dict) else {"name": m}
    mtxt = " · ".join(str(m[k]) for k in ("name", "now", "direction") if m.get(k) not in (None, ""))
    walls = "".join(f'<li>{"<s>" + _e(w.get("text")) + "</s>" if w.get("status") == "broken" else "<b>" + _e(w.get("text")) + "</b>"}'
                    f'{" · 占流失 " + _e(store.wall_share(w)) if store.wall_share(w) else ""}'
                    f'{"<br><small>症状：" + _e(" / ".join(store.wall_symptoms(w))) + "</small>" if store.wall_symptoms(w) else ""}'
                    f'</li>' for w in t.get("walls", [])) or "<li>（无）</li>"
    att = "".join(f'<li>#{_e(a.get("n"))} {_e(a.get("direction"))} · 上线 {_e(str(a.get("at") or a.get("shipped_at") or "")[:10])}'
                  f' · 判定 {_e((a.get("legacy_verdict") if a.get("verdict") == "legacy" else a.get("verdict")) or "待判")}'
                  f'{"<br><small>他们经历了：" + _e(str(a["experience"])[:EXPERIENCE_SHOWN]) + "</small>" if a.get("experience") else ""}'
                  f'</li>' for a in t.get("attempts", [])[-3:]) or "<li>（还没有尝试）</li>"
    return f"""<div class="three">
    <div class="cell"><h4>人群 · 想要什么</h4><p>{_e(t.get("segment"))} · {_e(t.get("want"))}</p><span class="src">指标：{_e(mtxt)}</span></div>
    <div class="cell"><h4>墙</h4><ul>{walls}</ul></div>
    <div class="cell"><h4>最近尝试</h4><ul>{att}</ul><span class="src">影响 {store.impact_score(t):.2f}</span></div>
  </div>"""


def _pct(x) -> str:
    if not isinstance(x, dict):
        return "—"
    n, pct = x.get("n"), x.get("pct")
    return f'{_e(n if n is not None else "—")}{"（" + _e(pct) + "%）" if pct is not None else ""}'


def _funnel(state, learned) -> str:
    """看板顶部「产品漏斗」：analyst.funnel 每阶段本周 vs 上周（n 和 %），再列 learned.jsonl 最近 3 条。全部转义。"""
    f = (state.get("analyst") or {}).get("funnel") or {}
    stages = [s for s in (f.get("stages") or []) if isinstance(s, dict)] if isinstance(f, dict) else []
    if stages:
        rows = "".join(f'<tr><td>{_e(s.get("stage"))}</td><td>{_pct(s.get("this_week"))}</td>'
                       f'<td>{_pct(s.get("last_week"))}</td></tr>' for s in stages)
        body = (f'<table><tr><th>阶段</th><th>本周</th><th>上周</th></tr>{rows}</table>'
                f'<div><small>{_e(f.get("window") or "")} · 来自 {_e(f.get("run") or "—")} · {_e(_hhmm(f.get("at") or ""))} UTC</small></div>')
    else:
        body = "<div><small>还没有漏斗读数（daily 产出的 funnel）。</small></div>"
    items = "".join(f'<li>{_e(x.get("text"))} <small>{_e(str(x.get("at") or "")[:10])} · {_e(x.get("mode"))}</small></li>'
                    for x in (learned or [])[-3:] if isinstance(x, dict))
    tail = f'<ul class="learned">{items}</ul>' if items else '<div><small>还没有学到关于用户的新事实（learned）。</small></div>'
    return f'<h2>产品漏斗</h2>\n<div class="funnel">{body}{tail}</div>'


def _maint_cells(t) -> str:
    tasks = "".join(f'<li>{"<s>" + _e(x.get("text")) + "</s>" if x.get("done") else _e(x.get("text"))}</li>'
                    for x in t.get("tasks", [])) or "<li>（无）</li>"
    unb = f'<span class="src">解锁 {_e(t["unblocks"])}</span>' if t.get("unblocks") else ""
    return f'<div class="three"><div class="cell"><h4>维护任务</h4><ul>{tasks}</ul>{unb}</div></div>'


def _closeout_spans(co) -> list:
    """仓外票收尾逐目标显示：没做完的（下一轮 tick 重试）、有意保留的（要你处理）、最近一次出错。"""
    if not isinstance(co, dict):
        return []
    o, out = store.closeout_open(co), []
    names = {"issue": "关 issue", "worktree": "清 worktree", "branch": "删分支"}
    todo = [f"下游 {oid}" for oid in o["downstream"]] + [names[c] for c in o["cols"]] + \
        [f"旧分支 {b}" for b in o["old_branches"]]
    if todo:
        out.append(f'<span>收尾未完成：{_e("、".join(todo))}</span>')
    kept = [f"{ {'worktree': 'worktree', 'branch': '分支'}[c]}（{co[c][len('kept: '):]}）" for c in ("worktree", "branch")
            if str(co.get(c, "")).startswith("kept")]
    kept += [f"旧分支 {b}（{str(v)[len('kept: '):]}）" for b, v in (co.get("old_branches") or {}).items()
             if str(v).startswith("kept")]
    if kept:
        out.append(f'<span>保留：{_e("、".join(kept))}</span>')
    err = co.get("error") or {}
    if err.get("msg") and todo:
        out.append(f'<span>收尾出错（{_e(_hhmm(err.get("at", "")))}）：{_e(err["msg"][:200])}</span>')
    return out


def _banners(state) -> str:
    """顶部横幅：不在任何一张票上、但挡住全局的问题（Lark 发不出去、远端 base 有问题）。"""
    out = []
    ne = state.get("notify_error") or {}
    if ne:
        out.append(f'Lark 推送失败 {_e(ne.get("count", 1))} 次（{_e(_hhmm(ne.get("at", "")))}）：{_e(str(ne.get("error", ""))[:200])}'
                   "；决定单照常记着，下一轮巡检重试")
    bp = state.get("base_problem") or {}
    if bp:
        who = f"等你回答 {bp['qid']}" if bp.get("qid") else "你已回答，下一轮巡检重验"
        out.append(f'远端 base 有问题（{_e(bp.get("kind", ""))}）：{_e(who)}；这期间一张票都不派')
    return "".join(f'<div class="mock">{b}</div>' for b in out)


def _external_card(path, e) -> str:
    g = "run" if e.get("active") else "off"
    state = "活跃" if e.get("active") else ("闲置，仍持锁" if e.get("locking") else "闲置")
    return f"""<div class="issue" data-g="{g}">
  <div class="ih"><span class="no">{_e(e.get("branch"))}</span><span class="t">{_e(Path(path).name)}</span>
    <span class="pill p-{g}">{state}</span><span class="tagw">{"重" if e.get("weight") == "heavy" else "轻"}</span>
    <span class="tagw">你的 session</span></div>
  <div class="wait">ledger 更新：{_e(_hhmm(e.get("ledger_mtime") or e.get("last_activity") or ""))}</div>
  <div class="foot"><span>占用：{_e(" · ".join(e.get("surfaces", [])) or "无")}</span><span><code>{_e(path)}</code></span></div>
</div>"""


def _queue_row(state, q) -> str:
    """决定单一行：业务票 / verify_problem 显示「影响 x.xx」，legacy 照旧「挡 N 张」。"""
    summary, extra = q["summary"], ""
    t = state["tickets"].get(q.get("ticket") or "")
    prop = state.get("proposals", {}).get(q.get("proposal") or "") if q["kind"] == "verify_problem" else None
    if prop is not None:
        extra = f' · {_e(prop.get("segment"))}'
        summary = prop.get("title") or summary
    biz = prop is not None or q["kind"] == "verify_problem" or (t is not None and store.ticket_kind(t) == "business")
    if q["kind"] == "close" and t is not None:
        summary = f'提议结束：{t["title"]}'
    cost = f'影响 {q.get("impact", 0.0):.2f}' if biz else f'挡 {_e(q["blocks"])} 张'
    b = q.get("brief")
    if b:                                         # 有 brief：照 brief 分段显示，「你回」放在 say 的位置
        parts = "".join(f'<p><span>{_e(briefs.LABELS[k])}：</span>{_e(b[k])}</p>'
                        for k in ("problem", "impact", "plan", "cost", "recommend") if b.get(k))
        card = store._card_path(state, q)
        if card:
            parts += f'<p><span>卡：</span><code>{_e(card)}</code></p>'
        summary, say = f'{q["id"]} · {b.get("title", "")}', b.get("reply", "")
    else:
        parts, say = "", _say(q)
    body = f'<div class="brief">{parts}</div>' if parts else ""
    return (f'<div class="row"><div class="what"><b>{_e(summary)}</b>'
            f'<small>{_e(q["id"])} · {_e(KIND.get(q["kind"], q["kind"]))}{extra} · {cost} · {_e(_hhmm(q["created_at"]))}</small>'
            f'{body}</div><span class="say">{_e(say)}</span></div>')


def _notices(state) -> str:
    """外部 session 撞锁的知会：router 已处理，给用户看一眼，不用回。"""
    ns = state.get("notices") or []
    if not ns:
        return ""
    rows = "".join(f'<div class="row"><span class="id">知会</span><span>{_e(n.get("text", ""))}</span><span></span></div>'
                   for n in ns)
    return f'<h2>知会（不用回）</h2>\n<div class="log">{rows}</div>\n'


def _waiting(queue):
    """「等你」只放有 brief 的项；没 brief 的、代码面冲突项留给 router，只报个数。"""
    ready = [q for q in queue if q["kind"] != "conflict" and q.get("brief_text")]
    pending = sum(1 for q in queue if q["kind"] != "conflict" and not q.get("brief_text"))
    routed = sum(1 for q in queue if q["kind"] == "conflict")
    note = " · ".join(x for x in (f"router 正在补背景：{pending} 项" if pending else "",
                                  f"router 在处理：{routed} 项" if routed else "") if x)
    return ready, (f'<p class="pending">{_e(note)}</p>' if note else "")


EXPERIENCE_SHOWN = 100       # 票卡上每次尝试的 experience 只显示前 100 字
PATROL_STALE_S = 180          # 超过 3 分钟没巡检标红（页面里的脚本每次刷新按浏览器时间再判一次：没人重写看板也会变红）


def _patrol(state, now) -> str:
    """巡检心跳：最后一次巡检（任何调用方的 tick 都记 state["patrol"]）。"""
    p = state.get("patrol") or {}
    at = p.get("at") or ""
    try:
        age = (now - store.parse_iso(at)).total_seconds()
    except (TypeError, ValueError):
        age = None
    stale = age is None or age > PATROL_STALE_S
    who = {"daemon": "daemon", "watch": "watch", "tick": "手动 tick"}.get(p.get("by"), p.get("by") or "")
    text = f"最后一次巡检：{_hhmm(at)} UTC（{who}）" if at else "最后一次巡检：还没有"
    age_txt = ("" if not stale else " · 还没巡检过" if age is None
               else f" · 已 {round(age / 60)} 分钟没巡检：router.py daemon status")
    return (f'<div class="patrol{" patrol-stale" if stale else ""}" data-patrol-at="{_e(at)}">'
            f'{_e(text)}<span class="age">{_e(age_txt)}</span></div>')


def render(state, decisions, events, now, slots=None, learned=None) -> str:
    """learned：<home>/analyst/learned.jsonl 最近几条（调用方读好传进来；不传就不列）。"""
    slots = slots or {"heavy": 3, "light": 2}
    tickets = state["tickets"]
    count = lambda sts: sum(1 for t in tickets.values() if t["status"] in sts)
    used = {"heavy": 0, "light": 0}
    for t in tickets.values():
        if store.occupies_slot(t):
            used[t["weight"]] += 1
    active_ext = [e for e in state["external"].values() if e.get("active")]
    used["heavy"] += sum(1 for e in active_ext if e.get("weight") == "heavy")
    bar = lambda n, cap: "".join('<i class="on"></i>' if i < n else "<i></i>" for i in range(max(cap, n)))
    queue, pending = _waiting(store.queue_view(state))          # 「挡几张」读时现算（R3）
    rows = "".join(_queue_row(state, q) for q in queue) or \
        '<div class="row"><div class="what"><small>没有要你做的事。</small></div></div>'
    order = sorted(tickets.values(), key=lambda t: (GROUP_ORDER[GROUP.get(t["status"], "off")], t["priority"], int(t["id"][1:])))
    cards = "".join(_ticket_card(t, events.get(t["id"], []), now) for t in order)
    cards += "".join(_external_card(p, e) for p, e in sorted(state["external"].items()))
    groups = {}
    for t in tickets.values():
        groups[GROUP.get(t["status"], "off")] = groups.get(GROUP.get(t["status"], "off"), 0) + 1
    tab = lambda f, label: f'<button aria-pressed="{"true" if f == "all" else "false"}" data-f="{f}">{label}</button>'
    tabs = tab("all", f"全部 {len(tickets) + len(state['external'])}") + "".join(
        tab(f, f"{label} {groups.get(f, 0)}") for f, label in
        (("you", "等你"), ("run", "在跑"), ("q", "待 start / 排队"), ("ok", "已完成"), ("off", "暂缓 / 不派")))
    log = "".join(f'<div class="row"><span class="id">{_e(d["id"])}</span><span class="{"revoked" if d["revoked"] else ""}">'
                  f'{_e(d["ticket"])}：{_e(d["decision"])}<br><small>理由：{_e(d["why"])} · 依据：{_e(d["basis"])}</small></span>'
                  f'<span class="say">{"已撤回" if d["revoked"] else "推翻 " + _e(d["id"])}</span></div>' for d in decisions) or \
        '<div class="row"><span class="id">—</span><span><small>还没有替你做的决定。</small></span><span></span></div>'
    b = state.get("batch", {})
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="30">
<title>Router 看板</title>
<style>
{CSS}</style>
</head>
<body>
<main>
<header>
  <h1>Router 看板</h1>
  <span class="meta">批次：{_e(b.get("id") or "—")}（{"已 start" if b.get("started") else "未 start"}）· 更新于 {_e(now.strftime("%m-%d %H:%M"))} UTC · 只读，30 秒自动刷新</span>
</header>
{_patrol(state, now)}
{_funnel(state, learned)}
<div class="stats">
  <div class="stat you"><b>{len(queue)}</b><span>等你</span></div>
  <div class="stat run"><b>{count(store.RUNNING) + len(active_ext)}</b><span>在跑</span></div>
  <div class="stat q"><b>{count({store.DRAFT, store.QUEUED})}</b><span>待 start / 排队</span></div>
  <div class="stat ok"><b>{count(store.SETTLED)}</b><span>已合 / 已改完</span></div>
  <div class="stat run"><b>{count({store.POSTLAUNCH})}</b><span>上线验收中</span></div>
  <div class="stat"><b>{count({store.HOLD, store.SKIP, store.PAUSED})}</b><span>暂缓</span></div>
</div>
{_banners(state)}<div class="slots">
  重名额（编译 Rust）<span class="bar">{bar(used["heavy"], slots.get("heavy", 3))}</span>{used["heavy"]}/{slots.get("heavy", 3)}
  &nbsp;·&nbsp; 轻名额（数据 / 脚本 / 文案）<span class="bar">{bar(used["light"], slots.get("light", 2))}</span>{used["light"]}/{slots.get("light", 2)}
</div>
<h2>等你</h2>
<div class="decide">{rows}</div>
{pending}{_notices(state)}<h2>全部 issue</h2>
<div class="tabs" role="group" aria-label="筛选">{tabs}</div>
<div id="list">
{cards}
</div>
<h2>router 最近替你定的</h2>
<div class="log">{log}</div>
</main>
<script>
{JS}</script>
</body>
</html>
"""


def write(path, html_text) -> None:
    store._atomic_write(Path(path), html_text)
