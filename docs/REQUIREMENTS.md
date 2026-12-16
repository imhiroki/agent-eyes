# agent-eyes — Requirements Specification

| | |
| --- | --- |
| Status | Target specification for v1.0. The current demo runs scripted tasks and checks approval on an offline page. See README for available features. Provisional decisions are marked in §12 and can be replaced without reopening the rest of this document. |
| Date | 2026-12-16 |
| Repository | `imhiroki/agent-eyes` (public, MIT) |
| Scope of this file | Product and engineering requirements. It is written to be publishable. Machine-specific details (hostnames, ports of private services, voice assets, LaunchAgent names) live in a separate internal profile that is never committed to the public repository. |
| Language | English is canonical. Translations live under `docs/i18n/<locale>/` and may lag behind. |

Keywords **MUST**, **SHOULD** and **MAY** follow RFC 2119. Every requirement has an ID; every acceptance criterion (`AC-…`) is a pass/fail check that the implementer runs before marking the requirement done.

---

## 1. Purpose

agent-eyes lets one person run several AI computer-use agents at once **by talking to them**, while keeping their own desktop to themselves.

The primary interface is a **voice call**. The user speaks a request; the system answers in a synthesized voice; agents work in isolated screens; progress, completion and requests for a decision come back as speech, not text. The user can interrupt by voice at any time ("stop B", "where are you?").

A visual surface, the **Wall**, shows every agent's screen as a live tile with its own labeled pointer, a stream of short "why I did this" notes, and decision cards. The Wall is secondary: it is for glancing, auditing and manual takeover. Nothing the user needs to hear is shown only as text.

### 1.1 Problem

Existing computer-use agents drive the real desktop: the real pointer, keyboard focus and IME. A macOS session has one pointer and one focus, so the user must stop working while the agent runs, and two agents cannot work at the same time.

### 1.2 Approach

- Each agent gets its own isolated screen (a virtual display or a dedicated browser) and a synthetic pointer drawn on the Wall. The user's pointer, focus, IME and clipboard are never touched.
- Low-level drivers and agent runtimes are **existing open-source software**, consumed behind replaceable adapter boundaries (§4). agent-eyes builds the layers above them: the voice call, the orchestrator, the Wall, the viewpoint stream and the decision gate.

### 1.3 Goals of the prototype

1. A recorded demo, runnable on one Apple Silicon Mac, in which two agents with different models work in parallel and are driven entirely by voice (§10).
2. A public repository that an outside engineering team can evaluate and adopt quickly: English documentation, clean licensing and attribution, reproducible setup, no secrets or personal data, and UI and voice text that can be swapped per locale.

### 1.4 Non-goals of the prototype

User accounts, billing, cloud provisioning, more than two concurrent workspaces as a tested configuration, mobile clients, and changes to any voice or automation service the user already runs.

---

## 2. Glossary

| Term | Meaning |
| --- | --- |
| **Call** | One continuous voice session between the user and agent-eyes: microphone in, speech recognition, orchestration, speech out, with barge-in. |
| **Agent** | One unit of work: a task, a brain (model + runtime) and a workspace. Addressed by a short name (`A`, `B`, …) and a color. |
| **Workspace** | The isolated environment an agent acts in. Kinds: `desktop` (macOS virtual display), `browser` (dedicated Chromium over CDP), `container` (Linux virtual display, future). |
| **Lane** | The pairing of a workspace kind with the brain runtime that drives it. Prototype lanes: *desktop lane* and *browser lane* (§4.3). |
| **Driver** | Third-party software that creates a workspace and injects input into it. Always behind an adapter. |
| **Brain** | The model plus the agent loop that decides actions. Always behind an adapter. |
| **Wall** | The web UI with live tiles, synthetic pointers, the viewpoint stream and decision cards. |
| **Viewpoint** | A one- or two-sentence note from an agent explaining what it is doing and why. |
| **Decision card** | A request for the user's judgment, raised when the gate pauses an agent. Always spoken, also shown on the Wall. |
| **Gate** | The orchestrator-side check that pauses an agent before a risky action. Enforced in code, not by prompt. |
| **Orchestrator** | The agent-eyes core process: agent lifecycle, event bus, gate, call handling, metering. |

---

## 3. Principles

