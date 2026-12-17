"""agent-eyes local call and workspace server."""
import hashlib
import json
import re
import secrets
import subprocess
from pathlib import Path
from .call import Cancelled, recognize
from .strings import LANG, STRINGS, t
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .demo import DemoWorker
from .browser_worker import BrowserWorker

TTS_URL = os.getenv("AGENT_EYES_TTS_URL")
WORK_DIR = os.path.expanduser("~/.cache/agent-eyes")
os.makedirs(WORK_DIR, exist_ok=True)

EVENTS = []
sequence = 0
EVENTS_LOCK = threading.Lock()
TRANSCRIPTIONS = threading.Semaphore(2)
SHORT_SPEECH = threading.Semaphore(1)


def emit(slot, kind, text, decision_id=None):
    global sequence
    with EVENTS_LOCK:
        sequence += 1
        EVENTS.append({"id": sequence, "decision_id": decision_id, "t": time.strftime("%H:%M:%S"), "slot": slot,
                       "kind": kind, "text": text})
        del EVENTS[:-200]


def speak(text):
    if not TTS_URL:
        return None
    out = os.path.join(WORK_DIR, f"say-{time.time_ns()}.wav")
    try:
        body = json.dumps({"text": text, "out": out, "seed": int(os.getenv("AGENT_EYES_SEED", "11"))}).encode("utf-8")
        req = urllib.request.Request(TTS_URL, data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            resp.read()
        return out if os.path.exists(out) else None
    except Exception:
        return None


class Wall:
    def __init__(self):
        self.workers = {
            "a": DemoWorker("a", "Claude-A", "#ff7847", emit),
            "b": DemoWorker("b", "Codex-B", "#47c2ff", emit),
            "c": BrowserWorker("c", "Browser-C", "#7dff8a", emit),
        }

        self.decision = threading.Event()
        self.lock = threading.RLock()
        self.session = self.generation = self.barrier = time.time_ns() // 1000
        self.stop_origin = self.stop_reply = self.manual_stop = None
        self.stop_watermark = {}
        self.start_watermark = {}
        self.started_by = {}
        self.started_at = dict.fromkeys(self.workers, self.session)
        self.started_ns = dict.fromkeys(self.workers, 0)
        self.paused_at = dict.fromkeys(self.workers, self.session)
        self.stopped_at = dict.fromkeys(self.workers, self.session)
        self.decision_id = None
        self.workers["c"].confirm = self.confirm

    def clock(self):
        with self.lock:
            return {"session": self.session, "generation": self.generation, "barrier": self.barrier,
                    "stop_origin": self.stop_origin, "stop_reply": self.stop_reply, "manual_stop": self.manual_stop,
                    "started": self.started_at.copy()}

    def active_at(self, captured, onset_ms=None):
        # The caller's generation can lag a poll behind, so a valid onset time also covers unseen starts.
        valid = type(onset_ms) in (int, float) and 0 <= onset_ms <= time.time_ns() / 1e6
        onset_ns = onset_ms * 1e6 if valid else -1
        return [slot for slot, worker in self.workers.items() if worker.lane.busy.locked()
                and (self.started_at[slot] <= captured or self.started_ns[slot] <= onset_ns)]

    def confirm(self):
        worker = self.workers["c"]
        with self.lock:
            self.decision = threading.Event()
            self.decision_id = secrets.token_hex(12)
            worker.status = "waiting"
        emit("c", "decision", t("decision"), self.decision_id)
        while not self.decision.wait(.1):
            worker.lane.wait()
        worker.lane.wait()
        worker.status = "working"

    def run_task(self, slot, kind, payload=None):
        with self.lock:
            return self._start(slot, kind, payload)

    def _start(self, slot, kind, payload):
        worker = self.workers[slot]
        if not worker.lane.busy.acquire(False):
            return False
        self.generation += 1
        self.started_by.pop(slot, None)
        self.started_at[slot] = self.generation
        self.started_ns[slot] = time.time_ns()
        worker.lane.paused.clear()
        worker.lane.cancel.clear()
        worker.status = "working"
        try:
            threading.Thread(target=self._run, args=(worker, kind, payload), daemon=True).start()
        except RuntimeError:
            worker.status = "error"
            worker.lane.busy.release()
            raise
        return True

    def _run(self, w, kind, payload):
        try:
            w.lane.wait()
            w.run_task(kind, payload)
            if w.lane.cancel.is_set():
                raise Cancelled()
        except Cancelled:
            w.status = "stopped"
        except Exception as exc:
            emit(w.slot, "error", str(exc)[:300])
            w.status = "error"
        finally:
            with EVENTS_LOCK:
                summary = next((e["text"] for e in reversed(EVENTS)
                                if e["slot"] == w.slot and e["kind"] == "view"), "")
            emit(w.slot, "result", summary if w.status == "done" and summary else t(w.status))
            w.lane.busy.release()

    def route_voice(self, text, decision_id=None):
        with self.lock:
            return self._route(text, decision_id)

    def _route(self, text, decision_id, captured=None, acknowledged=None, turn=None, covered=None):
        if len(text) > 512:
            return t("clarify")
        seen = acknowledged if isinstance(acknowledged, dict) else {}

        def older_than(slot, version):
            return captured is not None and captured < version and seen.get(slot) != version

        def stale(slot):
            return captured is not None and (captured < self.stopped_at[slot] or
                                             older_than(slot, self.started_at[slot]) and
                                             not (self.paused_at[slot] > self.started_at[slot] and
                                                  seen.get(slot) == self.paused_at[slot]))

        text = text.strip().replace("！", "!").replace("？", "?")
        low = text.lower().replace(" ", "").removeprefix("エージェント").strip(".。!?？、")
        for name, letter in (("エー", "a"), ("ビー", "b"), ("シー", "c")):
            if low.startswith(name):
                low = letter + low[len(name):]
        low = re.sub(r"[,、。.!?？]", "", low)
        low = re.sub(r"^please|please$", "", low)
        slots = list(self.workers)
        target = stop_target(text)
        if target:
            low = "stop" + target
        elif re.search(r"stop|止めて|とめて|ストップ|(?<!一時)停止", low):
            return t("clarify")
        match = re.fullmatch(r"(?:stop|pause|resume|status|howis|agent)?(?:agent)?([abc])(?:doing|の方|の作業|を|だけ|は|の|ストップ|止めて|とめて|停止|再開|一時停止|して|ください|進捗|状況|どこまで|stop|pause|resume)*", low)
        if match:
            slots = [match[1]]
        if low in ("no", "reject", "いいえ", "却下", "yes", "approve", "はい", "承認"):
            if stale("c") or not decision_id or decision_id != self.decision_id or self.workers["c"].status != "waiting":
                return t("clarify")
            self.decision_id = None
            if low in ("yes", "approve", "はい", "承認"):
                self.workers["c"].status = "paused" if self.workers["c"].lane.paused.is_set() else "working"
                self.decision.set()
                return t("approved")
            low, slots = "stopc", ["c"]
            match = True
        control = low.replace("一時停止", "pause")
        if any(word in control for word in ("stop", "止め", "停止", "ストップ", "とめて", "pause", "resume", "再開")):
            if not match and not re.fullmatch(r"(?:全員|全部|全体|全|すべて)?(?:を)?(?:stop|pause|resume|止めて|停止|ストップ|とめて|再開)(?:all|everything|して|ください)*", control):
                return t("clarify")
            if any(word in control for word in ("stop", "止め", "停止", "ストップ", "とめて")):
                self.generation += 1
                if len(slots) == 3:
                    self.barrier = self.generation
                    self.stop_origin, self.stop_reply = turn, None
                    if turn:
                        self.stop_watermark[turn[0]] = max(turn[1], self.stop_watermark.get(turn[0], -1))
                    if covered is not None:
                        slots = covered
                    else:  # epoch milliseconds, compared with the onset of speech on the same host
                        self.manual_stop = time.time_ns() / 1e6
                elif stale(slots[0]):
                    start = self.started_by.get(slots[0])
                    if not (turn and start and start[0] == turn[0] and start[1] < turn[1]
                            and self.started_at[slots[0]] > self.stopped_at[slots[0]]):
                        return t("clarify")
                for slot in slots:
                    self.stopped_at[slot] = self.generation
                    self.workers[slot].lane.cancel.set()
                if "c" in slots:
                    self.decision_id = None
                stopped = " ".join(slots).upper() + " " + t("stopped") if slots else t("nothing_to_stop")
                if covered is not None:
                    stopped = self.stop_reply = ". ".join([stopped] + [
                        slot.upper() + " " + t(worker.status) for slot, worker in self.workers.items()
                        if worker.lane.busy.locked() and not worker.lane.cancel.is_set()])
                return stopped
        for verb, key in (("pause", "paused"), ("一時停止", "paused"),
                          ("resume", "working"), ("再開", "working")):
            if verb in low:
                if key == "paused":
                    self.generation += 1
                for slot in slots:
                    if stale(slot) or (key == "working" and older_than(slot, self.paused_at[slot]) and self.paused_at[slot] > self.started_at[slot]):
                        continue
                    worker = self.workers[slot]
                    if key == "paused":
                        self.paused_at[slot] = self.generation
                    worker.lane.revision += 1
                    if worker.status == "waiting":
                        if key == "paused":
                            worker.lane.paused.set()
                        else:
                            worker.lane.paused.clear()
                    elif worker.status in ("working", "paused"):
                        if key == "paused":
                            worker.lane.paused.set()
                        else:
                            worker.lane.paused.clear()
                        worker.status = key
                return ". ".join(slot.upper() + " " + t("paused" if self.workers[slot].lane.paused.is_set() else self.workers[slot].status) for slot in slots)
        if any(word in low for word in ("status", "progress", "whereareyou", "howis", "進捗", "どこまで", "状況")):
            with EVENTS_LOCK:
                latest = {e["slot"]: e["text"] for e in EVENTS if e["kind"] == "view"}
            return ". ".join(slot.upper() + " " + (latest.get(slot, t("working"))
                             if self.workers[slot].status == "working"
                             else t(self.workers[slot].status)) for slot in slots)
        low = re.sub(r"^(?:startthe|runthe|run)|(?:を開始して|を始めて|を開始|をお願い|してください|して|を実行)$", "", low)
        if low in ("approvaldemo", "承認デモ", "承認デモ開始"):
            if stale("c"):
                return t("clarify")
            return t("voice_reply_browse") if self.run_task("c", "browse") else t("busy")
        if low in ("demo", "startdemo", "デモ開始", "デモを開始", "デモ"):
            if any(stale(key) or self.workers[key].lane.busy.locked() for key in "ab"):
                return t("busy")
            results = [self.run_task("a", "report"), self.run_task("b", "calc")]
            return t("started" if all(results) else "busy")
        for slot, kind, words in [
            ("b", "calc", ("計算", "calc", "calculate", "compute")),
            ("c", "browse", ("ブラウザ", "ページ", "サイト", "browser", "openthebrowser", "page", "site")),
            ("a", "report", ("報告", "レポート", "書いて", "report", "writeareport", "write")),
        ]:
            if low in words and not stale(slot):
                return t("voice_reply_" + kind) if self.run_task(slot, kind) else t("busy")
        return t("voice_reply_fallback")


WALL = Wall()

HTML = r"""<!doctype html>
<html lang="@lang"><meta name="viewport" content="width=device-width,initial-scale=1"><head><meta charset="utf-8">
<title>agent-eyes</title>
<style>
  body{background:#0b0e13;color:#e8ecf1;font-family:-apple-system,"Hiragino Sans",sans-serif;margin:0;padding:16px}
  h1{font-size:18px;margin:0 0 4px}
  .sub{color:#9aa7b4;font-size:12px;margin-bottom:12px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:14px}
  .tile{background:#12161d;border:1px solid #2a3342;border-radius:12px;padding:10px}
  .tile h2{font-size:14px;margin:0 0 6px}
  .screen{position:relative;background:#000;border-radius:8px;overflow:hidden;aspect-ratio:16/10}
  .screen img{width:100%;height:100%;object-fit:contain;display:block}
  .ptr{position:absolute;inset:0;pointer-events:none;transform:translate(50%,50%);transition:transform .12s cubic-bezier(.22,.61,.36,1);will-change:transform;z-index:5}
  #ptr-c{transition:transform .35s ease-out}
  .ptr .tri{width:0;height:0;border-left:10px solid;border-top:10px solid;border-right:10px solid transparent;border-bottom:10px solid transparent}
  .ptr .tag{color:#fff;border-radius:8px;padding:1px 7px;font-size:11px;margin-left:12px;white-space:nowrap;width:max-content;transition:transform .12s cubic-bezier(.22,.61,.36,1)}
  .status{font-size:12px;color:#9aa7b4;margin-top:6px;min-height:16px}
  .bar{display:flex;gap:8px;margin:12px 0;flex-wrap:wrap}
  button{background:#1d2635;color:#e8ecf1;border:1px solid #3a465c;border-radius:8px;padding:7px 12px;cursor:pointer}
  input{background:#12161d;color:#e8ecf1;border:1px solid #3a465c;border-radius:8px;padding:7px 10px;max-width:90%;width:280px}
  #log{background:#12161d;border:1px solid #2a3342;border-radius:12px;padding:10px;height:180px;overflow:auto;font-size:12px;line-height:1.7}
  .ev-a{color:#ffab91}.ev-b{color:#a5d8ff}.ev-c{color:#b2f2bb}.ev-error{color:#ff8787}
</style></head><body>
<h1>agent-eyes</h1>
<div class="sub">@hint</div>
<div class="bar">
  <button id="phone" style="background:#126545">@call</button>
  <button onclick="window.command('stop')">@stop</button>
  <input id="cmd" placeholder="@entry">
  <button onclick="window.command(document.getElementById('cmd').value)">@send</button>
  <button onclick="window.command('report')">A · @report</button>
  <button onclick="window.command('calc')">B · @calc</button>
  <button onclick="window.command('browser')">C · @browse</button>
  <button onclick="window.command('demo')">@demo</button>
</div>
<output id="reply"></output><details><summary>@transcript</summary><div id="history"></div></details>
<aside id="decision" hidden>@decision
<button onclick="window.command('approve')">@approve</button>
<button onclick="window.command('reject')">@reject</button>
</aside>
<div class="grid" id="grid"></div>
<h3>@log</h3>
<div id="log"></div>
<script>
const labels = @labels;
const gainDb = @gain;
window.initialClock = @clock;
const SLOTS = {a:{name:'Claude-A',color:'#ff7847'},b:{name:'Codex-B',color:'#47c2ff'},c:{name:'Browser-C',color:'#7dff8a'}};
const grid = document.getElementById('grid');
for (const [slot, info] of Object.entries(SLOTS)) {
  const d = document.createElement('div'); d.className='tile';
  d.innerHTML = `<h2 style="color:${info.color}">${info.name}</h2>
    <div class="screen"><img id="img-${slot}">
      <div class="ptr" id="ptr-${slot}"><div class="tri" style="border-left-color:${info.color};border-top-color:${info.color}"></div><div class="tag" style="background:${info.color}">${info.name}</div></div>
    </div><div class="status" id="st-${slot}">@idle</div>`;
  grid.appendChild(d);
}
@script
function movePointer(slot, x, y) {
  const pointer = document.getElementById('ptr-'+slot);
  pointer.style.transform = `translate(${x*100}%,${y*100}%)`;
  // Near the right or bottom edge the name moves to the other side of the tip.
  pointer.lastElementChild.style.transform =
    `translate(${x > .72 ? 'calc(-100% - 40px)' : '0px'},${y > .8 ? 'calc(-100% - 22px)' : '0px'})`;
}
async function refresh(){
  const s = await (await fetch('/status')).json();
  if (s.generation < clock.generation) return;
  observeGeneration(s);
  if (activeDecision !== s.decision_id) spokenDecision = null;
  activeDecision = s.decision_id;
  document.querySelector('#decision').hidden = !activeDecision;
  for (const [slot,w] of Object.entries(s.workers)){
    document.getElementById('st-'+slot).textContent = (labels[w.status] || w.status) + (w.last_view ? ' — '+w.last_view : '');
  }
  document.getElementById('img-c').src = '/shot/c.png?'+Date.now();
  movePointer('c', s.workers.c.pointer.x, s.workers.c.pointer.y);
  showEvents(s.events);
}
async function preview(slot) {
  const started = performance.now();
  let interval = 500;
  try {
    if (document.hidden) return;
    const response = await fetch('/preview/'+slot, {signal: AbortSignal.timeout(5000)});
    if (!response.ok) return;
    movePointer(slot, response.headers.get('X-Pointer-X'), response.headers.get('X-Pointer-Y'));
    showFrame(slot, response.headers.get('ETag'), await response.blob());
    interval = response.headers.get('X-Preview-State') === 'working' ? 1000/24 : 250;
  } catch {  // The last good frame stays up; poll() reports a lost connection.
  } finally {
    setTimeout(preview, Math.max(0, interval - (performance.now() - started)), slot);
  }
}
const decoding = {}, drawn = {};
async function showFrame(slot, tag, blob) {
  if (decoding[slot] || drawn[slot] === tag) return;
  decoding[slot] = true;
  const url = URL.createObjectURL(blob);
  try {
    const frame = new Image();
    frame.src = url;
    await frame.decode();
    const shown = document.getElementById('img-'+slot);
    frame.id = shown.id;
    shown.replaceWith(frame);
    drawn[slot] = tag;
  } catch {  // Keep the last good frame; the next poll retries.
  } finally {
    URL.revokeObjectURL(url);
    decoding[slot] = false;
  }
}
preview('a');
preview('b');
async function poll() {
  try {
    await refresh();
  } catch {
    reply.textContent = labels.disconnected;
  } finally {
    setTimeout(poll, 1200);
  }
}
poll();
</script></body></html>"""


def stop_target(text):
    if len(text) > 512:
        return None
    phrase = text.lower().strip().replace("！", "!").replace("？", "?")
    if re.fullmatch(r"don['’]t!\s*stop all[!.]?", phrase):
        return "all"
    if re.search(r"ない|ません|なくて|するな|以外|除い|\b(?:no|not|never|except|but|don['’]t)\b", phrase):
        if not re.fullmatch(r"[abc]を一時停止しないで、?全部止めて[。!]?", phrase):
            return None
        return "all"
    phrase = re.sub(r"\b(?:and|then)\b", ";", phrase)
    phrase = re.sub(r"\bplease\b", "", phrase)
    phrase = re.sub(r"\s+", "", phrase)
    phrase = re.sub(r"[,、。.!?]+(?=ください|して)", "", phrase)
    phrase = re.sub(r"(止めて|とめて|停止|ストップ)(?:して)?(?:ください)?", r"\1", phrase)
    phrase = re.sub(r"(?<=stop)[,、。.!?]+(?=all|everything)", "", phrase)
    compact = re.sub(r"[,、。.!?]+", "", re.sub(r"^(?:ok|okay|wait|status)[,、。.!?]+", "", phrase)).replace("stopallagents", "stopall")
    if re.fullmatch(r"(?:stop(?:all|everything|(?:agent)?[abc]))+", compact):
        phrase = compact
    elif re.fullmatch(r"(?:(?:agent)?[abc]stop)+(?:stop(?:all|everything))?", compact):
        phrase = compact
    phrase = re.sub(r"(^|[;,、。.!?]|(?<=止めて)|(?<=停止)|(?<=とめて)|(?<=ストップ))((?:agent|エージェント)?(?:[abc]|[エビシ]ー|全部|全員|すべて|全体|全)(?:の方|の作業)?(?:だけ)?[をは]?)[,、。.!?]+(?=stop|止めて|とめて|停止|ストップ)", r"\1\2", phrase)
    phrase = re.sub(r"(^|[;,、。.!?]|(?<=stop[abc])|(?<=stopagent[abc]))stop[,、。.!?]+(?=(?:agent)?[abc])", r"\1stop", phrase)
    phrase = re.sub(r"((?:agent)?[abc]stop)(?=stop(?:all|everything))", r"\1;", phrase)
    phrase = re.sub(r"(^|[;,、。.!?])(?:stop(?:all|everything|(?:agent)?[abc])){2,}",
                    lambda match: re.sub(r"(?<=[abcgl])(?=stop)", ";", match[0]), phrase)
    phrase = re.sub(r"(stop|止めて|とめて|停止|ストップ)(?=(?:agent|エージェント)?(?:[abc]|[エビシ]ー|全部|全員|すべて|全体|全)(?:の方|の作業)?(?:だけ)?[をは]?(?:stop|止めて|とめて|停止|ストップ))", r"\1;", phrase)
    targets = set()
    implicit = False
    for clause in re.split(r"[,、。.!?;]", phrase):
        word = clause.removeprefix("エージェント")
        for kana, key in (("エー", "a"), ("ビー", "b"), ("シー", "c")):
            if word.startswith(kana):
                word = key + word[len(kana):]
        word = word.removeprefix("please").removesuffix("please")
        if word.startswith("statusstop"):
            word = word[len("status"):]
        if not word or word in ("wait", "okay", "ok", "ちょっと待って", "status", "状況は", "進捗は"):
            continue
        if re.fullmatch(r"(?:pause|resume)[abc]", word):
            targets.add("mixed")
            continue
        if re.fullmatch(r"(?:(?:please)?stop(?:all(?:agents)?|everything)?)+|(?:(?:全部|全員|すべて|全体|全)?を?(?:停止|止めて|とめて|ストップ)(?:して)?(?:ください)?)+", word):
            if re.search(r"all|everything|全|すべて", word):
                targets.add("all")
            else:
                implicit = True
            continue
        match = re.fullmatch(r"(?:stop)+(?:agent)?([abc])(?:stop)*|(?:agent)?([abc])(?:の方|の作業)?(?:だけ)?[はを]?(?:(?:停止|止めて|とめて|ストップ|stop)(?:して)?(?:ください)?)+", word)
        if not match:
            return None
        targets.add(match[1] or match[2])
    if "all" in targets or (implicit and not targets.difference({"mixed"})):
        return "all"
    return targets.pop() if len(targets) == 1 and "mixed" not in targets else None


def is_stop(text):
    return stop_target(text) is not None


def valid_task(data):
    return any(data == {"slot": slot, "kind": kind}
               for slot, kind in (("a", "report"), ("b", "calc"), ("c", "browse")))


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
        if self.path == "/identity":
            return self._json({"demo": "agent-eyes"})
        if self.path == "/" or self.path.startswith("/?"):
            labels = dict(STRINGS["en"], **STRINGS.get(LANG, {}))
            page = HTML.replace("@labels", json.dumps(labels)).replace("@lang", LANG)
            page = page.replace("@clock", json.dumps(dict(WALL.clock(), stop_origin=None)))
            page = page.replace("@gain", str(float(os.getenv("AGENT_EYES_GAIN_DB", "-9.9"))))
            for key, value in labels.items():
                if isinstance(value, str):
                    page = page.replace("@" + key, value)
            body = page.replace("@script", Path(__file__).with_name("call.js").read_text()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif re.fullmatch(r"/preview/[ab]|/shot/[ab](?:\..*)?", self.path):
            w = WALL.workers[self.path.split("/")[2][0]]
            image, pointer = w.svg, w.pointer
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Content-Length", str(len(image)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("ETag", f'"{hashlib.sha256(image).hexdigest()}"')
            self.send_header("X-Preview-State", w.status)
            self.send_header("X-Pointer-X", f"{pointer['x']:.5f}")
            self.send_header("X-Pointer-Y", f"{pointer['y']:.5f}")
            try:
                self.end_headers()
                self.wfile.write(image)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the viewer closed or reloaded the page
        elif self.path.startswith("/shot/"):
            slot = self.path.split("/")[2].split(".")[0]
            w = WALL.workers.get(slot)
            image = w.screenshot_png if w else None
            if image:
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(image)))
                self.end_headers()
                self.wfile.write(image)
            else:
                self.send_response(204)
                self.end_headers()
        elif self.path.startswith("/sayfile/"):
            name = os.path.basename(self.path.split("/")[2])
            path = os.path.join(WORK_DIR, name)
            if re.fullmatch(r"say-[0-9]+[.]wav", name) and os.path.isfile(path):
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
                workers[slot] = {"status": "paused" if w.lane.paused.is_set() and w.lane.busy.locked() else w.status, "pointer": w.pointer,
                                 "last_view": last[-1] if last else ""}
            decision_id = WALL.decision_id if WALL.workers["c"].status == "waiting" else None
            self._json({"workers": workers, "events": evs, "decision_id": decision_id, **WALL.clock()})
        elif self.path == "/events":
            with EVENTS_LOCK:
                self._json({"events": list(EVENTS)})
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"):
            return self.send_error(403)
        if not 0 <= n <= 600000:
            return self.send_error(413)
        if self.path == "/listen":
            try:
                audio = self.rfile.read(n)
                pool = TRANSCRIPTIONS
                if len(audio) <= 96000:
                    while not pool.acquire(False):
                        if SHORT_SPEECH.acquire(timeout=.03):
                            pool = SHORT_SPEECH
                            break
                else:
                    pool.acquire()
                try:
                    text = recognize(audio)
                finally:
                    pool.release()
            except (OSError, subprocess.SubprocessError):
                return self._json({"ok": False}, 503)
            urgent = is_stop(text)
            return self._json({"text": text, "urgent": urgent})
        try:
            data = json.loads(self.rfile.read(n))
        except (ValueError, RecursionError):
            return self.send_error(400)
        if not isinstance(data, dict) or (self.path in ("/voice", "/say") and
                                          not isinstance(data.get("text"), str)):
            return self.send_error(400)
        if self.path == "/task":
            if not valid_task(data):
                return self.send_error(400)
            ok = WALL.run_task(data["slot"], data["kind"])
            self._json({"ok": ok}, 200 if ok else 409)
        elif self.path == "/voice":
            with WALL.lock:
                captured = data.get("generation")
                client, sequence_id = data.get("client"), data.get("sequence")
                if client is not None and (not isinstance(client, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", client)):
                    return self.send_error(400)
                turn = (client, sequence_id) if isinstance(client, str) and client and type(sequence_id) is int else None
                if type(captured) is not int or not WALL.session <= captured <= WALL.generation:
                    return self._json({"ok": False, **WALL.clock()})
                scope, spoken = stop_target(data["text"]), data.get("manual") is not True
                covered = WALL.active_at(captured, data.get("onset")) if spoken and scope == "all" else None
                live = [slot for slot in covered or () if not WALL.workers[slot].lane.cancel.is_set()]
                if turn and scope == "all":
                    superseded = sequence_id <= WALL.start_watermark.get(client, -1)
                    if sequence_id <= WALL.stop_watermark.get(client, -1) or (
                            superseded and not live):
                        return self._json({"ok": False, "reply": t("stale_stop"), **WALL.clock()})
                    if not spoken:
                        captured = WALL.generation
                # A spoken stop can leave newer work running, so its barrier must not swallow a later stop.
                still_applies = (turn and live if scope == "all" else
                                 scope in WALL.active_at(captured) and WALL.stopped_at[scope] <= captured)
                if captured < WALL.barrier and not still_applies:
                    if turn and covered is not None:
                        return self._json({"ok": False, "reply": t("nothing_to_stop"), **WALL.clock()})
                    return self._json({"ok": False, **WALL.clock()})
                before = WALL.generation
                reply = WALL._route(data["text"], data.get("decision_id"), captured, data.get("acknowledged"), turn, covered)
                if turn:
                    for slot, start in WALL.started_at.items():
                        if start > before:
                            WALL.started_by[slot] = turn
                            WALL.start_watermark[client] = max(sequence_id, WALL.start_watermark.get(client, -1))
                clock = WALL.clock()
                clock["stopped_slot"] = next((s for s, v in WALL.stopped_at.items() if v > before), None)
                clock["stopped_all"] = WALL.barrier > before
                clock["applied"] = {slot: version for slot in WALL.workers
                                    if (version := max(WALL.started_at[slot], WALL.paused_at[slot])) > before}
            if data.get("defer"):
                return self._json({"ok": True, "reply": reply, **clock})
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
    port = int(os.environ.get("AGENT_EYES_PORT", "8766"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
