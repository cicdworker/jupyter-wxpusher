"""An opt-in IPython extension. Importing this module installs no hooks."""

import asyncio
from concurrent.futures import CancelledError
from contextlib import closing, suppress
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import stat
from time import monotonic


_DONE = "Jupyter：长任务已完成。"
_FAILED = "Jupyter：长任务执行失败。"
_TEST = "Jupyter：这是手动发送的收件测试。"
_CANCEL = (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError, CancelledError)
_LIMIT = 65536
_active = None


def _note(text):
    # A disconnected or redirected output stream must not break a cell.
    with suppress(Exception):
        print("[wxpusher_notify]", text)


def _read_spt():
    """Read one POSIX user-owned secret. Never keep it in the watcher."""
    if os.name != "posix":
        raise OSError("POSIX required")
    folder = os.open(Path.home() / ".wxpusher-jupyter",
                     os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(folder)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise PermissionError
        fd = os.open("spt", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    finally:
        os.close(folder)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600):
            raise PermissionError
        raw = stream.read(4097)
    if len(raw) > 4096 or not re.fullmatch(rb"SPT_[a-zA-Z0-9_-]+(?:\r?\n)?", raw):
        raise ValueError
    return raw.rstrip().decode("ascii")


def _ok(item):
    return (isinstance(item, dict) and item.get("code") == 1000
            and item.get("success", True) is True)


def _send(text):
    """Use a direct, single HTTPS request. Never print remote content."""
    if text not in (_TEST, _DONE, _FAILED):
        return False
    try:
        body = json.dumps({"spt": _read_spt(), "content": text,
                           "contentType": 1}).encode("utf-8")
        with closing(HTTPSConnection("wxpusher.zjiecode.com", timeout=4)) as conn:
            conn.set_debuglevel(0)
            conn.request("POST", "/api/send/message/simple-push", body,
                         {"Content-Type": "application/json; charset=utf-8"})
            response = conn.getresponse()
            if response.status != 200:
                return False
            raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            return False
        data = json.loads(raw)
        if not _ok(data):
            return False
        items = data.get("data")
        return isinstance(items, list) and len(items) == 1 and _ok(items[0])
    except Exception:
        # Exceptions may include remote output or details from a local file.
        return False


class _Watcher:
    def __init__(self, shell):
        self.shell = shell
        self.seconds = 60
        self.enabled = False
        self.failures_only = False
        self.once = False
        self.starts = []

    def pause(self):
        self.enabled = False
        self.once = False
        # Ignore cells during which the mode changed, even if nested.
        self.starts[:] = [None] * len(self.starts)

    def before(self, info):
        if not info.raw_cell or info.raw_cell.isspace():
            return
        self.starts.append(None if self.starts else monotonic())

    def after(self, result):
        # IPython may dispatch only a post event for a blank cell.
        if not self.starts:
            return
        if result is not None:
            raw = result.info.raw_cell
            if not raw or raw.isspace():
                return
        start = self.starts.pop()
        if start is None:
            return
        # A single-cell watch expires even if no message qualifies, or delivery fails.
        deliver = self.enabled
        if self.once:
            self.pause()
            _note("单次监听已结束，后续单元仅本地预览。")
        if result is None or monotonic() - start < self.seconds:
            return
        if self.failures_only and result.success:
            return
        errors = (result.error_before_exec, result.error_in_exec)
        if any(isinstance(exc, _CANCEL) for exc in errors):
            return
        text = _DONE if result.success else _FAILED
        if not deliver:
            _note("本地预览 " + text)
        elif _send(text):
            _note("接口已受理 " + text)
        else:
            self.pause()
            _note("未确认受理，已切回本地预览，未重试。" + text)


def _paused():
    if _active is None:
        raise RuntimeError("请先在当前内核运行 %load_ext wxpusher_notify")
    _active.pause()
    return _active


def _configure(seconds, failures_only, once=False):
    watcher = _paused()
    if type(seconds) is not int or seconds < 1:
        raise ValueError("请用正整数指定秒数")
    if type(failures_only) is not bool or type(once) is not bool:
        raise ValueError("failures_only 和 once 只能用 True 或 False")
    watcher.seconds = seconds
    watcher.failures_only = failures_only
    return watcher


def _policy(watcher):
    mode = "只报失败" if watcher.failures_only else "完成或失败"
    return f"阈值 {watcher.seconds} 秒，{mode}。"


def preview(seconds=60, *, failures_only=False):
    """Disable delivery and preview matching long cells locally."""
    watcher = _configure(seconds, failures_only)
    _note("本地预览，" + _policy(watcher))


def test():
    """Switch to preview and send exactly one test message on explicit request."""
    _paused()
    if _send(_TEST):
        _note("测试已受理。请在手机核实收件，当前仍为本地预览。")
    else:
        _note("未确认测试受理。请检查本地配置和网络，当前为本地预览。")


def enable(seconds=60, *, failures_only=False, once=False):
    """Enable real notifications. With once=True, watch only the next outer cell."""
    watcher = _configure(seconds, failures_only, once)
    try:
        _read_spt()
    except Exception:
        _note("请检查本地配置，当前为本地预览。")
        return
    watcher.once = once
    watcher.enabled = True
    scope = "仅下一格" if once else "后续单元"
    _note(f"已开启手机提醒，{scope}，" + _policy(watcher))


def load_ipython_extension(ipython):
    global _active
    if _active is not None:
        if _active.shell is not ipython:
            raise RuntimeError("当前进程已有活动的 IPython 会话")
        return
    watcher = _Watcher(ipython)
    ipython.events.register("pre_run_cell", watcher.before)
    try:
        ipython.events.register("post_run_cell", watcher.after)
    except BaseException:
        ipython.events.unregister("pre_run_cell", watcher.before)
        raise
    _active = watcher


def unload_ipython_extension(ipython):
    global _active
    if _active is None or _active.shell is not ipython:
        return
    _active.pause()
    for event, callback in (("pre_run_cell", _active.before),
                            ("post_run_cell", _active.after)):
        with suppress(ValueError):
            ipython.events.unregister(event, callback)
    _active.starts.clear()
    _active = None
