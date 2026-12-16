"""Browser worker: drives its own Chromium over CDP.

This is the second workspace form next to Agent Screen virtual displays:
- the browser instance is independent of the user's browser and session,
  so it runs in parallel and never touches the user's pointer or focus;
- a dedicated synthetic cursor (coloured, labelled with the agent name)
  is injected into the page and glides to each target before clicking.
"""
import base64
import time

from .cdp import CdpClient, CdpError
from .call import Lane
from .strings import t

CURSOR_JS = """
(() => {
  let el = document.getElementById('__agent_eyes_cursor');
  if (!el) {
    el = document.createElement('div');
    el.id = '__agent_eyes_cursor';
    el.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;'
      + 'pointer-events:none;transition:left .45s ease,top .45s ease;'
      + 'font:12px sans-serif;color:#fff;';
    el.innerHTML = '<div style="width:0;height:0;border-left:9px solid COLOR;'
      + 'border-top:9px solid COLOR;border-right:9px solid transparent;'
      + 'border-bottom:9px solid transparent;filter:drop-shadow(0 1px 2px rgba(0,0,0,.5))"></div>'
      + '<div style="background:COLOR;border-radius:8px;padding:1px 7px;margin-left:10px">NAME</div>';
    document.documentElement.appendChild(el);
  }
  return true;
})()
"""


class BrowserWorker:
    def __init__(self, slot, name, color, emit, cdp_base="http://127.0.0.1:9223"):
        self.lane = Lane()
        self.slot = slot
        self.name = name
        self.color = color
        self.emit = emit
        self.cdp_base = cdp_base
        self.client = None
        self.status = "idle"
        self.screenshot_png = None
        self.pointer = {"x": 0.5, "y": 0.5}
        self.viewport = {"width": 1280, "height": 800}

    def start(self):
        self.client = CdpClient(self.cdp_base)
        self.client.call("Page.enable")
        self.client.call("Runtime.enable")
        self.client.call("Emulation.setDeviceMetricsOverride", {
            "width": self.viewport["width"], "height": self.viewport["height"],
            "deviceScaleFactor": 1, "mobile": False})
        self.status = "ready"
        self.emit(self.slot, "view", t("browser_ready"))

    def stop(self):
        if self.client:
            self.client.close()

    # -- primitives -----------------------------------------------------
    def _inject_cursor(self):
        js = CURSOR_JS.replace("COLOR", self.color).replace("NAME", self.name)
        self.client.call("Runtime.evaluate", {"expression": js})

    def _move_cursor(self, x, y):
        self.pointer = {"x": x / self.viewport["width"],
                        "y": y / self.viewport["height"]}
        self.client.call("Runtime.evaluate", {"expression": (
            "(() => { const el = document.getElementById('__agent_eyes_cursor');"
            f" if (el) {{ el.style.left = '{int(x)}px'; el.style.top = '{int(y)}px'; }} }})()")})
        self.client.call("Input.dispatchMouseEvent", {
            "type": "mouseMoved", "x": x, "y": y})
        time.sleep(0.5)

    def _click(self, x, y):
        self._move_cursor(x, y)
        for t in ("mousePressed", "mouseReleased"):
            self.client.call("Input.dispatchMouseEvent", {
                "type": t, "x": x, "y": y, "button": "left", "clickCount": 1})
        time.sleep(0.3)

    def screenshot(self):
        r = self.client.call("Page.captureScreenshot", {"format": "png"})
        self.screenshot_png = base64.b64decode(r["data"])

    def navigate(self, url):
        self.client.call("Page.navigate", {"url": url})
        time.sleep(2.5)
        self._inject_cursor()

    # -- demo task --------------------------------------------------------
    def run_task(self, kind, payload=None):
        if self.client is None or self.client.closed:
            self.start()
        self.status = "working"
        try:
            payload = payload or {}
            url = payload.get("url") or "https://example.com"
            self.emit(self.slot, "view", t("browser_open", url=url))
            self.navigate(url)
            self._move_cursor(640, 300)
            self.screenshot()
            link_text = payload.get("click_text")
            if link_text:
                self.emit(self.slot, "view", t("browser_find_link", text=link_text))
                r = self.client.call("Runtime.evaluate", {
                    "expression": (
                        "(() => { const a = [...document.querySelectorAll('a')]"
                        f".find(e => e.textContent.includes({link_text!r}));"
                        " if (!a) return null; const b = a.getBoundingClientRect();"
                        " return {x: b.x + b.width/2, y: b.y + b.height/2}; })()"),
                    "returnByValue": True})
                pos = r.get("result", {}).get("value")
                if pos:
                    self._click(pos["x"], pos["y"])
                    time.sleep(2.0)
                    self._inject_cursor()
                else:
                    self.emit(self.slot, "view", t("browser_link_not_found"))
            self._move_cursor(900, 600)
            self.screenshot()
            self.status = "done"
            self.emit(self.slot, "view", t("browser_done"))
        except CdpError as e:
            self.status = "error"
            self.emit(self.slot, "error", str(e)[:300])
