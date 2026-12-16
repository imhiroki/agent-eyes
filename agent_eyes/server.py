"""Agent Eyes: the visible workspace.

Tiles each agent's isolated environment (Agent Screen virtual display or a
CDP-driven browser) side by side, draws a dedicated synthetic pointer per
agent over its tile, streams each agent's one-line viewpoints, and offers a
voice entry: text in (from the Saber voice pipeline or typed) is routed to
a worker, and status lines are spoken back through the local Irodori TTS
server (127.0.0.1:18950, the existing Saber voice stack).

The user's own desktop, pointer and focus are never used.
"""
import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .worker import Worker
from .browser_worker import BrowserWorker
from .strings import t

TTS_URL = "http://127.0.0.1:18950/speak"
WORK_DIR = os.path.expanduser("~/Workspace/agent-workspace-proto/work")
os.makedirs(WORK_DIR, exist_ok=True)

EVENTS = []
EVENTS_LOCK = threading.Lock()


def emit(slot, kind, text):
    with EVENTS_LOCK:
        EVENTS.append({"t": time.strftime("%H:%M:%S"), "slot": slot,
                       "kind": kind, "text": text})
        del EVENTS[:-200]


def speak(text):
    """Synthesise with Irodori via the existing Saber TTS server.
    Returns the wav path on this machine, or None."""
    out = os.path.join(WORK_DIR, f"say-{int(time.time() * 1000)}.wav")
    body = json.dumps({"text": text, "out": out}).encode("utf-8")
    req = urllib.request.Request(TTS_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            resp.read()
        return out if os.path.exists(out) else None
    except Exception:
        return None


class Wall:
    def __init__(self):
        self.workers = {
            "a": Worker("a", "Claude-A", "#ff7847", emit),
            "b": Worker("b", "Codex-B", "#47c2ff", emit),
            "c": BrowserWorker("c", "Browser-C", "#7dff8a", emit),
        }

    def start_worker(self, slot):
        w = self.workers[slot]
        if getattr(w, "display_id", None) is None and w.client is None:
            w.start()

    def run_task(self, slot, kind, payload=None):
        w = self.workers[slot]
        threading.Thread(target=self._run, args=(w, kind, payload),
                         daemon=True).start()

    def _run(self, w, kind, payload):
        try:
            w.run_task(kind, payload)
        except Exception as e:  # permission errors etc. surface as events
            emit(w.slot, "error", str(e)[:300])
            w.status = "error"

    def route_voice(self, text):
        """Tiny keyword router standing in for the Saber brain: spoken
        instructions pick a worker and a task. Returns a spoken reply."""
        low = text.lower().replace(" ", "")
        if "計算" in low or "calc" in low or "compute" in low:
            self.run_task("b", "calc", {})
            return t("voice_reply_calc")
        if ("ブラウザ" in low or "ページ" in low or "サイト" in low
                or "browser" in low or "page" in low or "site" in low):
            self.run_task("c", "browse", {})
            return t("voice_reply_browse")
        if ("報告" in low or "レポート" in low or "書いて" in low
                or "report" in low or "write" in low):
            self.run_task("a", "report", {})
            return t("voice_reply_report")
        return t("voice_reply_fallback")


WALL = Wall()

HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Agent Eyes — a visible workspace for agents</title>
<style>
  body{background:#0b0e13;color:#e8ecf1;font-family:-apple-system,"Hiragino Sans",sans-serif;margin:0;padding:16px}
  h1{font-size:18px;margin:0 0 4px}
  .sub{color:#9aa7b4;font-size:12px;margin-bottom:12px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:14px}
  .tile{background:#12161d;border:1px solid #2a3342;border-radius:12px;padding:10px}
  .tile h2{font-size:14px;margin:0 0 6px}
  .screen{position:relative;background:#000;border-radius:8px;overflow:hidden;aspect-ratio:16/10}
  .screen img{width:100%;height:100%;object-fit:contain;display:block}
  .ptr{position:absolute;width:0;height:0;pointer-events:none;transition:left .5s ease,top .5s ease;z-index:5}
  .ptr .tri{width:0;height:0;border-left:10px solid;border-top:10px solid;border-right:10px solid transparent;border-bottom:10px solid transparent}
  .ptr .tag{color:#fff;border-radius:8px;padding:1px 7px;font-size:11px;margin-left:12px;white-space:nowrap}
  .status{font-size:12px;color:#9aa7b4;margin-top:6px;min-height:16px}
  .bar{display:flex;gap:8px;margin:12px 0;flex-wrap:wrap}
  button{background:#1d2635;color:#e8ecf1;border:1px solid #3a465c;border-radius:8px;padding:7px 12px;cursor:pointer}
  input{background:#12161d;color:#e8ecf1;border:1px solid #3a465c;border-radius:8px;padding:7px 10px;width:340px}
  #log{background:#12161d;border:1px solid #2a3342;border-radius:12px;padding:10px;height:180px;overflow:auto;font-size:12px;line-height:1.7}
  .ev-a{color:#ffab91}.ev-b{color:#a5d8ff}.ev-c{color:#b2f2bb}.ev-error{color:#ff8787}
</style></head><body>
<h1>Agent Eyes — a visible workspace for agents</h1>
<div class="sub">Each agent works on its own isolated screen (a virtual display or a dedicated browser). Your pointer, focus and screen are never used.</div>
<div class="bar">
  <input id="cmd" placeholder="Voice entry (e.g. write a report / calculate / open the browser)">
  <button onclick="sendCmd()">Send (spoken reply)</button>
  <button onclick="task('a','report')">A: Report</button>
  <button onclick="task('b','calc')">B: Calculate</button>
  <button onclick="task('c','browse')">C: Browser</button>
  <button onclick="demoAll()">Start demo (all)</button>
</div>
<div class="grid" id="grid"></div>
<h3 style="margin:14px 0 6px;font-size:14px">Stream of viewpoints</h3>
<div id="log"></div>
<script>
const SLOTS = {a:{name:'Claude-A',color:'#ff7847'},b:{name:'Codex-B',color:'#47c2ff'},c:{name:'Browser-C',color:'#7dff8a'}};
const grid = document.getElementById('grid');
for (const [slot, info] of Object.entries(SLOTS)) {
  const d = document.createElement('div'); d.className='tile';
  d.innerHTML = `<h2 style="color:${info.color}">${info.name}</h2>
    <div class="screen"><img id="img-${slot}">
      <div class="ptr" id="ptr-${slot}"><div class="tri" style="border-left-color:${info.color};border-top-color:${info.color}"></div><div class="tag" style="background:${info.color}">${info.name}</div></div>
    </div><div class="status" id="st-${slot}">idle</div>`;
  grid.appendChild(d);
}
async function task(slot, kind){ await fetch('/task',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({slot,kind})}); }
async function demoAll(){ task('a','report'); task('b','calc'); task('c','browse'); }
async function sendCmd(){
  const text = document.getElementById('cmd').value;
  const r = await fetch('/voice',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})});
  const j = await r.json();
  if (j.audio) { const a = new Audio(j.audio); a.play(); }
}
async function refresh(){
  const s = await (await fetch('/status')).json();
  for (const [slot,w] of Object.entries(s.workers)){
    document.getElementById('img-'+slot).src = '/shot/'+slot+'.png?'+Date.now();
    document.getElementById('st-'+slot).textContent = w.status + (w.last_view ? ' — '+w.last_view : '');
    const p = document.getElementById('ptr-'+slot);
    p.style.left = (w.pointer.x*100)+'%'; p.style.top = (w.pointer.y*100)+'%';
  }
  const ev = await (await fetch('/events')).json();
  document.getElementById('log').innerHTML = ev.events.slice(-40).map(e=>
    `<div class="ev-${e.kind==='error'?'error':e.slot}">[${e.t}] ${SLOTS[e.slot].name}: ${e.text}</div>`).join('');
}
setInterval(refresh, 1200); refresh();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/shot/"):
            slot = self.path.split("/")[2].split(".")[0]
            w = WALL.workers.get(slot)
            if w and w.screenshot_png:
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(w.screenshot_png)))
                self.end_headers()
                self.wfile.write(w.screenshot_png)
            else:
                self.send_response(204)
                self.end_headers()
        elif self.path.startswith("/sayfile/"):
            name = os.path.basename(self.path.split("/")[2])
            path = os.path.join(WORK_DIR, name)
            if os.path.exists(path):
                data = open(path, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()
        elif self.path == "/status":
            workers = {}
            with EVENTS_LOCK:
                evs = list(EVENTS)
            for slot, w in WALL.workers.items():
                last = [e["text"] for e in evs if e["slot"] == slot]
                workers[slot] = {"status": w.status, "pointer": w.pointer,
                                 "last_view": last[-1] if last else ""}
            self._json({"workers": workers})
        elif self.path == "/events":
            with EVENTS_LOCK:
                self._json({"events": list(EVENTS)})
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/task":
            WALL.run_task(data["slot"], data["kind"], data.get("payload"))
            self._json({"ok": True})
        elif self.path == "/voice":
            reply = WALL.route_voice(data.get("text", ""))
            emit("a", "view", t("voice_event", text=data.get('text', ''), reply=reply))
            wav = speak(reply)
            audio = f"/sayfile/{os.path.basename(wav)}" if wav else None
            self._json({"ok": True, "reply": reply, "audio": audio})
        elif self.path == "/say":
            wav = speak(data.get("text", ""))
            self._json({"ok": bool(wav),
                        "audio": f"/sayfile/{os.path.basename(wav)}" if wav else None})
        else:
            self.send_response(404)
            self.end_headers()


def main():
    port = int(os.environ.get("AGENT_EYES_PORT", "8765"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