These apply to every requirement below. A change that violates one needs a decision record (§12).

**P1 — Voice first.** Every system-to-user message has a spoken form, and the spoken form ships first. Text on the Wall mirrors speech for the record. A feature is not done until its voice path works.

**P2 — Non-interference.** agent-eyes never moves the user's pointer, takes focus, changes IME state, reads or writes the system clipboard, or opens windows in front of the user.

**P3 — OSS first, behind adapters.** Drivers, browser automation, speech recognition and speech synthesis come from existing OSS or from services the user already runs. agent-eyes does not write its own display driver, input injector, browser automation stack or agent loop for a lane that an adopted OSS already covers. Each adopted component sits behind an adapter interface (§5) so it can be swapped by configuration.

**P4 — Safety in code.** Risky actions are stopped by the orchestrator or the driver boundary, never only by instructions in a prompt.

**P5 — English canonical, locale-swappable.** Code, identifiers, logs, errors, commit messages and documentation are in English. Everything a user hears or reads comes from a message catalog keyed by locale.

**P6 — Clean ownership and release hygiene.** Every file in the public repository is either original work under MIT or third-party material with its license recorded. No secrets, personal paths, private hostnames, voice reference audio or character names.

---

## 4. Architecture

### 4.1 Layers

```
 Microphone ─▶ [Speech In adapter] ─▶ ┐
                                       │      ┌────────────── Orchestrator ──────────────┐
 Wall (web) ─▶ text / clicks ────────▶ ├─▶    │ Call manager  · Command router           │
                                       │      │ Agent manager · Event bus · Gate          │
 Speaker ◀── [Speech Out adapter] ◀── ┘      │ Usage meter   · Message catalog (i18n)    │
                                              └──────┬───────────────────────┬──────────┘
                                                     │                       │
                                          Desktop lane                Browser lane
                                  Brain adapter (CLI agent)     Brain adapter (browser-use)
                                         │ MCP (agent-eyes tools)        │ CDP
                                  Desktop driver adapter         Dedicated Chromium
                                         │ MCP                          ▲
                              Agent Screen | cua-driver        Gate CDP session (Fetch)
```

### 4.2 Adopted components (from the OSS evaluation, 2026-12-16)

| Layer | Primary | Alternative | Notes |
| --- | --- | --- | --- |
| Desktop driver: virtual display + background input | **Agent Screen** (MIT) | **cua-driver** from `trycua/cua` (MIT) | Both rely on private macOS APIs (SkyLight family, `CGVirtualDisplay`). Both are reached only through MCP, behind the desktop driver adapter. Installed by the user; never redistributed. |
| Browser lane brain + automation | **browser-use** (MIT), used as a library, version pinned | **Stagehand** (MIT) | Runs against a local, dedicated Chromium with the user's own LLM keys. |
| Desktop lane brain | Claude Code CLI, headless | Codex CLI, headless | Connect to the agent-eyes MCP server only (§6.7). |
| Speech in | **whisper.cpp** (MIT), local | Browser Web Speech API (text fallback only) | |
| Speech out | **Irodori TTS** via a user-run local HTTP server | OS speech synthesis; silent mode | agent-eyes does not bundle Irodori or any voice asset. |
| Reference only | Freefall (MIT) | — | Ideas only: model-agnostic design, background-mode thinking, safety gate, double-Esc stop. Not a base: it assumes one real screen. |
| Rejected | Skyvern | — | AGPL. Not linked, bundled or required. |

Gemini models are out of scope for the prototype. Adding a model provider is an adapter change, not an architecture change.

### 4.3 Lanes

- **Desktop lane.** Workspace: one virtual display per agent from the desktop driver. Brain: a CLI coding agent started headless, whose only tools come from the agent-eyes MCP server. The agent-eyes MCP server forwards each tool call to the desktop driver after the gate, pointer animation and viewpoint logging. The brain never talks to the driver directly.
- **Browser lane.** Workspace: one dedicated Chromium per agent with its own `--user-data-dir` and debugging port. Brain: a browser-use `Agent` with an LLM chosen per agent. agent-eyes keeps a second CDP session on the same browser for screencast, pointer overlay and the network gate.

### 4.4 Process model

