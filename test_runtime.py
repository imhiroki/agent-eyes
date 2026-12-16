import threading
import unittest
from unittest.mock import Mock, patch

from agent_eyes.cdp import CdpClient, CdpError
from agent_eyes.worker import Worker


class RuntimeTests(unittest.TestCase):
    @patch("subprocess.run")
    def test_missing_windows_abort_before_input(self, run):
        for task in ("report", "calc", "browse"):
            with self.subTest(task=task):
                worker = Worker("a", "A", "#fff", Mock())
                worker.display_id = 1
                worker.client = Mock()
                worker.client.call_tool.return_value = ("no_new_window", None)
                worker.run_task(task)
                self.assertEqual(worker.status, "error")
                worker.client.call_tool.assert_called_once()
                self.assertEqual(worker.client.call_tool.call_args.args[0], "launch_app")

                worker.client.call_tool.return_value = ('{"window":{"windowId":12}}', None)
                worker._launch("TextEdit")
                run.assert_not_called()

    @patch("agent_eyes.cdp.urllib.request.urlopen")
    @patch("agent_eyes.cdp._Ws")
    def test_disconnect_releases_pending_request(self, socket, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = (
            b'{"webSocketDebuggerUrl":"ws://localhost/example"}')
        sent, dropped = threading.Event(), threading.Event()
        socket.return_value.send_text.side_effect = lambda _: sent.set()

        def disconnect():
            dropped.wait(2)
            raise OSError("disconnected")

        socket.return_value.recv_text.side_effect = disconnect
        client = CdpClient("http://localhost")
        errors = []

        def call():
            try:
                client.call("Page.enable", timeout=10)
            except CdpError as exc:
                errors.append(exc)

        pending = threading.Thread(target=call)
        pending.start()
        self.assertTrue(sent.wait(1))
        blocked = threading.Event()
        release = threading.Event()

        def stalled_send(_):
            blocked.set()
            release.wait(2)
            raise TimeoutError()

        socket.return_value.send_text.side_effect = stalled_send
        sending = threading.Thread(target=call)
        sending.start()
        self.assertTrue(blocked.wait(1))
        queued = threading.Thread(target=call)
        queued.start()
        dropped.set()
        pending.join(1)
        self.assertFalse(pending.is_alive())
        release.set()
        sending.join(1)
        queued.join(1)
        client._reader.join(1)
        self.assertFalse(client._reader.is_alive())
        self.assertEqual(socket.return_value.send_text.call_count, 2)
        socket.return_value.sock.shutdown.assert_called_once()
        socket.return_value.sock.close.assert_called_once()
        self.assertEqual(len(errors), 3)
        self.assertTrue(client.closed)
        self.assertFalse(client._pending)

    def test_closed_window_can_be_relaunched(self):
        worker = Worker("a", "A", "#fff", Mock())
        worker.client = Mock()
        worker.window_id = 3
        from agent_eyes.worker import McpError
        worker.client.call_tool.return_value = ('{"windows":{}}', None)
        with self.assertRaises(McpError):
            worker._launch("TextEdit")
        self.assertEqual(worker.window_id, 3)
        worker.client.call_tool.side_effect = [
            ('{"windows":[]}', None), ('{"window":{"windowId":4}}', None)]
        worker._launch("TextEdit")
        self.assertEqual(worker.window_id, 4)

    def test_busy_slot_and_thread_failure(self):
        from agent_eyes.server import Wall, t
        wall = Wall()
        lock = wall.workers["a"].lane.busy
        with lock:
            self.assertFalse(wall.run_task("a", "report"))
            self.assertEqual(wall.route_voice("report"), t("busy"))
        with patch("threading.Thread.start", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                wall.run_task("a", "report")
        self.assertFalse(lock.locked())
