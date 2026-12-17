import json
import unittest
from hashlib import sha256
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from agent_eyes.demo import FIELDS, HEIGHT, KEY_HEIGHT, KEY_WIDTH, KEYS, WIDTH, calculator_svg, sheet_svg
from agent_eyes.server import Handler, Wall
from agent_eyes.strings import STRINGS, t


def words(svg):
    return ["".join(node.itertext()) for node in ElementTree.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]


def inside(pointer, left, top, width, height):
    x, y = pointer["x"] * WIDTH, pointer["y"] * HEIGHT
    return left <= x <= left + width and top <= y <= top + height


@patch("agent_eyes.server.EVENTS", [])
class TileTests(unittest.TestCase):
    def setUp(self):
        self.wall = Wall()
        self.a, self.b = self.wall.workers["a"], self.wall.workers["b"]
        self.now = 0

    def run_tile(self, worker, kind, on_wait=lambda count: None):
        """Use a clock that oversleeps 3 ms, with real pause and stop checks."""
        steps = []

        def wait(seconds=0):
            steps.append((self.now, worker.svg, worker.pointer))
            on_wait(len(steps))
            self.now += seconds + .003
            type(worker.lane).wait(worker.lane)

        worker.lane.wait = wait
        with patch("agent_eyes.demo.monotonic", lambda: self.now):
            self.assertTrue(self.wall.run_task(worker.slot, kind))
            self.assertTrue(worker.lane.busy.acquire(timeout=2))
        worker.lane.busy.release()
        return steps

    def get(self, path):
        request = Mock(path=path)
        with patch("agent_eyes.server.WALL", self.wall):
            Handler.do_GET(request)
        return request

    def served(self, request):
        """Return the headers and body after checking that the headers end once, before the body."""
        request.send_response.assert_called_once_with(200)
        names = [call[0] for call in request.mock_calls]
        self.assertEqual(names.count("end_headers"), 1)
        self.assertEqual(names[-2:], ["end_headers", "wfile.write"])
        request.wfile.write.assert_called_once()
        return dict(call.args for call in request.send_header.call_args_list), request.wfile.write.call_args.args[0]

    @patch("agent_eyes.worker.McpClient")
    @patch("socket.socket")
    @patch("subprocess.Popen")
    def test_demo_runs_without_apps_and_can_repeat(self, *launchers):
        title = t("budget_title")
        typed = [sheet_svg([title[:end]] + [""] * 6, 0) for end in range(len(title) + 1)]
        pressed = [calculator_svg("1", "1", "1"), calculator_svg("128+", "128", "+"),
                   calculator_svg("128+256=", "384", "=")]
        title_row = (56, FIELDS[0][1] - 56, 848, 84)
        for worker, kind, frames, expected, first_input, target in (
                (self.a, "report", typed, {title, "128", "256", "384"}, typed[1], title_row),
                (self.b, "calc", pressed, {"128 + 256 =", "384"}, pressed[0], (*KEYS["1"], KEY_WIDTH, KEY_HEIGHT))):
            blank = worker.svg
            for _ in range(2):
                steps = self.run_tile(worker, kind)
                self.assertEqual((worker.status, steps[1][1]), ("done", blank))
                self.assertLessEqual(set(frames), {svg for _, svg, _ in steps})
                self.assertLessEqual(expected, set(words(worker.svg)))
                self.assertTrue(9 <= steps[-1][0] - steps[0][0] <= 11)
                self.assertAlmostEqual(steps[23][0] - steps[1][0], .363)
                first = next(index for index, (_, svg, _) in enumerate(steps) if svg == first_input)
                start, arrived = steps[0][2], steps[first][2]
                self.assertFalse(inside(start, *target))
                self.assertTrue(inside(steps[first - 1][2], *target))
                self.assertTrue(inside(arrived, *target))
                self.assertTrue(any(all(min(start[axis], arrived[axis]) < pointer[axis] < max(start[axis], arrived[axis])
                                        for axis in "xy") for _, _, pointer in steps[:first]))
                for (_, _, before), (_, _, after) in zip(steps, steps[1:]):
                    self.assertLess(max(abs(after[axis] - before[axis]) for axis in "xy"), .08)
        self.assertFalse(any(launcher.called for launcher in launchers))

    def test_glide_does_not_catch_up_after_a_pause(self):
        def pause(count):
            if count == 10:
                self.wall.route_voice("pause A")
                self.now += 5
                self.wall.route_voice("resume A")
        times = [step[0] for step in self.run_tile(self.a, "report", pause)]
        self.assertGreater(min(after - before for before, after in zip(times[10:], times[11:23])), .01)

    def test_stop_during_a_glide_freezes_the_tile(self):
        for worker, kind in ((self.a, "report"), (self.b, "calc")):
            steps = self.run_tile(worker, kind, lambda count: count == 40 and self.wall.route_voice("stop all"))
            self.assertEqual((worker.status, len(steps)), ("stopped", 40))
            self.assertEqual((worker.svg, worker.pointer), steps[-1][1:])

    def test_endpoints_serve_svg_with_the_pointer(self):
        for worker in (self.a, self.b):
            worker.pointer = {"x": .25, "y": .75}
            for path in (f"/preview/{worker.slot}", f"/shot/{worker.slot}.png?123"):
                headers, body = self.served(self.get(path))
                self.assertEqual(headers, {
                    "ETag": f'"{sha256(worker.svg).hexdigest()}"', "X-Preview-State": "idle",
                    "Content-Type": "image/svg+xml", "Content-Length": str(len(worker.svg)),
                    "Cache-Control": "no-store", "X-Clock": json.dumps(self.wall.clock()), "X-Pointer-X": "0.25000", "X-Pointer-Y": "0.75000"})
                self.assertEqual(body, worker.svg)
        with patch("agent_eyes.server.WALL", self.wall):
            Handler.do_GET(Mock(path="/preview/a", wfile=Mock(write=Mock(side_effect=BrokenPipeError))))

    def test_preview_reports_the_running_and_restarted_clock(self):
        for worker, kind, other in ((self.a, "report", "b"), (self.b, "calc", "a")):
            for _ in range(2):
                before = self.wall.clock()["started"]
                requests = []
                self.run_tile(worker, kind, lambda count: count == 5 and requests.append(self.get(f"/preview/{worker.slot}")))
                headers, body = self.served(requests[0])
                started = json.loads(headers["X-Clock"])["started"]
                self.assertEqual(headers["X-Preview-State"], "working")
                self.assertGreater(started[worker.slot], before[worker.slot])
                self.assertEqual(started[other], before[other])
                self.assertEqual(headers["ETag"], f'"{sha256(body).hexdigest()}"')

    def test_svg_escapes_bounds_and_translates_text(self):
        hostile = '</text><script>"&' + "x" * 9999
        for svg in (sheet_svg([hostile] * 7, 0), calculator_svg(hostile, hostile)):
            self.assertNotIn(b"<script", svg)
            self.assertIn(hostile[:40], [word.rstrip("|") for word in words(svg)])
            self.assertLess(len(svg), 8000)
        for language in STRINGS:
            with patch("agent_eyes.strings.LANG", language):
                self.assertIn(STRINGS[language]["calc"], words(calculator_svg("", "0")))