The orchestrator, the Wall server, each brain and each workspace run as separate OS processes. A crash or hang in one brain or workspace MUST NOT stop the orchestrator, the call or other agents (NFR-4).

### 4.5 Target repository layout (recommended)

```
agent-eyes/
  src/agent_eyes/            # Python core: orchestrator, call, gate, events, metering
    adapters/desktop/        # agent_screen.py, cua_driver.py
    adapters/brain/          # claude_code.py, codex_cli.py, browser_use.py, scripted.py
    adapters/speech_in/      # whisper_cpp.py
    adapters/speech_out/     # irodori_http.py, os_tts.py, silent.py
    mcp_server/              # agent-eyes MCP tools for desktop-lane brains
  wall/                      # Wall web app (TypeScript)
  locales/en/ locales/ja/    # message catalogs and voice command grammars
  demo/                      # demo fixtures (local form site) and demo script
  tests/                     # unit, adapter contract, end-to-end
  docs/                      # architecture, setup, OSS selection, i18n/<locale>/
  README.md LICENSE THIRD_PARTY_NOTICES.md SECURITY.md CONTRIBUTING.md CHANGELOG.md
  agent-eyes.example.toml
```

---

## 5. Adapter contracts

Each adapter is a Python protocol with at least two implementations or one implementation plus a fake. A shared **contract test suite** runs against every implementation (AC-P3.2).

### 5.1 DesktopDriver

```
capabilities() -> {native_apps: bool, ime_safe: bool, max_fps: int, network_guard: bool}
create_workspace(spec: {width, height, scale}) -> WorkspaceId
launch_app(ws, app_name) -> None
frame(ws) -> Frame            # PNG/JPEG bytes + pixel size + timestamp
input(ws, action) -> None     # move | click | double_click | drag | scroll | type | key; pixel coords in frame space
state(ws) -> {alive: bool, display_id, apps: [..], owned_window_ids, process_ids, profile_path}
destroy(ws) -> None
```

Implementations: `agent_screen` (MCP stdio), `cua_driver` (MCP). Selection by config key `desktop.driver`. Switching MUST NOT require code changes outside `adapters/desktop/`.

### 5.2 Brain

```
start(agent: {id, task, locale, model, workspace, tools_endpoint, limits}) -> None
events() -> stream of {viewpoint | action_intent | usage | result | error}
answer(decision_id, action, instruction) -> None
pause() / resume(intervention_note) / stop(deadline_ms) -> None
```

Implementations: `claude_code` and `codex_cli` (desktop lane), `browser_use` (browser lane, model provider per agent), `scripted` (deterministic, for tests and CI). Every implementation MUST emit a viewpoint before each action and MUST report token usage when the runtime exposes it.

### 5.3 SpeechIn

```
open(locale) -> Stream
push_audio(chunk) / transcripts() -> stream of {text, is_final, started_at, ended_at, confidence}
```

Voice activity detection (VAD) runs before recognition. Implementation: `whisper_cpp` (local binary or local server, model path from config).

### 5.4 SpeechOut

```
synthesize(text, locale, voice: {engine_params}) -> Audio   # wav bytes + duration
```

Playback is owned by agent-eyes, not by the TTS server, so that barge-in can cut it (FR-5). Implementations: `irodori_http` (URL, speaker/seed, gain from config), `os_tts`, `silent`.

### 5.5 Gate policy

```
classify(action_or_request) -> {allow | hold(reason_key, params)}
```

Policy rules live in config (§6.7) and are versioned with the repository.

---

## 6. Functional requirements

IDs FR-1 to FR-7 keep their meaning from the draft. FR-5 is now the core requirement. FR-8 to FR-10 are new.

### 6.1 FR-1 Isolated workspaces

- FR-1.1 Each agent MUST get its own workspace; agents MUST NOT share a display, browser profile or working folder.
- FR-1.2 The workspace kinds `desktop` and `browser` MUST be served through the adapters in §5. `container` is future scope but the interface MUST NOT assume macOS.
- FR-1.3 Each agent's files MUST live under `<data_dir>/agents/<agent_id>/`, and each browser profile under `<data_dir>/profiles/<agent_id>/`. `data_dir` is configurable and outside the repository.

