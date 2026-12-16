"""Minimal Chrome DevTools Protocol client over a pure-Python WebSocket.

Enough of RFC 6455 to talk to a headless Chromium started with
--remote-debugging-port. No third-party dependencies.
"""
import base64
import json
import os
import socket
import struct
import threading
import time
import urllib.request


class CdpError(Exception):
    pass


class _Ws:
    def __init__(self, url):
        # ws://host:port/path
        rest = url[5:]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CdpError("websocket handshake failed")
            buf += chunk
        if b"101" not in buf.split(b"\r\n")[0]:
            raise CdpError(f"websocket upgrade refused: {buf[:120]!r}")
        self._buf = buf.split(b"\r\n\r\n", 1)[1]

    def send_text(self, text):
        data = text.encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        n = len(data)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + mask + masked)

    def _read_exact(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise CdpError("websocket closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def recv_text(self):
        payload = b""
        while True:
            try:
                h = self._read_exact(2)
            except socket.timeout:
                if self._buf or payload:
                    raise
                continue
            fin = h[0] & 0x80
            opcode = h[0] & 0x0F
            ln = h[1] & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read_exact(8))[0]
            data = self._read_exact(ln) if ln else b""
            if opcode == 9:  # ping -> pong
                continue
            payload += data
            if fin:
                return payload.decode("utf-8", "replace")


class CdpClient:
    def __init__(self, http_base):
        self.http_base = http_base.rstrip("/")
        req = urllib.request.Request(
            self.http_base + "/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=15) as r:
            target = json.loads(r.read())
        self._target_lock = threading.Lock()
        self.target_id = target.get("id")
        try:
            self.ws = _Ws(target["webSocketDebuggerUrl"])
        except Exception:
            self._close_target()
            raise
        self.closed = False
        self._id = 0
        self._pending = {}
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._reader = threading.Thread(target=self._loop, daemon=True)
        self._reader.start()

    def _disconnect(self):
        with self._lock:
            if self.closed:
                return
            self.closed = True
            for request in self._pending.values():
                request["event"].set()
        try:
            self.ws.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.ws.sock.close()

    def _loop(self):
        while True:
            try:
                msg = json.loads(self.ws.recv_text())
            except Exception:
                self.close()
                return
            with self._lock:
                request = self._pending.get(msg.get("id"))
                if request:
                    request["msg"] = msg
                    request["event"].set()

    def call(self, method, params=None, timeout=30):
        with self._lock:
            if self.closed:
                raise CdpError("CDP disconnected")
            self._id += 1
            mid = self._id
            ev = threading.Event()
            self._pending[mid] = {"event": ev, "msg": None}
        try:
            with self._send_lock:
                if self.closed:
                    raise CdpError("CDP disconnected")
                try:
                    self.ws.send_text(json.dumps(
                        {"id": mid, "method": method, "params": params or {}}))
                except OSError as exc:
                    self.close()
                    raise CdpError("CDP send failed") from exc
            received = ev.wait(timeout)
        finally:
            with self._lock:
                msg = self._pending.pop(mid)["msg"]
        if not received:
            self.close()
        if not received or msg is None:
            raise CdpError(f"timeout or disconnect: {method}")
        if "error" in msg:
            raise CdpError(str(msg["error"]))
        return msg.get("result", {})

    def _close_target(self):
        with self._target_lock:
            target_id, self.target_id = self.target_id, None
        if target_id:
            try:
                with urllib.request.urlopen(self.http_base + "/json/close/" + target_id, timeout=3):
                    pass
            except OSError:
                pass

    def close(self):
        self._disconnect()
        self._close_target()
