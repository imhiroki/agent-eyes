import json
import subprocess
import sys
import unittest
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from agent_eyes.demo import FIELDS, HEIGHT, KEY_HEIGHT, KEY_WIDTH, KEYS, WIDTH, calculator_svg, sheet_svg
from agent_eyes.server import Handler, Wall
from agent_eyes.strings import STRINGS, t

LAUNCHERS = ("subprocess.Popen", "socket.socket", "agent_eyes.worker.McpClient")
# Runs in a fresh interpreter, since other test modules import the server, and so build its Wall, first.
FIRST_IMPORT = """
import socket, subprocess
calls = []

def popen(*args, **kwargs):
    calls.append("Popen")
    raise OSError("Popen")

class RefusedSocket(socket.socket):  # a subclass, so modules that subclass socket still import
    def __init__(self, *args, **kwargs):
        calls.append("socket")
        raise OSError("socket")

subprocess.Popen, socket.socket = popen, RefusedSocket
import agent_eyes.server
assert agent_eyes.server.WALL.workers
raise SystemExit(f"launched on import: {calls}" if calls else 0)
"""


class Connection:
    """A socket stand-in that reads one request from memory and collects the response."""

    def __init__(self, path, sendall=None):
        self.request = f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode()
        self.response = bytearray()
        self.sendall = sendall or self.response.extend

    def makefile(self, *args):
        return BytesIO(self.request)


def words(svg):
    return ["".join(node.itertext()) for node in ElementTree.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]


def inside(pointer, left, top, width, height):
    x, y = pointer["x"] * WIDTH, pointer["y"] * HEIGHT
    return left <= x <= left + width and top <= y <= top + height


