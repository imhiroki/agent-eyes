"""Minimal stdio MCP client (JSON-RPC 2.0, newline-delimited).

Used to talk to the Agent Screen MCP server, which gives each agent
session its own virtual display on macOS.
"""
import json
import subprocess
import threading
import time


class McpError(Exception):
    pass


class McpClient:
    def __init__(self, command):
        self.proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._id = 0
        self._lock = threading.Lock()
        self._pending = {}
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self):
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            mid = msg.get("id")
            if mid is not None and mid in self._pending:
                self._pending[mid]["msg"] = msg
                self._pending[mid]["event"].set()

    def _send(self, obj):
        self.proc.stdin.write(json.dumps(obj) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params=None, timeout=60):
        with self._lock:
            self._id += 1
            mid = self._id
            ev = threading.Event()
            self._pending[mid] = {"event": ev, "msg": None}
            self._send({"jsonrpc": "2.0", "id": mid, "method": method,
                        "params": params or {}})
        if not ev.wait(timeout):
            raise McpError(f"timeout waiting for {method}")
        msg = self._pending.pop(mid)["msg"]
        if "error" in msg:
            raise McpError(str(msg["error"]))
        return msg.get("result")

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def initialize(self, name="agent-eyes"):
        result = self.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": name, "version": "0.1.0"},
        })
        self.notify("notifications/initialized")
        return result

    def call_tool(self, name, arguments=None, timeout=90):
        result = self.request("tools/call",
                              {"name": name, "arguments": arguments or {}},
                              timeout=timeout)
        texts = []
        image = None
        for item in result.get("content", []):
            if item.get("type") == "text":
                texts.append(item.get("text", ""))
            elif item.get("type") == "image":
                image = item.get("data")
        text = "\n".join(texts)
        if result.get("isError"):
            raise McpError(text or f"tool {name} failed")
        return text, image

    def close(self):
        try:
            self.proc.kill()
        except Exception:
            pass