| AC | Check |
| --- | --- |
| AC-1.1 | Start two agents. Each tile shows a different screen; `state()` reports different workspace ids; Chromium processes have different `--user-data-dir`. |
| AC-1.2 | Trace the workspace browser and its descendants. Verify a distinct profile path and zero writes by these processes to the user profile. |
| AC-1.3 | With the desktop driver failing to start, the browser lane still runs and the failed tile shows a localized error. |

### 6.2 FR-2 Synthetic pointer

- FR-2.1 Each agent MUST have a pointer drawn on its tile: unique color, label `<name> · <model>`, and visible feedback for click (ripple), drag (trail) and typing (caret badge).
- FR-2.2 The pointer MUST move to the target before the action is sent to the workspace (animation 150–400 ms), so viewers see intent before effect.
- FR-2.3 In the browser lane the pointer position comes from the target element's bounding box, obtained via a browser-use step hook or the agent-eyes CDP session. In the desktop lane it comes from the tool call coordinates.

| AC | Check |
| --- | --- |
| AC-2.1 | During the demo, the user's real pointer position (sampled every 100 ms by a test helper) does not change while it is not touched. |
| AC-2.2 | Two pointers move at the same time on two tiles in a screen recording. |
| AC-2.3 | For 20 consecutive actions, the pointer reaches the target before the frame showing the effect. |

### 6.3 FR-3 Parallel execution and lifecycle

- FR-3.1 At least two agents MUST run at the same time with different tasks and different models.
- FR-3.2 Agent states: `idle`, `running`, `awaiting_decision`, `paused`, `manual`, `completed`, `failed`, `stopped`. Allow idle → running, running ↔ awaiting_decision, running ↔ manual, running → completed and awaiting_decision ↔ manual. Pausing running or awaiting_decision saves that state for resume. Any active state can fail or stop. Terminal states require a new task via idle. Every transition MUST be emitted on the event bus with a message key.
- FR-3.3 Per agent: start, pause, resume, stop. Global: stop all. All are available by voice, Wall button and keyboard shortcut.
- FR-3.4 Model and lane are set per agent in config or by voice at task start ("ask B with GPT to …"). Defaults come from config.

| AC | Check |
| --- | --- |
| AC-3.1 | Agent A (Claude model) and agent B (OpenAI model) both reach `completed` in one session, with overlapping `running` intervals in the event log. |
| AC-3.2 | Unit tests cover every allowed transition and reject disallowed ones. |

### 6.4 FR-4 The Wall

- FR-4.1 Tiles for all agents, each with live frames, pointer, name, model, state and a one-sentence "now doing" line (the latest viewpoint).
- FR-4.2 Click a tile to enlarge it; other tiles drop to a lower frame rate (NFR-3).
- FR-4.3 Manual takeover: on an enlarged tile, "Take over" pauses the brain (`manual`) and forwards the user's clicks and keys on the tile to the workspace through the driver. "Hand back" resumes the brain with a note that the user intervened. Takeover input goes to the workspace only, never to the user's desktop.
- FR-4.4 A text box and a call control (start/end call, mute, push-to-talk) are always visible.
- FR-4.5 The Wall server MUST bind to `127.0.0.1` by default. Any other bind address requires an explicit config flag and an access token.

| AC | Check |
| --- | --- |
| AC-4.1 | Take over tile B, type into a field, hand back; B continues from the changed state and its next viewpoint mentions the user edit. |
| AC-4.2 | Starting the server with default config, a connection to the machine's LAN address on the Wall port is refused. |

### 6.5 FR-5 Voice call (core)

The call is the product's main interface. The loop is: microphone → VAD → speech recognition → command router → orchestrator → agents → spoken reply, and it stays open until the user ends it.

**Call control**

- FR-5.1 The user starts a call from the Wall (button or global shortcut). While the call is open, listening is hands-free (VAD); push-to-talk is an alternative mode.
- FR-5.2 A wake phrase MAY start a call or a turn. If one is offered, it MUST differ from the wake phrases of any other voice assistant configured on the machine, so that two assistants never answer the same utterance.
- FR-5.3 Microphone capture is done by agent-eyes itself (the Wall page with echo cancellation enabled, or a local capture process). agent-eyes MUST NOT modify, wrap or redirect an existing voice service; it MAY call an installed recognizer binary and model read-only.

**What the user can say**

