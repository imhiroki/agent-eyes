"""One agent worker: owns one Agent Screen virtual display and works on it
in the background (the user's real pointer, focus and screen are untouched).

Design rules (from the project brief):
- Parallel work happens in isolated per-agent environments, never by
  fighting over the single system pointer of a shared macOS session.
- The worker never uses real_input / use_display: background input only.
- The worker tracks its own pointer position; the wall view draws a
  dedicated synthetic pointer (per-agent colour + name) over the tile.
"""
import base64
import json
import threading
import time

from .mcp_client import McpClient, McpError
from .strings import t
from .call import Lane

AGENT_SCREEN_BIN = "/Applications/Agent Screen.app/Contents/MacOS/AgentScreen"


class Worker:
    def __init__(self, slot, name, color, emit, driver_factory=None):
        self.lane = Lane()
        self.slot = slot
        self.name = name
        self.color = color
        self.emit = emit  # emit(slot, kind, text)
        self.driver_factory = driver_factory or (lambda: McpClient([AGENT_SCREEN_BIN, "mcp"]))
        self.client = None
        self.window_id = None
        self.display_id = None
        self.status = "idle"
        self.screenshot_png = None  # bytes
        self.pointer = {"x": 0.5, "y": 0.5}  # normalised 0..1
        self._stop = False
        self._shot_thread = None

    # -- lifecycle ------------------------------------------------------
    def start(self):
        self.client = self.driver_factory()
        self.client.initialize(name=f"agent-eyes-{self.slot}")
        text, _ = self.client.call_tool(
            "create_display", {"title": f"{self.name}: workspace"})
        # create_display returns text describing the display incl. its id
        self.display_id = _parse_display_id(text)
        self.status = "ready"
        self.emit(self.slot, "view", t("display_ready"))
        self._shot_thread = threading.Thread(target=self._shot_loop, daemon=True)
        self._shot_thread.start()

    def stop(self):
        self._stop = True
        if self.client and self.display_id is not None:
            try:
                self.client.call_tool("end_display",
                                      {"display_id": self.display_id})
            except McpError:
                pass
        if self.client:
            self.client.close()

    # -- helpers --------------------------------------------------------
    def _shot_loop(self):
        while not self._stop:
            if self.display_id is not None and self.status != "working":
                try:
                    self._computer("screenshot")
                except McpError:
                    pass
            time.sleep(2.0)

    def _computer(self, action, **kw):
        if action != "screenshot":
            while True:
                self.lane.wait()
                revision = self.lane.revision
                self._check_window()
                self.lane.wait()
                if revision == self.lane.revision:
                    break
        args = {"display_id": self.display_id, "action": action}
        args.update(kw)
        text, image = self.client.call_tool("computer", args)
        if image:
            try:
                self.screenshot_png = base64.b64decode(image)
            except Exception:
                pass
        coord = kw.get("coordinate")
        if coord:
            # screenshots come back scaled; normalise against a 1280pt-wide
            # display default. The wall only needs relative placement.
            self.pointer = {"x": min(coord[0] / 1280.0, 1.0),
                            "y": min(coord[1] / 800.0, 1.0)}
        return text

    def _move(self, x, y, steps=6):
        """Glide the (background) pointer so motion is visible on the wall."""
        sx, sy = self.pointer["x"] * 1280, self.pointer["y"] * 800
        for i in range(1, steps + 1):
            nx = sx + (x - sx) * i / steps
            ny = sy + (y - sy) * i / steps
            self._computer("mouse_move", coordinate=[nx, ny], screenshot=False)
            self.lane.wait(0.06)

    def say_view(self, text):
        self.emit(self.slot, "view", text)

    # -- demo tasks -----------------------------------------------------
    def run_task(self, kind, payload=None):
        if self.display_id is None:
            self.start()
        self.status = "working"
        try:
            if kind == "report":
                self._task_report(payload or {})
            elif kind == "calc":
                self._task_calc(payload or {})
            elif kind == "browse":
                self._task_browse(payload or {})
            else:
                self.say_view(t("unsupported_task", kind=kind))
            self.status = "done"
        except McpError as e:
            self.status = "error"
            self.emit(self.slot, "error", str(e)[:300])

    def _check_window(self, launching=False):
        result, _ = self.client.call_tool("list_windows", {"display_id": self.display_id})
        try:
            windows = json.loads(result)["windows"]
            if not isinstance(windows, list):
                raise McpError(t("window_error"))
            ids = [entry["windowId"] for entry in windows]
        except (ValueError, TypeError, KeyError) as exc:
            raise McpError(t("window_error")) from exc
        if not ids:
            self.window_id = None
            if launching:
                return False
        if not self.window_id or ids != [self.window_id]:
            raise McpError(t("window_error"))

        return True

    def _launch(self, app, **options):
        if self.window_id and self._check_window(launching=True):
            if app != self.window_app or options:
                raise McpError(t("window_error"))
            return
        self.lane.wait()
        result, _ = self.client.call_tool("launch_app", {"display_id": self.display_id, "app": app, **options})
        try:
            reply = json.loads(result)
            window_id = reply["window"]["windowId"]
        except (ValueError, TypeError, KeyError) as exc:
            raise McpError(t("window_error")) from exc
        if type(window_id) is not int or window_id <= 0 or reply.get("reason"):
            raise McpError(t("window_error"))

        self.window_app = app
        self.window_id = window_id

    def _task_report(self, payload):
        lines = payload.get("lines") or t("report_default_lines")
        self.say_view(t("report_start"))
        self.lane.wait()
        self._launch("TextEdit")
        self.lane.wait(1.5)
        self._move(640, 400)
        self._computer("left_click", coordinate=[640, 400])
        for i, line in enumerate(lines):
            self.say_view(t("report_line", n=i + 1, line=line))
            self._computer("type", text=line, screenshot=False)
            self._computer("key", text="Return", screenshot=False)
            self._move(300 + i * 120, 300 + i * 40)
            self.lane.wait(0.4)
        self._computer("screenshot")
        self.say_view(t("report_done"))

    def _task_calc(self, payload):
        expr = payload.get("expression") or "128+256"
        self.say_view(t("calc_start", expr=expr))
        self.lane.wait()
        self._launch("Calculator")
        self.lane.wait(2.0)
        self._move(640, 400)
        self._computer("left_click", coordinate=[640, 400])
        key_names = {"+": "plus", "-": "minus", "*": "asterisk",
                     "/": "slash", "=": "equal", ".": "period"}
        keys = [key_names.get(ch, ch)
                for ch in expr.replace("x", "*").replace("÷", "/")]
        for k in keys:
            self._computer("key", text=k)
            self._move(200 + int(time.time() * 10) % 800, 500)
            self.lane.wait(0.25)
        self._computer("key", text="Return")
        self.lane.wait(0.5)
        self._computer("screenshot")
        self.say_view(t("calc_done", expr=expr))

    def _task_browse(self, payload):
        url = payload.get("url") or "https://example.com"
        self.say_view(t("browse_start", url=url))
        self.lane.wait()
        self._launch("Safari", open=url)
        self.lane.wait(3.0)
        self._move(640, 500)
        self._computer("scroll", coordinate=[640, 500],
                       scroll_direction="down", scroll_amount=5)
        self.lane.wait(0.8)
        self._computer("screenshot")
        self.say_view(t("browse_done"))


def _parse_display_id(text):
    import re
    m = re.search(r"display[_ ]?id[^0-9]*(\d+)", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d+)\b", text)
    if m:
        return int(m.group(1))
    raise McpError(f"could not parse display id from: {text[:200]}")
