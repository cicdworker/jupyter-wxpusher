"""Offline tests. Both the credential reader and HTTPS client are replaced."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from IPython.core.interactiveshell import InteractiveShell

import wxpusher_notify as wn


ACCEPTED = {"code": 1000, "success": True, "data": [{"code": 1000}]}
FAKE = "SPT_" + "synthetic"


class Offline(unittest.TestCase):
    def replace(self, name, **kwargs):
        swap = patch.object(wn, name, **kwargs)
        self.addCleanup(swap.stop)
        return swap.start()

    def setUp(self):
        self.client = self.replace("HTTPSConnection")
        self.conn = self.client.return_value
        self.resp = self.conn.getresponse.return_value
        self.resp.status = 200
        self.resp.read.return_value = json.dumps(ACCEPTED).encode()
        self.credential = self.replace("_read_spt", return_value=FAKE)
        self.notes = []
        self.replace("_note", side_effect=self.notes.append)


class ShellTests(Offline):
    def setUp(self):
        super().setUp()
        self.shell = InteractiveShell.instance()
        self.hooks = self.callbacks()
        self.addCleanup(self.unload)
        self.replace("monotonic", side_effect=lambda: self.clock)
        self.clock = 0
        self.shell.user_ns["advance_demo"] = self.advance
        self.addCleanup(self.shell.user_ns.pop, "advance_demo")
        self.cell("%load_ext wxpusher_notify\nimport wxpusher_notify as wn")

    def callbacks(self):
        return [list(self.shell.events.callbacks[event])
                for event in ("pre_run_cell", "post_run_cell")]

    def advance(self, seconds):
        self.clock += seconds

    def cell(self, source, silent=False):
        out = StringIO()
        with redirect_stderr(out), redirect_stdout(out):
            return self.shell.run_cell(source, silent=silent)

    def unload(self):
        if wn._active is not None:
            self.cell("%unload_ext wxpusher_notify")
        self.assertIsNone(wn._active)
        self.assertEqual(self.callbacks(), self.hooks)

    def test_default_preview_result_and_threshold(self):
        self.cell("advance_demo(59)")
        self.assertEqual(self.notes, [])
        result = self.cell("advance_demo(60)\n6 * 7")
        self.assertEqual(result.result, 42)
        self.assertEqual(self.notes, ["本地预览 " + wn._DONE])
        self.credential.assert_not_called()
        self.client.assert_not_called()

    def test_nested_blank_and_silent(self):
        self.cell("wn.preview(2)")
        self.notes.clear()
        self.cell("advance_demo(10)", silent=True)
        self.cell("   ")
        self.assertFalse(self.notes)
        self.cell("get_ipython().run_cell('  ')\n"
                  "get_ipython().run_cell('advance_demo(2)')\nadvance_demo(1)")
        self.assertEqual(self.notes, ["本地预览 " + wn._DONE])
        self.assertFalse(wn._active.starts)

    def test_cell_failure_and_cancellation(self):
        self.cell("wn.enable(2)")
        for exc in ("KeyboardInterrupt", "asyncio.CancelledError",
                    "concurrent.futures.CancelledError", "SystemExit"):
            r = self.cell(f"import asyncio, concurrent.futures\nadvance_demo(3)\nraise {exc}")
            self.assertFalse(r.success)
        self.client.assert_not_called()
        r = self.cell("advance_demo(3)\nraise ValueError('do not transmit')")
        self.assertIsInstance(r.error_in_exec, ValueError)
        self.assertEqual(str(r.error_in_exec), "do not transmit")
        self.conn.request.assert_called_once()
        body = json.loads(self.conn.request.call_args.args[2])
        self.assertEqual(body, {"content": wn._FAILED, "spt": FAKE, "contentType": 1})
        self.assertNotIn("do not transmit", str(self.notes))

    def test_failures_only_preview_skips_success_and_short_error(self):
        self.cell("wn.preview(2, failures_only=True)")
        self.notes.clear()
        self.cell("advance_demo(3)")
        self.cell("advance_demo(1)\nraise ValueError('short')")
        self.assertFalse(self.notes)
        self.cell("advance_demo(2)\nraise ValueError('long')")
        self.assertEqual(self.notes, ["本地预览 " + wn._FAILED])
        self.credential.assert_not_called()
        self.client.assert_not_called()

    def test_failures_only_persists_until_reconfigured(self):
        self.cell("wn.enable(2, failures_only=True)")
        self.cell("advance_demo(3)")
        self.cell("advance_demo(2)\nraise KeyboardInterrupt")
        self.client.assert_not_called()
        self.cell("advance_demo(2)\nraise RuntimeError('local')")
        self.cell("advance_demo(3)")
        self.cell("advance_demo(2)\nraise ValueError('local')")
        self.cell("wn.enable(2)")
        self.cell("advance_demo(2)")
        sent = [json.loads(call.args[2])['content'] for call in self.conn.request.call_args_list]
        self.assertEqual(sent, [wn._FAILED, wn._FAILED, wn._DONE])

    def test_once_consumed_by_short_cancelled_or_filtered_cell(self):
        for source in ("advance_demo(1)", "advance_demo(2)",
                       "advance_demo(2)\nraise KeyboardInterrupt",
                       "advance_demo(2)\nraise SystemExit", "1 +"):
            with self.subTest(source=source):
                self.cell("wn.enable(2, failures_only=True, once=True)")
                self.assertTrue(wn._active.enabled)
                self.cell(source)
                self.assertFalse(wn._active.enabled)
                self.assertFalse(wn._active.once)
                self.cell("advance_demo(2)\nraise RuntimeError('local')")
                self.assertEqual(self.notes[-1], "本地预览 " + wn._FAILED)
        self.client.assert_not_called()

    def test_once_ignores_blank_silent_and_nested_executions(self):
        self.cell("wn.enable(2, once=True)")
        self.cell("   ")
        self.cell("advance_demo(3)", silent=True)
        self.assertTrue(wn._active.enabled)
        self.cell("get_ipython().run_cell('advance_demo(3)')\nadvance_demo(1)")
        self.assertFalse(wn._active.enabled)
        self.cell("advance_demo(3)")
        self.conn.request.assert_called_once()
        self.assertEqual(json.loads(self.conn.request.call_args.args[2])['content'], wn._DONE)
        self.assertEqual(self.notes[-1], "本地预览 " + wn._DONE)

    def test_once_failure_disarms_before_request(self):
        self.cell("wn.enable(1, failures_only=True, once=True)")
        states = []
        self.conn.request.side_effect = lambda *args: states.append(wn._active.enabled)
        failed = self.cell("advance_demo(1)\nraise RuntimeError('sensitive example')")
        self.assertFalse(failed.success)
        self.cell("advance_demo(2)\nraise RuntimeError('another failure')")
        self.assertEqual(states, [False])
        body = json.loads(self.conn.request.call_args.args[2])
        self.assertEqual(body, {"spt": FAKE, "contentType": 1, "content": wn._FAILED})
        self.assertNotIn("sensitive example", str(self.notes))

    def test_once_unconfirmed_does_not_retry(self):
        self.cell("wn.enable(2, once=True)")
        self.resp.status = 503
        self.cell("advance_demo(2)")
        self.assertFalse(wn._active.enabled)
        self.assertIn("未确认受理", self.notes[-1])
        self.cell("advance_demo(2)")
        self.conn.request.assert_called_once()

    def test_bad_flags_fail_closed(self):
        for flag in (1, 0, None, 'False', [], {}):
            for name in ("once", "failures_only"):
                with self.subTest(name=name, flag=flag):
                    wn.enable(1, once=True)
                    with self.assertRaises(ValueError):
                        wn.enable(1, **{name: flag})
                    self.assertFalse(wn._active.enabled)
                    self.assertFalse(wn._active.once)
        self.client.assert_not_called()

    def test_manual_test_or_preview_supersedes_pending_once(self):
        self.cell("wn.enable(1, once=True)")
        self.cell("wn.preview(1)")
        self.cell("advance_demo(1)")
        self.client.assert_not_called()
        self.cell("wn.enable(1, once=True)")
        self.cell("wn.test()")
        self.cell("advance_demo(1)")
        self.conn.request.assert_called_once()
        self.assertFalse(wn._active.once)
        self.assertEqual(json.loads(self.conn.request.call_args.args[2])['content'], wn._TEST)

    def test_control_cells_and_manual_test(self):
        self.cell("advance_demo(99)\nwn.test()")
        self.assertFalse(wn._active.enabled)
        self.conn.request.assert_called_once()
        self.assertEqual(json.loads(self.conn.request.call_args.args[2])["content"], wn._TEST)
        self.cell("wn.enable(1)\nadvance_demo(100)")
        self.assertTrue(wn._active.enabled)
        self.cell("advance_demo(1)\nwn.preview(1)")
        self.assertFalse(wn._active.enabled)
        self.cell("advance_demo(1)")
        self.conn.request.assert_called_once()

    def test_failed_send_disarms_and_preserves_cell_result(self):
        self.cell("wn.enable(1)")
        self.conn.getresponse.side_effect = TimeoutError(FAKE)
        self.assertEqual(self.cell("advance_demo(1)\n40 + 2").result, 42)
        self.assertFalse(wn._active.enabled)
        self.cell("advance_demo(2)")
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()
        self.assertNotIn(FAKE, str(self.notes))

    def test_configuration_errors_disarm(self):
        for bad in (True, 0, -1, 1.5, "2"):
            wn.enable(2)
            with self.assertRaises(ValueError):
                wn.enable(bad)
            self.assertFalse(wn._active.enabled)
        self.credential.side_effect = ValueError(FAKE)
        wn.enable(2)
        self.assertFalse(wn._active.enabled)
        self.client.assert_not_called()
        self.assertNotIn(FAKE, str(self.notes))

    def test_load_twice_unload_and_reload(self):
        original = self.callbacks()
        wn.load_ipython_extension(self.shell)
        self.cell("%load_ext wxpusher_notify")
        self.assertEqual(self.callbacks(), original)
        wn.enable(2)
        self.unload()
        with self.assertRaises(RuntimeError):
            wn.test()
        self.cell("advance_demo(100)")
        self.cell("%load_ext wxpusher_notify")
        self.assertFalse(wn._active.enabled)
        self.assertEqual(wn._active.seconds, 60)
        self.client.assert_not_called()


class TransportTests(Offline):
    def test_single_https_request(self):
        self.assertTrue(wn._send(wn._DONE))
        self.client.assert_called_once_with("wxpusher.zjiecode.com", timeout=4)
        self.conn.request.assert_called_once()
        method, path, body, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/api/send/message/simple-push"))
        self.assertEqual(json.loads(body), {"content": wn._DONE, "spt": FAKE, "contentType": 1})
        self.assertIn("application/json", headers["Content-Type"])
        self.resp.read.assert_called_once_with(wn._LIMIT + 1)
        self.conn.close.assert_called_once()

    def test_invalid_response_or_extra_recipient(self):
        for raw in (b"", b"{", b" " * (wn._LIMIT + 1), None, [],
                    {**ACCEPTED, "code": 1001}, {**ACCEPTED, "success": False},
                    {**ACCEPTED, "data": []}, {**ACCEPTED, "data": [{"code": 1001}]},
                    {**ACCEPTED, "data": [{"code": 1000, "success": False}]},
                    {**ACCEPTED, "data": [{"code": 1000}] * 2}):
            self.resp.read.return_value = raw if isinstance(raw, bytes) else json.dumps(raw).encode()
            self.assertFalse(wn._send(wn._DONE))

    def test_no_follow_redirect_or_custom_content(self):
        self.assertFalse(wn._send("untrusted"))
        self.client.assert_not_called()
        self.resp.status = 307
        self.assertFalse(wn._send(wn._DONE))
        self.resp.read.assert_not_called()
        self.conn.request.assert_called_once()


@unittest.skipUnless(os.name == "posix", "POSIX permissions")
class ConfigTests(unittest.TestCase):
    def test_uses_only_private_regular_file(self):
        with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)):
            folder = Path(tmp) / ".wxpusher-jupyter"
            path = folder / "spt"
            folder.mkdir(mode=0o700)
            with self.assertRaises(OSError):
                wn._read_spt()
            path.write_text(FAKE + "\n", encoding="ascii")
            path.chmod(0o600)
            self.assertEqual(wn._read_spt(), FAKE)
            for mode1, mode2 in ((0o755, 0o600), (0o700, 0o644)):
                folder.chmod(mode1)
                path.chmod(mode2)
                with self.assertRaises(PermissionError):
                    wn._read_spt()
            path.chmod(0o600)
            for value in ("", "SPT_", "abc", FAKE + "\n" + FAKE, FAKE + "a" * 4096):
                path.write_text(value, encoding="ascii")
                with self.assertRaises(ValueError):
                    wn._read_spt()
            path.rename(folder / "other")
            path.symlink_to("other")
            with self.assertRaises(OSError):
                wn._read_spt()


if __name__ == "__main__":
    unittest.main()