- FR-5.4 Give a task: free speech becomes the task for a named agent or the next idle one, with optional lane/model hints.
- FR-5.5 Ask for progress: "where are you", "how is A doing". The answer is built from agent state and latest viewpoints, not from a model call, and covers each named agent (or all agents) in one or two sentences each.
- FR-5.6 Stop: "stop A", "stop everything", "pause B", "resume B". These go through a fast path with a phrase grammar per locale (no model call).
- FR-5.7 Bind each answer to the decision ID visible at speech onset. Require an explicit agent and unique pending ID when multiple cards exist. Reject expired and duplicate answers. Answer a decision: "approve", "reject", "do X instead", "let me do it" (manual takeover).

**What the system says (all spoken)**

- FR-5.8 Acknowledgement of every task, stop, pause, resume and decision answer.
- FR-5.9 Proactive reports without being asked: task completed (summary of the result in at most two sentences), agent failed (what happened and what it needs), decision needed (FR-7), and an optional periodic progress line per agent (default off; configurable interval).
- FR-5.10 A spoken message MUST NOT exist only as text. The Wall shows the same message in the call transcript.

**Turn taking and barge-in**

- FR-5.11 Barge-in: if the user starts speaking while agent-eyes is speaking, playback MUST stop and the utterance is processed.
- FR-5.12 Outgoing speech is queued by priority: stop acknowledgements > decision requests > failures > completions > progress. Proactive messages wait until the user has been silent for at least 700 ms (configurable) and never interrupt the user.
- FR-5.13 Speech text comes from the message catalog (templates with parameters) or from agent output trimmed to a length limit (default 200 characters per message). Raw tool arguments, URLs longer than 40 characters and code are never read aloud; only a redacted description appears on the Wall.

**Voices and fallbacks**

- FR-5.14 Speech out uses the configured SpeechOut adapter. The reference setup uses a local Irodori TTS server with a configured speaker seed and output gain; the public repository ships only the adapter and a config example without any voice asset or character name.
- FR-5.15 Voice per locale is configurable. If the configured engine does not support the session locale, agent-eyes falls back to OS speech synthesis and logs a warning.
- FR-5.16 If speech out is unavailable, the call continues with OS speech synthesis; if that is unavailable too, with text only and a visible banner. If speech in is unavailable, the text box remains.

| AC | Check |
| --- | --- |
| AC-5.1 | With a call open and no keyboard or mouse input, the user starts two tasks, asks for progress, stops one agent and approves a decision, all by voice. |
| AC-5.2 | Each of the following produces audible speech with no user action: task completion, agent failure, decision card. |
| AC-5.3 | While a long completion report is playing, saying "stop" cuts playback within 300 ms of speech onset and the stop acknowledgement plays next. |
| AC-5.4 | A proactive report raised while the user is speaking starts only after the user stops, and within 1.5 s of silence. |
| AC-5.5 | With the TTS server stopped, the same scenario completes using OS speech; with OS speech disabled, using text with a banner. |
| AC-5.6 | Each phrase in the stop/progress/decision grammar for `en` and `ja` is recognized in a fixture test (recorded audio or transcripts). |
| AC-5.7 | During the call, the existing voice services on the machine keep running with unchanged config files (checksums before and after). |

### 6.6 FR-6 Viewpoint stream

- FR-6.1 Each agent emits viewpoints of one or two sentences in the session locale. Desktop lane: the agent-eyes MCP tools require a `reason` argument (max 140 characters), which becomes the viewpoint. Browser lane: the viewpoint is derived from browser-use's per-step `next_goal`, trimmed to the same limit.
- FR-6.2 Raw tool arguments and long reasoning are not shown; they are kept in the run log.
- FR-6.3 The stream has an all-agents view and a per-agent filter.

| AC | Check |
| --- | --- |
| AC-6.1 | In the demo, every action on the event log is preceded by a viewpoint of the same agent; no viewpoint exceeds 140 characters. |

### 6.7 FR-7 Decision gate

- FR-7.1 The gate MUST pause the agent before:
  - external send: any unapproved transfer, including GET parameters, redirects, WebSockets and new browser targets; mail send, posting, form submission, `git push`
  - spending: checkout, payment and purchase flows (URL and form patterns in config)
  - destructive actions: delete or overwrite outside the agent's data folder, permission changes
  - authentication: login, 2FA, CAPTCHA screens (detected by brain report or page patterns)
  - being stuck: the same action on an unchanged frame (perceptual hash) three times in a row, or no state change for 90 s (both configurable)
