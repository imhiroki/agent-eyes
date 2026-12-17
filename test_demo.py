import threading
import unittest
from unittest.mock import Mock, patch

from agent_eyes import server
from agent_eyes.server import Wall
from agent_eyes.strings import STRINGS, t
from agent_eyes.worker import McpError


class Demo(unittest.TestCase):
    def setUp(self):
        self.wall = Wall()

    def test_parallel_and_stop(self):
        ready = threading.Barrier(3, timeout=2)
        a, b = (self.wall.workers[key] for key in "ab")

        def task(worker):
            def run(*args):
                ready.wait()
                worker.lane.wait(3)
            return run

        for worker in (a, b):
            worker.run_task = task(worker)
        self.wall.route_voice("デモ開始")
        ready.wait()
        self.assertFalse(self.wall.run_task("a", "report"))
        self.wall.route_voice("Aの方だけ止めて")
        self.assertTrue(a.lane.busy.acquire(timeout=1))
        self.assertEqual(a.status, "stopped")
        self.assertFalse(b.lane.cancel.is_set())
        self.assertIn(t("working"), self.wall.route_voice("今どこまで？"))
        self.wall.route_voice("stop all")
        self.assertTrue(b.lane.busy.acquire(timeout=1))
        self.assertEqual(b.status, "stopped")

    def test_start_resets_stale_preview(self):
        for slot in "ab":
            worker = self.wall.workers[slot]
            idle = worker.svg
            worker.pointer = pointer = {"x": .2, "y": .7}
            worker.svg = b"<svg>stale</svg>"
            seen = []
            with patch("agent_eyes.server.threading.Thread") as thread:
                thread.return_value.start.side_effect = lambda: seen.append(worker.svg)
                self.assertTrue(self.wall.run_task(slot, "report"))
            self.assertEqual(seen, [idle])
            self.assertEqual(worker.pointer, pointer)

    def test_scripted_calculation_stays_in_memory_and_stops_mid_glide(self):
        b = self.wall.workers["b"]
        wait, glide = b.lane.wait, b._glide
        b.lane.wait = lambda seconds=0: wait(0)
        def stop_while_gliding(*target):
            b.lane.wait = lambda seconds=0: (b.lane.cancel.set(), wait(0))
            glide(*target)
        with patch("subprocess.Popen", side_effect=AssertionError("launched")), \
                patch("agent_eyes.worker.McpClient", side_effect=AssertionError("launched")):
            for status in ("done", "stopped"):
                self.assertTrue(self.wall.run_task("b", "calc"))
                self.assertTrue(b.lane.busy.acquire(timeout=5))
                b.lane.busy.release()
                self.assertEqual(b.status, status)
                if status == "done":
                    self.assertIn("384", server.EVENTS[-1]["text"])
                    self.assertIn(b"384", b.svg)
                    b._glide = stop_while_gliding

    def test_decision(self):
        c = self.wall.workers["c"]
        c.status = "waiting"
        self.wall.decision_id = "current"
        self.wall.route_voice("はい。", "old")
        self.assertFalse(self.wall.decision.is_set())
        self.wall.route_voice("はい。", "current")
        self.assertTrue(self.wall.decision.is_set())
        self.wall.route_voice("いいえ", "current")
        self.assertFalse(c.lane.cancel.is_set())
        self.assertFalse(self.wall.workers["a"].lane.cancel.is_set())

    def test_window(self):
        a = self.wall.workers["a"]
        a.client = Mock()
        a.client.call_tool.return_value = ("no_new_window", None)
        with self.assertRaises(McpError):
            a._launch("TextEdit")

    def test_translations(self):
        self.assertEqual(STRINGS["en"].keys(), STRINGS["ja"].keys())

    def test_pause_resume(self):
        b = self.wall.workers["b"]
        b.status = "working"
        self.wall.route_voice("pause B")
        self.assertTrue(b.lane.paused.is_set())
        self.assertIn(t("paused"), self.wall.route_voice("how is B doing?"))
        self.wall.route_voice("Bを再開")
        self.assertFalse(b.lane.paused.is_set())

    def test_targeted_stop(self):
        for phrase in ("Stop A please", "エージェントAを止めて", "A、止めて", "stop agent A", "Aを止めて"):
            wall = Wall()
            wall.route_voice(phrase)
            self.assertEqual([w.lane.cancel.is_set() for w in wall.workers.values()],
                             [True, False, False])
        self.assertEqual(self.wall.route_voice("stop D"), t("clarify"))
        self.assertFalse(any(w.lane.cancel.is_set() for w in self.wall.workers.values()))

    @patch.dict("os.environ", AGENT_EYES_LLM="")
    @patch("agent_eyes.server.emit")
    def test_browser_input(self, emit):
        for answer in ("approve", "reject", "stop C", "changed"):
            wall = Wall()
            worker = wall.workers["c"]
            worker.client = Mock()
            worker.lane.wait = lambda seconds=0: type(worker.lane).wait(worker.lane)
            worker.client.closed = False

            def respond(method, params):
                expression = params.get("expression", "")
                value = answer != "changed" if "elementFromPoint" in expression else {"x": 1, "y": 2}
                return {"result": {"value": value}}

            worker.client.call.side_effect = respond
            worker.screenshot = Mock()
            waiting = threading.Event()
            emit.side_effect = lambda slot, kind, text, *args: waiting.set() if kind == "decision" else None
            wall.route_voice("approval demo")
            self.assertTrue(waiting.wait(1))
            def presses():
                return sum(call.args[0] == "Input.dispatchMouseEvent" and
                           call.args[1]["type"] == "mousePressed"
                           for call in worker.client.call.call_args_list)
            self.assertEqual(presses(), 0)
            self.assertEqual(worker.status, "waiting")
            wall.route_voice("approve" if answer == "changed" else answer, wall.decision_id)
            self.assertTrue(worker.lane.busy.acquire(timeout=1))
            self.assertEqual(presses(), int(answer == "approve"))
            self.assertEqual(worker.status, {"approve": "done", "changed": "error"}.get(answer, "stopped"))

    def test_fixed_tasks(self):
        from agent_eyes.server import valid_task
        for slot, kind in zip("abc", ["report", "calc", "browse"]):
            task = {"slot": slot, "kind": kind}
            self.assertTrue(valid_task(task))
            self.assertFalse(valid_task(dict(task, payload={"url": "https://example.org"})))
        self.assertFalse(valid_task({"slot": "a", "kind": "browse"}))
        self.assertFalse(valid_task({"slot": "b", "kind": "browse"}))

    def test_resume_during_approval(self):
        c = self.wall.workers["c"]
        c.status = "waiting"
        c.lane.paused.set()
        self.wall.route_voice("resume C")
        self.assertFalse(c.lane.paused.is_set())
        self.assertEqual(c.status, "waiting")
        self.assertFalse(self.wall.decision.is_set())

    def test_stop_priority(self):
        self.wall.route_voice("pause B and stop all")
        self.assertTrue(all(worker.lane.cancel.is_set() for worker in self.wall.workers.values()))

    def test_negative_commands(self):
        for phrase in ("全部止めないで", "Do not stop all", "stop allocating",
                       "全部止めてほしくない", "全員停止するな",
                       "全部止めて、ほしくない", "全員停止、するな"):
            self.wall.route_voice(phrase)
            self.assertFalse(any(worker.lane.cancel.is_set() for worker in self.wall.workers.values()))
        self.wall.route_voice("stop all and pause B")
        self.assertTrue(all(worker.lane.cancel.is_set() for worker in self.wall.workers.values()))


    def test_stop_all_after_negated_pause(self):
        for phrase in ("Bを一時停止しないで、全部止めて", "Bを一時停止しないで全部止めて"):
            wall = Wall()
            wall.route_voice(phrase)
            self.assertTrue(all(worker.lane.cancel.is_set() for worker in wall.workers.values()))

    def test_negated_actions(self):
        self.wall.run_task = Mock()
        for text in ("No report", "計算はやめて", "全部停止、しなくていい", "Don't, stop all.", "No demo, please.", "デモはやめて"):
            self.wall.route_voice(text)
        self.wall.run_task.assert_not_called()
        self.assertFalse(any(w.lane.cancel.is_set() for w in self.wall.workers.values()))

    def test_global_stop_generation(self):
        for text in ("全停止！", "please stop", "stop please", "Don't! Stop all!"):
            wall = Wall()
            before = wall.generation
            wall.route_voice(text)
            self.assertEqual(wall.generation, before + 1, text)
            self.assertTrue(all(w.lane.cancel.is_set() for w in wall.workers.values()))

    def test_window_ownership(self):
        worker = self.wall.workers["a"]
        worker.client = Mock()
        for reply in ('{"window":null}', '{"window":{"windowId":8},"reason":"recovered"}', 'invalid'):
            worker.client.call_tool.return_value = (reply, None)
            with self.assertRaises(McpError):
                worker._launch("TextEdit")

    def test_pause_at_completion(self):
        worker = self.wall.workers["a"]
        def finish(*args):
            worker.lane.paused.set()
            worker.status = "done"
        worker.run_task = finish
        self.wall.run_task("a", "report")
        self.assertTrue(worker.lane.busy.acquire(timeout=1))
        self.assertEqual(worker.status, "done")
