"""Browser worker: drives its own Chromium over CDP.

This is the second workspace form next to Agent Screen virtual displays:
- the browser instance is independent of the user's browser and session,
  so it runs in parallel and never touches the user's pointer or focus;
- a dedicated synthetic cursor (coloured, labelled with the agent name)
  is injected into the page and glides to each target before clicking.
"""
import base64
import os
import asyncio
from urllib.parse import quote

from .cdp import CdpClient, CdpError
from .strings import t, LANG
from .call import Cancelled, Lane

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
    def __init__(self, slot, name, color, emit, cdp_base=None):
        self.lane = Lane()
        self.slot = slot
        self.name = name
        self.color = color
        self.emit = emit
        self.cdp_base = cdp_base or os.getenv("AGENT_EYES_CDP", "http://127.0.0.1:9224")
        self.client = None
        self.status = "idle"
        self.screenshot_png = None
        self.pointer = {"x": 0.5, "y": 0.5}
        self.viewport = {"width": 1280, "height": 800}

    def start(self):
        client = CdpClient(self.cdp_base)
        try:
            client.call("Network.enable")
            client.call("Network.setBlockedURLs", {"urls": ["http://*", "https://*", "ws://*", "wss://*"]})
            client.call("Page.enable")
            client.call("Runtime.enable")
            client.call("Emulation.setDeviceMetricsOverride", {
                "width": self.viewport["width"], "height": self.viewport["height"],
                "deviceScaleFactor": 1, "mobile": False})
        except Exception:
            client.close()
            raise
        self.client = client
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
        self.lane.wait()
        self.pointer = {"x": x / self.viewport["width"],
                        "y": y / self.viewport["height"]}
        self.client.call("Runtime.evaluate", {"expression": (
            "(() => { const el = document.getElementById('__agent_eyes_cursor');"
            f" if (el) {{ el.style.left = '{int(x)}px'; el.style.top = '{int(y)}px'; }} }})()")})
        self.lane.wait()
        self.client.call("Input.dispatchMouseEvent", {
            "type": "mouseMoved", "x": x, "y": y})
        self.lane.wait(0.5)

    def _click(self, x, y):
        self._move_cursor(x, y)
        while True:
            self.lane.wait()
            revision = self.lane.revision
            valid = self.client.call("Runtime.evaluate", {
                "expression": f"window.approvedTarget === document.elementFromPoint({x},{y}) && "
                              "window.approvedTarget.outerHTML === window.approvedMarkup && "
                              "location.href === window.approvedPage", "returnByValue": True})
            if not valid["result"]["value"]:
                raise CdpError("Approval target changed")
            if revision == self.lane.revision and not self.lane.paused.is_set():
                if self.lane.cancel.is_set():
                    raise Cancelled()
                break
        for t in ("mousePressed", "mouseReleased"):
            self.client.call("Input.dispatchMouseEvent", {
                "type": t, "x": x, "y": y, "button": "left", "clickCount": 1})
        self.lane.wait(0.3)

    def screenshot(self):
        r = self.client.call("Page.captureScreenshot", {"format": "png"})
        self.screenshot_png = base64.b64decode(r["data"])

    def navigate(self, url):
        self.lane.wait()
        self.client.call("Page.navigate", {"url": url})
        self.lane.wait(2.5)
        self._inject_cursor()

    # -- demo task --------------------------------------------------------
    def run_task(self, kind, payload=None):
        if self.client is None or self.client.closed:
            self.start()
        self.status = "working"
        try:
            if payload:
                raise CdpError("Only the offline demo is available")
            page = ("<meta charset=utf-8><meta http-equiv=Content-Security-Policy "
                    "content=\"default-src 'none'; form-action 'none'\">"
                    f"<h1>{t('offline')}</h1><details><summary>{t('details')}</summary>"
                    "<p>agent-eyes</p></details>")
            self.emit(self.slot, "view", t("browser_open", url=t("offline")))
            self.navigate("data:text/html;charset=utf-8," + quote(page))
            target = self.client.call("Runtime.evaluate", {
                "expression": """(() => {
                    window.approvedTarget = document.querySelector('summary');
                    window.approvedMarkup = approvedTarget.outerHTML;
                    window.approvedPage = location.href;
                    const rect = approvedTarget.getBoundingClientRect();
                    return {x:rect.x+rect.width/2,y:rect.y+rect.height/2};
                })()""", "returnByValue": True})["result"]["value"]
            self._move_cursor(target["x"], target["y"])
            self.screenshot()
            self.confirm()
            self._click(target["x"], target["y"])
            self.screenshot()
            self.lane.wait()
            if os.getenv("AGENT_EYES_LLM"):
                from .reader import summarize
                page = self.client.call("Runtime.evaluate", {
                    "expression": "document.body.innerText.slice(0,4000)", "returnByValue": True})
                self.lane.wait()
                try:
                    summary = asyncio.run(summarize(page["result"]["value"], LANG))
                except Exception:
                    self.emit(self.slot, "error", t("summary_error"))
                else:
                    self.lane.wait()
                    self.emit(self.slot, "summary", summary)
            self.status = "done"
            self.emit(self.slot, "view", t("browser_done"))
        except CdpError as e:
            self.status = "error"
            self.emit(self.slot, "error", str(e)[:300])
