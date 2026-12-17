import unittest
from unittest.mock import Mock, patch

from agent_eyes.cdp import CdpClient, CdpError
from agent_eyes.server import Wall
from agent_eyes.worker import McpError


def post_voice(text, client, sequence, generation, **extra):
    import io
    import json
    from agent_eyes.server import Handler
    data = json.dumps(dict(text=text, defer=True, client=client, sequence=sequence,
                           generation=generation, **extra)).encode()
    request = Mock(path="/voice", headers={"Content-Length":str(len(data))}, rfile=io.BytesIO(data))
    Handler.do_POST(request)
    return request._json.call_args.args[0]


class GuardTests(unittest.TestCase):
    def test_recheck_after_pause_and_resume_during_validation(self):
        wall = Wall()
        worker = wall.workers["c"]
        worker.client, worker._move_cursor = Mock(), Mock()
        checked = []

        def evaluate(method, params):
            self.assertEqual(method, "Runtime.evaluate")
            if not checked:
                wall.route_voice("pause C")
                wall.route_voice("resume C")
            checked.append(method)
            return {"result": {"value": len(checked) == 1}}

        worker.status, worker.client.call.side_effect = "working", evaluate
        with self.assertRaises(CdpError):
            worker._click(5, 5)
        self.assertEqual(len(checked), 2)

    def test_replaced_window_gets_no_input(self):
        worker = Wall().workers["a"]
        worker.window_id, worker.client = 1, Mock()
        worker.client.call_tool.return_value = ('{"windows":[{"windowId":2}]}', None)
        with self.assertRaises(McpError):
            worker._computer("key", text="Return")
        worker.client.call_tool.assert_called_once_with("list_windows", {"display_id": None})

    @patch("agent_eyes.cdp._Ws", side_effect=OSError)
    @patch("agent_eyes.cdp.urllib.request.urlopen")
    def test_failed_handshake_closes_only_new_tab(self, urlopen, socket):
        urlopen.return_value.__enter__.return_value.read.return_value = (
            b'{"id":"demo","webSocketDebuggerUrl":"ws://localhost/demo"}')
        with self.assertRaises(OSError):
            CdpClient("http://localhost:9224")
        urlopen.assert_called_with("http://localhost:9224/json/close/demo", timeout=3)

    def test_stop_does_not_discard_another_workers_approval(self):
        from agent_eyes.server import is_stop
        wall = Wall()
        c = wall.workers["c"]
        wall.decision_id = "request"
        c.status = "waiting"
        before = wall.generation
        wall.route_voice("stop A")
        with patch.object(wall, "run_task") as start:
            wall._route("report", None, before)
            start.assert_not_called()
        wall._route("no", "request", before - 1)
        self.assertEqual(wall.decision_id, "request")
        wall._route("yes", "request", before)
        self.assertTrue(wall.decision.is_set())
        self.assertFalse(any(map(is_stop, ("Bを一時停止", "全部止めないで"))))
        self.assertTrue(is_stop("stop A"))
        for phrase in ("Please stop all! Please stop all!", "Stop all, please. Stop all, please.", "全停止！", "Stop all! Stop all!", "全部止めて。全部止めて。"):
            wall = Wall()
            self.assertTrue(is_stop(phrase))
            wall.route_voice(phrase)
            self.assertGreater(wall.barrier, wall.session)
            self.assertTrue(all(w.lane.cancel.is_set() for w in wall.workers.values()))

    def test_cancel_during_window_check_prevents_launch(self):
        from agent_eyes.call import Cancelled
        worker = Wall().workers["a"]
        worker.window_id, worker.client = 5, Mock()

        def closed(*args):
            worker.lane.cancel.set()
            return '{"windows":[]}', None

        worker.client.call_tool.side_effect = closed
        with self.assertRaises(Cancelled):
            worker._launch("TextEdit")
        self.assertEqual(worker.client.call_tool.call_count, 1)

    def test_voice_rejects_before_stop_generation(self):
        import io, json
        from agent_eyes.server import Handler
        wall = Wall()
        handler = Mock()
        body = json.dumps({"text": "report", "defer": True, "generation": wall.generation}).encode()
        handler.headers = {"Content-Length": str(len(body))}
        handler.path, handler.rfile = "/voice", io.BytesIO(body)
        wall.route_voice("stop all")
        with patch("agent_eyes.server.WALL", wall), patch.object(wall, "run_task") as start:
            Handler.do_POST(handler)
            start.assert_not_called()
        handler._json.assert_called_once_with({"ok": False, **wall.clock()})

    def test_task_mapping(self):
        wall = Wall()
        with patch.object(wall, "run_task") as start:
            for text, slot, kind in (("report", "a", "report"), ("calc", "b", "calc"),
                                     ("browser", "c", "browse")):
                wall.route_voice(text)
                start.assert_called_once_with(slot, kind)
                start.reset_mock()
            wall.route_voice("デモ開始")
            self.assertEqual([args.args for args in start.call_args_list],
                             [("a", "report"), ("b", "calc")])

            start.reset_mock()
            with wall.workers["b"].lane.busy:
                wall.route_voice("demo")
                start.assert_not_called()

    def test_target_identity_expression(self):
        import subprocess
        worker = Wall().workers["c"]
        worker.client, worker._move_cursor = Mock(), Mock()
        worker.client.call.return_value = {"result": {"value": False}}
        with self.assertRaises(CdpError):
            worker._click(5, 5)
        expression = worker.client.call.call_args.args[1]["expression"]
        subprocess.run(["node", "-e", """
            const assert = require('node:assert/strict');
            const vm = require('node:vm');
            const check = new vm.Script(process.argv[1]);
            for (const change of ['none', 'replace', 'edit', 'navigate']) {
              const item = {outerHTML: 'summary'};
              const scope = {
                window: {approvedTarget:item, approvedMarkup:item.outerHTML, approvedPage:'demo'},
                document: {elementFromPoint: () => change === 'replace' ? {...item} : item},
                location: {href:change === 'navigate' ? 'other' : 'demo'}
              };
              if (change === 'edit') item.outerHTML = 'changed';
              assert.equal(check.runInNewContext(scope), change === 'none');
            }
        """, expression], check=True)

    def test_stop_scope_and_stale_resume(self):
        from agent_eyes.server import is_stop
        wall = Wall()
        before = wall.generation
        for text in ("stop all but B", "stop all, except A", "全部止めて、ほしくありません",
                     "Do not, please, stop all.", "stop all but do not stop A"):
            wall.route_voice(text)
            self.assertEqual(wall.generation, before)
        self.assertTrue(is_stop("pause B and stop all"))
        wall.route_voice("stop A")
        worker = wall.workers["a"]
        worker.status = "paused"
        worker.lane.paused.set()
        wall._route("resume A", None, before)
        self.assertTrue(worker.lane.paused.is_set())

    def test_urgent_routing_uses_the_same_stop_scope(self):
        from agent_eyes.server import is_stop
        for phrase, scope in (("全停止。状況は？", "abc"), ("Stop all stop all", "abc"), ("Stop A. Please stop A.", "a"),
                              ("Stop A. Please stop all.", "abc"), ("Stop, A, please.", "a"),
                              ("Stop, agent B please.", "b"), ("pause B and stop", "abc"), ("Stop, A.", "a"), ("A。止めて。", "a"),
                              ("全部、止めて", "abc"), ("全員、停止", "abc"), ("Aだけ、止めて", "a"),
                              ("Aの作業を、止めて", "a"), ("Agent A, stop", "a"), ("Aの方は止めて", "a"), ("全部止めて全部止めて", "abc"),
                              ("Stop all! Stop!", "abc"), ("ちょっと待って、全部止めて", "abc"),
                              ("Aを止めて、全部止めて", "abc"), ("pause B, stop all", "abc"),
                              ("エーを止めて", "a"), ("シーを停止", "c"), ("Aの作業を止めて", "a")):
            self.assertTrue(is_stop(phrase), phrase)
            wall = Wall()
            wall.route_voice(phrase)
            self.assertEqual([k for k,w in wall.workers.items() if w.lane.cancel.is_set()], list(scope))

    def test_older_resume_cannot_undo_pause(self):
        wall = Wall()
        worker = wall.workers["a"]
        worker.status = "working"
        before = wall.generation
        wall.route_voice("pause A")
        wall._route("resume A", None, before)
        self.assertTrue(worker.lane.paused.is_set())
        acknowledged = {"a": wall.generation}
        wall.route_voice("pause B")
        acknowledged["b"] = wall.generation
        wall._route("resume A", None, before, acknowledged)
        self.assertFalse(worker.lane.paused.is_set())

    @patch("agent_eyes.cdp.urllib.request.urlopen")
    @patch("agent_eyes.cdp._Ws")
    def test_reader_disconnect_closes_tab_once(self, socket, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = (
            b'{"id":"demo","webSocketDebuggerUrl":"ws://localhost/demo"}')
        socket.return_value.recv_text.side_effect = OSError
        client = CdpClient("http://localhost:9224")
        client._reader.join(1)
        client.close()
        self.assertEqual(urlopen.call_count, 2)
        urlopen.assert_called_with("http://localhost:9224/json/close/demo", timeout=3)

    def test_previous_tasks_cannot_control_the_next_run(self):
        wall = Wall()
        before = wall.generation
        with patch("threading.Thread.start"):
            wall.run_task("a", "report")
        worker = wall.workers["a"]
        wall._route("pause A", None, before)
        self.assertFalse(worker.lane.paused.is_set())
        wall._route("pause A", None, before, {"a": wall.started_at["a"]})
        self.assertTrue(worker.lane.paused.is_set())
        worker.lane.busy.release()

    def test_stop_while_start_response_is_pending(self):
        import io
        import json
        from agent_eyes.server import Handler
        wall = Wall()
        before = wall.generation

        def post(text, client, sequence):
            data = dict(text=text, client=client, sequence=sequence, generation=before, defer=True)
            body = json.dumps(data).encode()
            handler = Mock(path="/voice", headers={"Content-Length":str(len(body))}, rfile=io.BytesIO(body))
            Handler.do_POST(handler)

        with patch("agent_eyes.server.WALL", wall), patch("threading.Thread.start"):
            post("demo", "caller", 2)
            a, b = wall.workers["a"], wall.workers["b"]
            self.assertTrue(a.lane.busy.locked())
            post("stop A", "other", 3)
            post("stop A", "caller", 1)
            self.assertFalse(a.lane.cancel.is_set())
            post("stop A", "caller", 3)
            self.assertTrue(a.lane.cancel.is_set())
            self.assertFalse(b.lane.cancel.is_set())

    def test_repetition_does_not_expand_a_stop_to_other_workers(self):
        from agent_eyes.server import is_stop
        for phrase in ("Aだけ止めて、止めて。", "Stop A, stop!", "Aを止めて止めて", "stop A stop",
                       "A stop stop", "A だけ、止めて", "Aを止めて、ください。"):
            with self.subTest(phrase=phrase):
                wall = Wall()
                wall.decision_id = "still waiting"
                wall.workers["c"].status = "waiting"
                wall.workers["b"].status = "working"
                self.assertTrue(is_stop(phrase))
                wall.route_voice(phrase)
                self.assertEqual([key for key,w in wall.workers.items() if w.lane.cancel.is_set()], ["a"])
                self.assertEqual(wall.decision_id, "still waiting")
                self.assertEqual(wall.barrier, wall.session)
        for phrase in ("Stop, all!", "Stop. Everything.", "status stop all", "Aを止めて、全部止めて"):
            wall = Wall()
            self.assertTrue(is_stop(phrase))
            wall.route_voice(phrase)
            self.assertTrue(all(w.lane.cancel.is_set() for w in wall.workers.values()))

    def test_replayed_manual_stop_cannot_cancel_a_new_task(self):
        import io
        import json
        from agent_eyes.server import Handler
        wall = Wall()
        data = json.dumps(dict(text="stop all", defer=True, manual=True, generation=wall.generation)).encode()
        with patch("agent_eyes.server.WALL", wall), patch("threading.Thread.start"):
            request = Mock(path="/voice", headers={"Content-Length":str(len(data))})
            request.rfile = io.BytesIO(data)
            Handler.do_POST(request)
            self.assertTrue(wall.workers["a"].lane.cancel.is_set())
            wall.run_task("a", "report")
            request.rfile = io.BytesIO(data)
            Handler.do_POST(request)
            self.assertFalse(wall.workers["a"].lane.cancel.is_set())

    def test_connected_and_repeated_commands(self):
        from agent_eyes.server import is_stop
        for phrase, expected in [
            ("Stop all Stop, all", "abc"), ("Stop stop, everything", "abc"),
            ("A stop A stop", "a"), ("A stop and A stop", "a"), ("Agent A stop then Agent A stop", "a"),
            ("A stop and A stop and stop all", "abc"), ("Stop A stop A", "a"),
            ("Stop, A. Stop, A. Stop all agents.", "abc"), ("OK. Stop, A. Stop, A.", "a"),
            ("Stop A stop, A, stop, A. Stop all.", "abc"), ("Stop A stop, A, stop, A.", "a"),
            ("Stop. A. Stop. A. Stop all.", "abc"), ("Stop! A! Stop! A! Stop all!", "abc"),
            ("Stop, A, stop, A, stop all.", "abc"), ("Stop, A, stop, A, stop, A.", "a"),
            ("Stop, A stop, A. Stop all.", "abc"), ("Stop, A stop, A.", "a"),
            ("Stop, A. Stop, A.", "a"), ("Stop, A. Stop, A. Stop all.", "abc"), ("Stop, agent A. Stop, agent A.", "a"),
            ("A, stop. A, stop.", "a"), ("Agent A, stop. Agent A, stop.", "a"), ("Stop stop A", "a"),
            ("Aを止めてください全部、止めて", "abc"), ("Aを停止して全部、停止", "abc"), ("Stop agent A stop, agent A. Stop all.", "abc"),
            ("Aを止めて全部、止めて", "abc"), ("Stop A stop, A. Stop all.", "abc"), ("A、止めてA、止めて", "a"),
            ("Aを止めてください全部止めて", "abc"), ("Aを停止して全部停止", "abc"),
            ("Aを止めてくださいAを止めてください", "a"), ("A stop stop everything", "abc"),
            ("Stop A stop A stop all", "abc"), ("Stop A stop A stop A", "a"),
            ("Stop agent A stop agent A stop all", "abc"),
            ("Aを止めてAを止めて", "a"), ("Stop A stop all", "abc"),
            ("Aを止めて全部止めて", "abc"), ("A stop, A stop", "a"),
        ]:
            with self.subTest(phrase=phrase):
                wall = Wall()
                self.assertTrue(is_stop(phrase))
                wall.route_voice(phrase)
                self.assertEqual([k for k,w in wall.workers.items() if w.lane.cancel.is_set()], list(expected))
                self.assertEqual(wall.barrier > wall.session, expected == "abc")

    def test_manual_stop_replay_and_stale_display(self):
        import io
        import json
        from agent_eyes.server import Handler
        wall = Wall()
        initial = wall.generation

        def post(text, sequence, generation, manual=True):
            data = json.dumps(dict(text=text, defer=True, manual=manual, client="panel",
                                   sequence=sequence, generation=generation)).encode()
            request = Mock(path="/voice", headers={"Content-Length":str(len(data))}, rfile=io.BytesIO(data))
            Handler.do_POST(request)
            return request._json.call_args.args[0]

        with patch("agent_eyes.server.WALL", wall), patch("threading.Thread.start"):
            invalid = json.dumps(dict(text="stop all", generation=initial, client=chr(0xd800), sequence=1)).encode()
            request = Mock(path="/voice", headers={"Content-Length":str(len(invalid))}, rfile=io.BytesIO(invalid))
            Handler.do_POST(request)
            request.send_error.assert_called_once_with(400)
            json.dumps(wall.clock(), ensure_ascii=False).encode()
            self.assertFalse(post("status", 1, initial)["stopped_all"])
            self.assertFalse(post("stop A", 2, initial)["stopped_all"])
            wall.route_voice("stop all")
            wall.run_task("a", "report")
            result = post("stop all", 3, initial)
            self.assertTrue(result["stopped_all"])
            self.assertEqual(result["stop_origin"], ("panel", 3))
            self.assertFalse(post("stop all", 3, initial)["ok"])
            self.assertTrue(post("stop all", 4, initial)["ok"])
            self.assertTrue(post("stop all", 6, wall.generation, manual=False)["ok"])
            wall.run_task("b", "calc")
            self.assertFalse(post("stop all", 5, initial)["ok"])
            self.assertFalse(wall.workers["b"].lane.cancel.is_set())
            wall.route_voice("stop all")
            wall.workers["a"].lane.busy.release()
            self.assertTrue(post("report", 9, wall.generation)["ok"])
            self.assertFalse(post("stop all", 8, initial)["ok"])
            self.assertFalse(post("stop all", 8, wall.generation - 1, False)["ok"])
            self.assertFalse(wall.workers["a"].lane.cancel.is_set())
            wall.workers["a"].lane.busy.release()
            wall.run_task("a", "report")
            self.assertFalse(post("stop all", 8, initial)["ok"])

    def test_spoken_stop_all_covers_only_work_active_at_onset(self):
        from agent_eyes.strings import t
        wall = Wall()
        post = post_voice

        def cancelled():
            return [key for key, w in wall.workers.items() if w.lane.cancel.is_set()]

        with patch("agent_eyes.server.WALL", wall), patch("threading.Thread.start"):
            wall.run_task("a", "report")
            wall.run_task("c", "browse")
            onset = wall.generation
            wall.workers["c"].lane.busy.release()
            wall.run_task("c", "browse")  # same-lane replacement, now asking for approval
            wall.workers["c"].status, wall.decision_id = "waiting", "newer"
            post("calc", "caller", 2, onset, manual=True)  # clicked during recognition
            later = wall.generation
            result = post("stop all", "caller", 1, onset)
            self.assertEqual(cancelled(), ["a"])
            self.assertEqual(wall.decision_id, "newer")
            self.assertTrue(result["stopped_all"])
            self.assertEqual(result["reply"], f"A {t('stopped')}. B {t('working')}. C {t('waiting')}")
            self.assertEqual((wall.clock()["stop_reply"], wall.manual_stop), (result["reply"], None))
            self.assertFalse(post("stop all", "caller", 1, onset)["ok"])
            self.assertFalse(post("report", "other", 1, later)["ok"])

            # Stops spoken after the newer work began survive the earlier stop's barrier.
            self.assertEqual(post("stop B", "other", 2, later)["reply"], f"B {t('stopped')}")
            self.assertEqual(cancelled(), ["a", "b"])
            self.assertEqual(post("stop all", "other", 3, later)["reply"], f"A B C {t('stopped')}")
            self.assertIsNone(wall.decision_id)

            for worker in wall.workers.values():
                worker.lane.busy.release()
            onset = wall.generation
            wall.run_task("b", "calc")
            self.assertEqual(post("stop all", "other", 4, onset)["reply"],
                             f"{t('nothing_to_stop')}. B {t('working')}")
            self.assertFalse(wall.workers["b"].lane.cancel.is_set())
            with patch("agent_eyes.server.time.time_ns", return_value=7 * 10 ** 6):
                manual = post("stop all", "other", 5, onset, manual=True)
            self.assertEqual((manual["stop_reply"], manual["manual_stop"]), (None, 7))
            self.assertEqual(cancelled(), ["a", "b", "c"])

        wall = Wall()
        with patch("agent_eyes.server.WALL", wall), patch("threading.Thread.start"):
            wall.run_task("b", "calc")
            onset = wall.generation
            self.assertTrue(post("stop all", "panel", 1, onset, manual=True)["ok"])
            later = wall.generation
            result = post("stop all", "caller", 1, onset)  # spoken before the manual stop
            self.assertEqual((result["ok"], result["reply"]), (False, t("nothing_to_stop")))
            self.assertEqual(wall.barrier, later)
            self.assertTrue(post("report", "other", 1, later)["ok"])
            self.assertTrue(wall.workers["a"].lane.busy.locked())
            self.assertFalse(wall.workers["a"].lane.cancel.is_set())

        for starter in ("caller", "other"):
            with self.subTest(starter=starter):
                wall = Wall()
                with patch("agent_eyes.server.WALL", wall), patch("threading.Thread.start"):
                    wall.run_task("b", "calc")
                    onset = wall.generation
                    self.assertTrue(post("report", starter, 2, onset, manual=True)["ok"])
                    self.assertTrue(wall.workers["a"].lane.busy.locked())
                    result = post("全停止", "caller", 1, onset)
                    self.assertTrue(result["ok"])
                    self.assertEqual(cancelled(), ["b"])
                    self.assertEqual(result["reply"], f"B {t('stopped')}. A {t('working')}")

    def test_spoken_stop_all_uses_onset_time_when_the_poll_is_stale(self):
        from agent_eyes.strings import t
        base = 1_800_000_000_000  # epoch milliseconds
        # B starts at +100, speech at +200, A at +300, and the stop arrives at +400.
        for starter in ("caller", "other"):
            for onset, manual, expected in (
                    (base + 200.5, False, ["b"]), (base + 50, False, []), (base + 401, False, []),
                    (None, False, []), ("bad", False, []), (True, False, []), (-1, False, []),
                    (float("nan"), False, []), (float("inf"), False, []), (10 ** 400, False, []),
                    (base + 50, True, ["a", "b", "c"])):
                with self.subTest(starter=starter, onset=onset, manual=manual), \
                        patch("agent_eyes.server.time.time_ns", return_value=base * 10 ** 6) as now, \
                        patch("threading.Thread.start"):
                    wall = Wall()
                    stale = wall.generation
                    with patch("agent_eyes.server.WALL", wall):
                        now.return_value = (base + 100) * 10 ** 6
                        wall.run_task("b", "calc")
                        now.return_value = (base + 300) * 10 ** 6
                        # A manual stop must be newer than the same client's start.
                        self.assertTrue(post_voice("report", starter, 1 if manual else 3, stale, manual=True)["ok"])
                        now.return_value = (base + 400) * 10 ** 6
                        result = post_voice("stop all", "caller", 2, stale, onset=onset, manual=manual)
                        self.assertEqual([k for k, w in wall.workers.items() if w.lane.cancel.is_set()], expected)
                        if expected == ["b"]:
                            self.assertEqual(result["reply"], f"B {t('stopped')}. A {t('working')}")
                            self.assertFalse(post_voice("stop all", "caller", 2, stale, onset=onset)["ok"])

    def test_initial_html_omits_stop_source(self):
        import io
        import subprocess
        from agent_eyes.server import Handler
        wall = Wall()
        wall.stop_origin = ("private-client", 1)
        request = Mock(path="/", wfile=io.BytesIO())
        with patch("agent_eyes.server.WALL", wall):
            Handler.do_GET(request)
        page = request.wfile.getvalue().decode()
        self.assertNotIn("private-client", page)
        subprocess.run(["node", "--check"], input=page.split("<script>")[1].split("</script>")[0],
                       text=True, check=True)
