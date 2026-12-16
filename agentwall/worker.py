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
import threading
import time

from .mcp_client import McpClient, McpError

AGENT_SCREEN_BIN = "/Applications/Agent Screen.app/Contents/MacOS/AgentScreen"


class Worker:
    def __init__(self, slot, name, color, emit):
        self.slot = slot
        self.name = name
        self.color = color
        self.emit = emit  # emit(slot, kind, text)
        self.client = None
        self.display_id = None
        self.status = "idle"
        self.screenshot_png = None  # bytes
        self.pointer = {"x": 0.5, "y": 0.5}  # normalised 0..1
        self._stop = False
        self._shot_thread = None

    # -- lifecycle ------------------------------------------------------
    def start(self):
        self.client = McpClient([AGENT_SCREEN_BIN, "mcp"])
        self.client.initialize(name=f"agent-wall-{self.slot}")
        text, _ = self.client.call_tool(
            "create_display", {"title": f"{self.name}: workspace"})
        # create_display returns text describing the display incl. its id
        self.display_id = _parse_display_id(text)
        self.status = "ready"
        self.emit(self.slot, "view", "自分の仮想画面を用意しました。ユーザーの画面には触れません")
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
            time.sleep(0.06)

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
                self.say_view(f"未対応のタスクです: {kind}")
            self.status = "done"
        except McpError as e:
            self.status = "error"
            self.emit(self.slot, "error", str(e)[:300])

    def _task_report(self, payload):
        lines = payload.get("lines") or [
            "作業レポート",
            "1. 仮想画面の中で作業しています",
            "2. ユーザーのポインターは動きません",
            "3. 別のエージェントと並行して進められます",
        ]
        self.say_view("テキストエディットで報告書を書きます。まず画面中央を押して入力先を合わせます")
        self.client.call_tool("launch_app",
                              {"display_id": self.display_id, "app": "TextEdit"})
        time.sleep(1.5)
        self._move(640, 400)
        self._computer("left_click", coordinate=[640, 400])
        for i, line in enumerate(lines):
            self.say_view(f"{i + 1}行目を書きます: {line}")
            self._computer("type", text=line, screenshot=False)
            self._computer("key", text="Return", screenshot=False)
            self._move(300 + i * 120, 300 + i * 40)
            time.sleep(0.4)
        self._computer("screenshot")
        self.say_view("報告書が書けました。内容は仮想画面の中だけにあります")

    def _task_calc(self, payload):
        expr = payload.get("expression") or "128+256"
        self.say_view(f"計算機で {expr} を計算します。キーボード入力だけで進めます")
        self.client.call_tool("launch_app",
                              {"display_id": self.display_id, "app": "Calculator"})
        time.sleep(1.5)
        keys = list(expr.replace("x", "*").replace("÷", "/"))
        for k in keys:
            self._computer("key", text=k, screenshot=False)
            self._move(200 + int(time.time() * 10) % 800, 500)
            time.sleep(0.25)
        self._computer("key", text="Return", screenshot=False)
        time.sleep(0.5)
        self._computer("screenshot")
        self.say_view(f"{expr} の結果を計算機に表示しました")

    def _task_browse(self, payload):
        url = payload.get("url") or "https://example.com"
        self.say_view(f"Safariで {url} を開いて眺めます")
        self.client.call_tool("launch_app",
                              {"display_id": self.display_id, "app": "Safari",
                               "open": url})
        time.sleep(3.0)
        self._move(640, 500)
        self._computer("scroll", coordinate=[640, 500],
                       scroll_direction="down", scroll_amount=5)
        time.sleep(0.8)
        self._computer("screenshot")
        self.say_view("ページを開いて少しスクロールしました")


def _parse_display_id(text):
    import re
    m = re.search(r"display[_ ]?id[^0-9]*(\d+)", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d+)\b", text)
    if m:
        return int(m.group(1))
    raise McpError(f"could not parse display id from: {text[:200]}")