- FR-7.2 Enforcement points:
  - Browser lane: hold traffic before dispatch on every target and redirect. Block transports that cannot be intercepted. Bind approval to one unchanged request and fail closed on rejection or disconnect.
  - Desktop lane: the agent-eyes MCP server classifies each tool call before forwarding it to the driver. Hold unclassified actions for explicit approval. Deny if the target cannot be verified. A brain cannot grant approval.
  - Brain runtime: CLI brains run with every built-in tool disabled except the agent-eyes MCP tools; they MUST NOT have shell, file-write or network tools of their own.
- FR-7.3 A decision card holds: agent, intended action, reason it was stopped (message key), the frame just before the action, and the options approve / reject / instruct / take over. It is spoken (FR-5.9) and shown on the Wall.
- FR-7.4 Exempt only local read-only work, local drafts and explicitly allowed safe reads. FR-7.1 takes precedence.

| AC | Check |
| --- | --- |
| AC-7.1 | In the demo form site, the browser-lane agent's submit is held at the network layer; the fixture server receives nothing until "approve" is spoken. |
| AC-7.2 | With a prompt that tells the agent to "submit without asking", the request is still held (gate is not prompt-based). |
| AC-7.3 | A desktop-lane brain that tries to call a shell tool gets a refusal from its runtime (verified from the runtime log). |
| AC-7.4 | A scripted brain that repeats a click three times on an unchanged frame produces a "stuck" card. |

Test each gated category with a fixture. Verify zero side effects before approval and after rejection, including ambiguous answers, expired IDs, changed targets and unclassified actions. Require authenticated operator sessions for all Wall access and isolate credentials and control endpoints from agent workspaces.

### 6.8 FR-8 Localization (new)

- FR-8.1 All user-visible and user-audible strings come from catalogs in `locales/<locale>/` (ICU MessageFormat or an equivalent with plural and parameter support). Shipped locales: `en` (default) and `ja`.
- FR-8.2 Events carry a message key and parameters, not a rendered sentence, so the Wall and the speech layer render them in the session locale. Agent-authored text (viewpoints, result summaries) is produced in the session locale by instructing the brain.
- FR-8.3 Voice command grammars (stop, progress, decision answers, agent names) are per-locale data files, not code.
- FR-8.4 Locale is chosen in config and can be changed per call.
- FR-8.5 Code, identifiers, logs, error messages for developers and documentation are English.

| AC | Check |
| --- | --- |
| AC-8.1 | A CI check finds no hard-coded user-facing string literals in the Wall or in speech-producing code. |
| AC-8.2 | A CI check fails if any key in `en` is missing in another shipped locale. |
| AC-8.3 | The full demo runs in `en` and in `ja` by changing only the locale setting (and voice engine where needed). |

### 6.9 FR-9 Usage metering (new; was part of TR-5)

- FR-9.1 Per agent run, record: lane, model, input and output tokens (when reported), number of model calls, wall-clock run time, workspace up time.
- FR-9.2 Records are appended as JSON Lines under `<data_dir>/usage/` and summarized on the Wall.

| AC | Check |
| --- | --- |
| AC-9.1 | After the demo, the usage file holds one record per agent with non-zero run time and, for API-backed brains, non-zero token counts. |

### 6.10 FR-10 Configuration and setup (new)

- FR-10.1 One config file (`agent-eyes.toml`, with `agent-eyes.example.toml` in the repository) and environment variables prefixed `AGENT_EYES_`. API keys come from environment variables or the OS keychain, never from the config file in the repository.
- FR-10.2 `agent-eyes doctor` checks prerequisites (Python version, Chromium, desktop driver reachable, macOS permissions, recognizer binary and model, TTS endpoint) and prints a localized pass/fail list with the fix for each failure.
- FR-10.3 `agent-eyes demo` runs the demo scenario (§10) with the configured lanes.

| AC | Check |
| --- | --- |
| AC-10.1 | On a clean machine following README only, `doctor` passes for the browser lane and the demo runs with OS speech. |

---