class TileTests(unittest.TestCase):
    def setUp(self):
        for target, value in (("agent_eyes.server.EVENTS", []), ("agent_eyes.server.sequence", 0)):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        launchers = []
        for target in LAUNCHERS:
            patcher = patch(target)
            launchers.append(patcher.start())
            self.addCleanup(patcher.stop)
        self.addCleanup(lambda: self.assertFalse([launcher for launcher in launchers if launcher.called]))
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

    def get(self, path, sendall=None):
        connection = Connection(path, sendall)
        with patch("agent_eyes.server.WALL", self.wall):
            Handler(connection, ("127.0.0.1", 0), None)
        return bytes(connection.response)

    def served(self, response):
        """Return the headers and body of a 200 response whose headers each appear once."""
        head, _, body = response.partition(b"\r\n\r\n")
        status, *lines = head.decode("latin-1").split("\r\n")
        self.assertRegex(status, r"^HTTP/1\.[01] 200 ")
        pairs = [line.split(": ", 1) for line in lines]
        self.assertEqual(len({name.lower() for name, _ in pairs}), len(pairs), pairs)
        headers = dict(pairs)
        self.assertEqual(headers["Content-Length"], str(len(body)))
        return headers, body

    def test_demo_runs_without_apps_and_can_repeat(self):
        title = t("budget_title")
        typed = [sheet_svg([title[:end]] + [""] * 6, 0) for end in range(len(title) + 1)]
        texts = (title, t("budget_design"), "128", t("budget_engineering"), "256", t("budget_total"), "384")
        fields, report_inputs = [""] * len(FIELDS), []
        for index, (text, (x, y)) in enumerate(zip(texts, FIELDS)):
            fields[index] = text[:1]
            report_inputs.append((sheet_svg(fields, index), (x - 24, y - 56, 200, 84)))
            fields[index] = text
        pressed = [calculator_svg(expression, value, expression[-1]) for expression, value in (
            ("1", "1"), ("12", "12"), ("128", "128"), ("128+", "128"),
            ("128+2", "2"), ("128+25", "25"), ("128+256", "256"), ("128+256=", "384"))]
        calc_inputs = [(svg, (*KEYS[key], KEY_WIDTH, KEY_HEIGHT)) for svg, key in zip(pressed, "128+256=")]
        for worker, kind, frames, expected, inputs in (
                (self.a, "report", typed, {title, "128", "256", "384"}, report_inputs),
                (self.b, "calc", pressed, {"128 + 256 =", "384"}, calc_inputs)):
            blank = worker.svg
            for _ in range(2):
                steps = self.run_tile(worker, kind)
                svgs = [svg for _, svg, _ in steps]
                self.assertEqual((worker.status, steps[1][1]), ("done", blank))
                self.assertLessEqual(set(frames), set(svgs))
                self.assertLessEqual(expected, set(words(worker.svg)))
                self.assertTrue(9 <= steps[-1][0] - steps[0][0] <= 11)
                self.assertAlmostEqual(steps[23][0] - steps[1][0], .363)
                indexes = [svgs.index(svg) for svg, _ in inputs]
                self.assertEqual(indexes, sorted(set(indexes)))
                for index, (_, target) in zip(indexes, inputs):
                    self.assertTrue(inside(steps[index - 1][2], *target))
                    self.assertTrue(inside(steps[index][2], *target))
                first, target = indexes[0], inputs[0][1]
                start, arrived = steps[0][2], steps[first][2]
                self.assertFalse(inside(start, *target))
                self.assertTrue(any(all(min(start[axis], arrived[axis]) < pointer[axis] < max(start[axis], arrived[axis])
                                        for axis in "xy") for _, _, pointer in steps[:first]))
                for (_, _, before), (_, _, after) in zip(steps, steps[1:]):
                    self.assertLess(max(abs(after[axis] - before[axis]) for axis in "xy"), .08)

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
                self.assertEqual({name: value for name, value in headers.items() if name not in ("Server", "Date")}, {
                    "ETag": f'"{sha256(worker.svg).hexdigest()}"', "X-Preview-State": "idle",
                    "Content-Type": "image/svg+xml", "Content-Length": str(len(worker.svg)),
                    "Cache-Control": "no-store", "X-Clock": json.dumps(self.wall.clock()), "X-Pointer-X": "0.25000", "X-Pointer-Y": "0.75000"})
                self.assertEqual(body, worker.svg)

    def test_preview_ignores_a_viewer_that_disconnects(self):
        for error in (BrokenPipeError, ConnectionResetError):
            for closing_send in (1, 2):  # the headers go out in the first send, the body in the second
                sends = []

                def closed(data):
                    sends.append(data)
                    if len(sends) == closing_send:
                        raise error

                with self.subTest(error=error.__name__, closing_send=closing_send):
                    self.assertEqual(self.get("/preview/a", closed), b"")
                    self.assertEqual(len(sends), closing_send)
                    self.assertRegex(sends[0], rb"^HTTP/1\.[01] 200 ")
                    self.assertTrue(sends[0].endswith(b"\r\n\r\n"))
                    if closing_send == 2:
                        self.assertEqual(sends[1], self.a.svg)

    def test_preview_reports_the_running_and_restarted_clock(self):
        def pointer_headers(pointer):
            return [f"{pointer[axis]:.5f}" for axis in "xy"]

        for worker, kind, other in ((self.a, "report", "b"), (self.b, "calc", "a")):
            for _ in range(2):
                before = self.wall.clock()["started"]
                seen = []
                # Wait 60 falls after the first inputs of both tasks.
                self.run_tile(worker, kind, lambda count: count == 60 and seen.append(
                    (worker.svg, worker.pointer, self.get(f"/preview/{worker.slot}"))))
                svg, pointer, request = seen[0]
                headers, body = self.served(request)
                started = json.loads(headers["X-Clock"])["started"]
                self.assertEqual(headers["X-Preview-State"], "working")
                self.assertGreater(started[worker.slot], before[worker.slot])
                self.assertEqual(started[other], before[other])
                self.assertEqual(headers["ETag"], f'"{sha256(body).hexdigest()}"')
                self.assertEqual(body, svg)
                self.assertNotEqual(body, worker.idle_svg)
                self.assertEqual([headers["X-Pointer-X"], headers["X-Pointer-Y"]], pointer_headers(pointer))
                headers, body = self.served(self.get(f"/preview/{worker.slot}"))
                self.assertEqual(headers["X-Preview-State"], "done")
                self.assertEqual(body, worker.svg)
                self.assertIn("384", words(body))
                self.assertEqual([headers["X-Pointer-X"], headers["X-Pointer-Y"]], pointer_headers(worker.pointer))

    def test_svg_escapes_bounds_and_translates_text(self):
        hostile = '</text><script>"&' + "x" * 9999
        for svg in (sheet_svg([hostile] * 7, 0), calculator_svg(hostile, hostile)):
            self.assertNotIn(b"<script", svg)
            self.assertIn(hostile[:40], [word.rstrip("|") for word in words(svg)])
            self.assertLess(len(svg), 8000)
        for language in STRINGS:
            with patch("agent_eyes.strings.LANG", language):
                self.assertIn(STRINGS[language]["calc"], words(calculator_svg("", "0")))


class FirstImportTests(unittest.TestCase):
    def test_first_import_starts_no_process_or_socket(self):
        result = subprocess.run([sys.executable, "-c", FIRST_IMPORT], cwd=Path(__file__).parent,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
