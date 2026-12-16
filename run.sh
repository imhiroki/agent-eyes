#!/bin/bash
# Agent Wall — start the visible agent workspace (wall server).
cd "$(dirname "$0")"
exec python3 -m agentwall.server
