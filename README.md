# agent-eyes

[Watch the two-screen demo](docs/demo-60fps.mp4) (11.85 s, silent). This 60 fps video combines recorded tiles from the scripted demo with interpolated pointer motion.

Follow parallel work on separate screens and control it by voice. See the [project concept](docs/concept.md) and [MIT license](LICENSE).

[日本語](docs/i18n/ja/README.md) · [Requirements](docs/REQUIREMENTS.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Start a call and say “start demo”. A writes a report while B runs a calculation. Ask “status”, “stop A” or “stop all”. The names on the tiles identify scripted workers. They do not imply live Claude or Codex sessions.

## Voice setup

Install whisper.cpp with `whisper-cli` on PATH and point `AGENT_EYES_MODEL` at a multilingual Whisper model. Start your existing Irodori service and set `AGENT_EYES_TTS_URL` to its local speak endpoint. This optional local integration accepts a JSON POST with `text`, `seed` (default 11) and `out`. The service supplies the voice and writes a WAV to that path on the same machine before returning. Use headphones and allow microphone access in Chrome. The browser sends speech to the local server for transcription. Japanese uses Irodori with OS speech as fallback. English uses OS speech. Ending a call releases the microphone and leaves tasks running.

For Japanese, run `AGENT_EYES_LANG=ja AGENT_EYES_PORT=8766 ./run.sh` and open http://127.0.0.1:8766. Set `AGENT_EYES_PORT` to another free port if necessary. Keep both servers local. Generated speech is cached under `~/.cache/agent-eyes`.

## Browser lane

Use Python 3.12 and install `requirements.txt` for local summaries. Set `AGENT_EYES_LLM` to a model served at `http://127.0.0.1:11434/v1`. The browser-use model client receives up to 4,000 characters of page text. Without a model the CDP demo runs alone. Say “approval demo” to open a fixed offline page. Say “yes” to expand Details or “no” to cancel. External navigation is disabled pending a network approval gate. Stop is cooperative. An in-flight service request may finish.

## Internationalisation

English is the canonical language. All user-facing strings live in
`agent_eyes/strings.py`, keyed by locale, so a new language is one more
dict plus `AGENT_EYES_LANG=<locale>` (a Japanese locale ships as a sample).

## Running it

Use Python 3.9 or newer. A and B are drawn inside the server and never open an application. C requires a dedicated Chromium instance. The example uses Docker.

1. A and B need no setup. Skip step 2 if you only want those two.
2. Start the Chromium used by the browser form
   ```sh
   docker run -d --name agent-eyes-chrome -p 127.0.0.1:9224:9222 zenika/alpine-chrome \
     --remote-debugging-address=0.0.0.0 --remote-debugging-port=9222 --no-sandbox --disable-gpu about:blank
   ```
3. Start the workspace
   ```sh
   ./run.sh   # http://127.0.0.1:8766
   ```
4. Open `http://127.0.0.1:8766` in a browser and press "Start A + B", a per-agent task button, or use the voice entry box.

## Tests

Run `npm test` with Python 3 and Node.js 22 or later. The tests use simulated inputs and do not start any desktop applications.

## Layout

- `agent_eyes/server.py` — the workspace view (tiles, synthetic pointers, viewpoint stream, voice entry)
- `agent_eyes/demo.py` — the built-in A and B tiles (scripted work drawn as SVG)
- `agent_eyes/worker.py` — an optional adapter for an Agent Screen virtual display (over MCP, background input only), unused by the demo
- `agent_eyes/browser_worker.py` — a worker driving the dedicated Chromium over CDP (in-page synthetic cursor)
- `agent_eyes/strings.py` — externalised UI/narration strings (English canonical, locale-ready)
- `agent_eyes/mcp_client.py` / `agent_eyes/cdp.py` — minimal dependency-free clients

## Notes

- Agent Screen relies on **private macOS APIs** (SkyLight / CGVirtualDisplay and friends). A macOS update may break it, and App Store distribution is not possible.
- The optional Agent Screen adapter needs Apple Silicon, macOS 15 or newer, and the Screen Recording and Accessibility permissions. It shares your login and provides no OS sandbox.
- If neither speech service is available, read replies in the call transcript.
