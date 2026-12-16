#!/bin/bash
# agent-eyes — start the visible agent workspace (wall server).
cd "$(dirname "$0")"
exec python3 -m agent_eyes.server
