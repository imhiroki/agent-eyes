# Third-party notices

| Project | License | Role |
| --- | --- | --- |
| [Agent Screen](https://github.com/Fanzzzd/agent-screen) | MIT | Separate installation (v0.1.55 reference). Virtual displays and background input over MCP |
| [cua-driver](https://github.com/trycua/cua) | MIT | Planned MCP alternative. The adapter is not implemented. |
| [browser-use](https://github.com/browser-use/browser-use) | MIT | Optional dependency 0.11.2. Local model client for browser observations |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp) | MIT | Local speech recognition via whisper-cli |
| [pydantic-settings](https://github.com/pydantic/pydantic-settings) | MIT | Optional dependency 2.16.4 for local model settings |

## Prior art and alternatives

| Project | License | Role |
| --- | --- | --- |
| [Freefall](https://github.com/walidboulanouar/freefall) | MIT | Design inspiration only |
| [Stagehand](https://github.com/browserbase/stagehand) | MIT | Alternative considered, not installed |

Chromium and Irodori run separately. No speech model, reference recording or browser binary ships here. See each distribution for its terms.

The optional Docker example uses [alpine-chrome](https://github.com/Zenika/alpine-chrome). The Docker example uses the floating latest tag. The [image build project](https://github.com/jlandure/alpine-chrome/blob/master/LICENSE) uses Apache-2.0. Chromium and the packages in the image retain their own licenses. The user installs the image separately. Separate installations have no pinned version unless noted.
