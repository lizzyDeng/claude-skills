"""两个 2026-12-02 实证的坑：
1. GitHub 对超过 20000 行的 PR diff 回 HTTP 406（too_large）⇒ 合并前的防泄漏闸取不到 diff ⇒ 大 PR 永远合不了。
   修法：本地仓库 fetch PR head + base，用同一份三点 diff 扫；任何一步失败都 fail-closed（不合）。
2. `ps -o lstart=` 随 locale 变（zh_CN「三 12/ 2 23:01:51 2026」/ en「Wed Dec  2 23:01:51 2026」）：
   回执在 router 会话里写、判活在 daemon 里查，locale 不同 ⇒ 对不上 ⇒ 活着的 worker 被判「没结果就退出」。
   修法：两处 ps 一律 C locale。
"""
import json
import os
import subprocess

import pytest

import ctx as real_ctx
import github
import store
from test_tick import _verifying, proj  # noqa: F401  (proj 是 fixture)

TOO_LARGE = ("could not find pull request diff: HTTP 406: Sorry, the diff exceeded the maximum number of lines "
             "(20000) (https://api.github.com/repos/o/r/pulls/41)\nPullRequest.diff too_large")
VIEW = json.dumps({"title": "T1 大改动", "body": "Refs #1", "headRefOid": "abc123", "baseRefName": "staging"})


def _big(fake, root, diff="+ fn ok() {}\n", fetched="abc123", diff_rc=0):
    fake.script(["gh", "pr", "view"], VIEW)
    fake.script(["gh", "pr", "diff"], "", returncode=1, stderr=TOO_LARGE)
    fake.script(["git", "-C", str(root), "fetch"], "")
    fake.script(["git", "-C", str(root), "rev-parse"], fetched + "\n")
    fake.script(["git", "-C", str(root), "diff"], diff, returncode=diff_rc, stderr="fatal: bad revision" if diff_rc else "")


# ---- 1. 大 diff ------------------------------------------------------------------------------

def test_too_large_diff_falls_back_to_local_three_dot_diff(fake, tmp_path):
    _big(fake, tmp_path, diff="+ // 来自用户 5eed0001 的反馈\n")
    text = github.pr_text(fake, "o/r", 41, root=tmp_path, head="abc123")
    assert "5eed0001" in text and "T1 大改动" in text
    assert fake.calls_with("diff", "origin/staging...abc123")          # 和 GitHub 的 PR diff 同一种三点 diff
    fetch = fake.calls_with("fetch")[0]
    assert "+refs/pull/41/head:refs/router/pr/41" in fetch


def test_too_large_diff_without_local_repo_fails_closed(fake):
    fake.script(["gh", "pr", "view"], VIEW)
    fake.script(["gh", "pr", "diff"], "", returncode=1, stderr=TOO_LARGE)
    with pytest.raises(github.GhError):
        github.pr_text(fake, "o/r", 41, head="abc123")


def test_too_large_diff_fails_closed_when_local_diff_fails(fake, tmp_path):
    _big(fake, tmp_path, diff="", diff_rc=128)
    with pytest.raises(github.GhError):
        github.pr_text(fake, "o/r", 41, root=tmp_path, head="abc123")


def test_too_large_diff_fails_closed_when_fetched_head_is_not_the_one_to_merge(fake, tmp_path):
    _big(fake, tmp_path, fetched="fff999")
    with pytest.raises(github.GhError):
        github.pr_text(fake, "o/r", 41, root=tmp_path, head="abc123")
    assert not fake.calls_with("diff", "origin/staging...abc123")


def test_pr_text_refuses_when_head_moved_since_status(fake, tmp_path):
    fake.script(["gh", "pr", "view"], json.dumps({"title": "t", "body": "", "headRefOid": "def456", "baseRefName": "staging"}))
    fake.script(["gh", "pr", "diff"], "+ ok\n")
    with pytest.raises(github.GhError):
        github.pr_text(fake, "o/r", 41, root=tmp_path, head="abc123")


def test_other_gh_diff_errors_still_raise(fake, tmp_path):
    fake.script(["gh", "pr", "view"], VIEW)
    fake.script(["gh", "pr", "diff"], "", returncode=1, stderr="HTTP 502: Bad Gateway")
    with pytest.raises(github.GhError):
        github.pr_text(fake, "o/r", 41, root=tmp_path, head="abc123")
    assert not fake.calls_with("fetch")


def _big_tick(proj, diff):
    _verifying(proj, "gh_pr_green.json")
    proj.ctx.script(["gh", "pr", "diff"], "", returncode=1, stderr=TOO_LARGE)
    proj.ctx.script(["git", "-C", str(proj.root), "fetch"], "")
    proj.ctx.script(["git", "-C", str(proj.root), "rev-parse", "refs/router/pr/41"], "abc123\n")
    proj.ctx.script(["git", "-C", str(proj.root), "diff"], diff)


def test_tick_merges_a_clean_pr_whose_diff_is_too_large_for_github(proj):
    _big_tick(proj, "+ fn ok() {}\n")
    proj.run()
    assert proj.ctx.calls_with("pr", "merge")
    assert not [e for e in proj.state().get("queue", []) if e["kind"] == "stuck"]


def test_tick_does_not_merge_a_too_large_pr_with_a_leak(proj, tmp_path):
    (tmp_path / "u").mkdir(); (tmp_path / "u" / "users.json").write_text(json.dumps({"5eed0001": {}}))
    proj.cfg["leak_guard_globs"] = [str(tmp_path / "u" / "*.json")]
    _big_tick(proj, "+ // 来自用户 5eed0001 的反馈\n")
    proj.run()
    assert not proj.ctx.calls_with("pr", "merge") and "uid" in proj.state()["queue"][0]["summary"]


# ---- 2. ps lstart 的 locale ------------------------------------------------------------------

def _capture_env(monkeypatch, module):
    seen = {}

    def run(cmd, **kw):
        seen["env"] = kw.get("env")
        return subprocess.CompletedProcess(cmd, 0, "Wed Dec  2 23:01:51 2026\n", "")
    monkeypatch.setattr(module.subprocess, "run", run)
    return seen


def test_proc_start_asks_ps_in_C_locale(monkeypatch):
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    seen = _capture_env(monkeypatch, real_ctx)
    assert real_ctx.Ctx().proc_start(4242) == "Wed Dec  2 23:01:51 2026"
    assert seen["env"] and seen["env"]["LC_ALL"] == "C"


def test_receipt_asks_ps_in_C_locale(monkeypatch, tmp_path):
    import exec_receipt
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    seen = _capture_env(monkeypatch, exec_receipt)
    exec_receipt._write_receipt(tmp_path / "r.json", "sid")
    assert seen["env"] and seen["env"]["LC_ALL"] == "C"
    assert json.loads((tmp_path / "r.json").read_text())["pid_start"] == "Wed Dec  2 23:01:51 2026"


def test_real_proc_start_is_locale_independent(monkeypatch):
    """真 ps：会话 locale 是中文时，启动时间也得和 daemon（英文 / C）查到的同一个字符串。"""
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    monkeypatch.setenv("LC_ALL", "zh_CN.UTF-8")
    zh = real_ctx.Ctx().proc_start(os.getpid())
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    en = real_ctx.Ctx().proc_start(os.getpid())
    assert zh and zh == en and zh.isascii()
