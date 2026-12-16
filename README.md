# Agent Eyes — a visible workspace for agents

Ask out loud, and agents get to work on **separate screens that never occupy your desktop** — while you watch their pointers move side by side.

See [docs/concept.md](docs/concept.md) for the idea in short.

## What it does

- **Isolated environments, truly in parallel**: a single macOS session has exactly one system pointer and one focus, so real-pointer parallelism is impossible. Agent Eyes gives every agent its own isolated environment instead:
  - Form 1: an [Agent Screen](https://github.com/Fanzzzd/agent-screen) virtual display (one per agent, background input only)
  - Form 2: a dedicated Chromium driven over CDP (a separate instance from your browser, running in Docker)
- **Dedicated pointers**: each agent gets a synthetic pointer with its own colour and name tag, drawn over its tile in the workspace view. In the browser form, the same pointer is injected into the page itself.
- **Non-interference**: your real pointer, focus and screen are never used (background input only; `real_input` is never used).
- **A stream of viewpoints**: every agent narrates what it is doing and why, one line at a time, under the tiles — you see the reasoning, not just the result.
- **Voice entry**: spoken or typed instructions (e.g. from the Saber voice pipeline's speech recognition, or the input box) start work, and status is spoken back through Irodori TTS (the local Saber TTS server at `127.0.0.1:18950`).

## Internationalisation

English is the default. Set `AGENT_EYES_LANG=ja` before starting the server
to get Japanese progress messages, spoken replies and sample report text.
The dashboard controls remain in English. The message catalog lives in
`agent_eyes/strings.py`.

Run `python3 -m unittest discover` to check the package and startup settings
without starting a live server.

## Running it

Requirements: macOS (Apple Silicon), Python 3.9+, Docker.

1. Install Agent Screen (for the virtual-display form)
   - Install the official DMG from https://github.com/Fanzzzd/agent-screen/releases into `/Applications`.
   - On first run, grant **Screen Recording** and **Accessibility** in Agent Screen's settings screen (macOS only lets the user grant these in person).
2. Start the Chromium used by the browser form
   ```sh
   docker run -d --name agent-eyes-chrome -p 9223:9222 zenika/alpine-chrome \
     --remote-debugging-address=0.0.0.0 --remote-debugging-port=9222 --no-sandbox --disable-gpu about:blank
   ```
3. Start the workspace
   ```sh
   ./run.sh   # http://127.0.0.1:8765
   # For Japanese narration on another port, run this instead
   AGENT_EYES_LANG=ja AGENT_EYES_PORT=8766 ./run.sh
   ```
4. Open `http://127.0.0.1:8765` for the default command or `http://127.0.0.1:8766` for the Japanese example. Press "Start demo (all)", a per-agent task button, or use the voice entry box.

## Layout

- `agent_eyes/server.py` — the workspace view (tiles, synthetic pointers, viewpoint stream, voice entry)
- `agent_eyes/worker.py` — a worker on an Agent Screen virtual display (over MCP, background input only)
- `agent_eyes/browser_worker.py` — a worker driving the dedicated Chromium over CDP (in-page synthetic cursor)
- `agent_eyes/strings.py` — externalised UI/narration strings (English canonical, locale-ready)
- `agent_eyes/mcp_client.py` / `agent_eyes/cdp.py` — minimal dependency-free clients

## Notes

- Agent Screen relies on **private macOS APIs** (SkyLight / CGVirtualDisplay and friends). A macOS update may break it, and App Store distribution is not possible.
- The virtual-display form needs the Screen Recording and Accessibility permissions. Without them, that tile shows an error and only the browser form works.
- Spoken replies need a local Irodori TTS server; without one, everything still works silently.

## Credits and licence

- Screen-operation design: [Freefall](https://github.com/walidboulanouar/freefall) (MIT) — the model-agnostic voice + screen agent design this prototype builds on.
- Virtual displays and background input: [Agent Screen](https://github.com/Fanzzzd/agent-screen) (MIT). The background-input recipe originates from [trycua/cua](https://github.com/trycua/cua) (MIT).
- Speech synthesis: Irodori TTS (local stack, separate project).
- The code in this repository is MIT licensed (see `LICENSE`).
