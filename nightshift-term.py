#!/usr/bin/env python3
"""nightshift-term — an agentic terminal in the browser.

Serves an xterm.js terminal and bridges it to a real PTY over WebSocket. The PTY runs the
NightShift agent shell (`nsh`) by default, so opening the page drops you into an interactive
agent session — natural-language ops with live approvals — in a real terminal. Set
NIGHTSHIFT_TERM_CMD=/bin/bash for a plain shell instead.

stdlib only (hand-rolled minimal WebSocket). Bind behind your NSG/reverse-proxy auth: a terminal
is as privileged as shell access.
"""
import base64
import fcntl
import hashlib
import os
import pty
import select
import signal
import struct
import sys
import termios
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("NIGHTSHIFT_TERM_PORT", "8091"))
CMD = os.environ.get("NIGHTSHIFT_TERM_CMD", "nsh")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

PAGE = """<!doctype html><html><head><meta charset=utf-8><title>NightShift Terminal</title>
<link rel=stylesheet href="https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.min.css">
<style>html,body{height:100%;margin:0;background:#0d0e10}
#bar{color:#dee0e4;font:13px -apple-system,Segoe UI,sans-serif;padding:10px 16px;border-bottom:1px solid #23262c}
#bar b{color:#e87846}#term{height:calc(100% - 42px);padding:6px 10px}</style></head>
<body><div id=bar>NIGHT<b>SHIFT</b> terminal &nbsp;<span style="color:#8a8f98">· agentic shell · type what you want done</span></div>
<div id=term></div>
<script src="https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0/lib/addon-fit.min.js"></script>
<script>
const term=new Terminal({fontFamily:'Menlo,monospace',fontSize:14,theme:{background:'#0d0e10',foreground:'#dee0e4'},cursorBlink:true});
const fit=new FitAddon.FitAddon();term.loadAddon(fit);term.open(document.getElementById('term'));fit.fit();
const ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws');
ws.binaryType='arraybuffer';
ws.onopen=()=>{sendResize();term.focus()};
ws.onmessage=e=>{const d=(typeof e.data==='string')?e.data:new TextDecoder().decode(e.data);term.write(d)};
ws.onclose=()=>term.write('\\r\\n[session closed]\\r\\n');
term.onData(d=>ws.readyState===1&&ws.send(d));
function sendResize(){if(ws.readyState===1)ws.send('\\x01'+term.cols+';'+term.rows)}
window.addEventListener('resize',()=>{fit.fit();sendResize()});
</script></body></html>"""


def ws_accept(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()


def ws_send(sock, data):
    if isinstance(data, str):
        data = data.encode()
    n = len(data)
    hdr = bytearray([0x81])
    if n < 126:
        hdr.append(n)
    elif n < 65536:
        hdr.append(126); hdr += struct.pack(">H", n)
    else:
        hdr.append(127); hdr += struct.pack(">Q", n)
    sock.sendall(bytes(hdr) + data)


def ws_recv(rfile):
    """Return (opcode, payload_bytes) for one client frame, or (None, None) on close."""
    h = rfile.read(2)
    if len(h) < 2:
        return None, None
    b0, b1 = h[0], h[1]
    opcode = b0 & 0x0F
    masked = b1 & 0x80
    ln = b1 & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", rfile.read(2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", rfile.read(8))[0]
    mask = rfile.read(4) if masked else b"\0\0\0\0"
    payload = bytearray(rfile.read(ln))
    if masked:
        for i in range(ln):
            payload[i] ^= mask[i % 4]
    return opcode, bytes(payload)


def set_winsize(fd, cols, rows):
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except OSError:
        pass


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/ws" and self.headers.get("Upgrade", "").lower() == "websocket":
            return self.serve_ws()
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_ws(self):
        key = self.headers.get("Sec-WebSocket-Key", "")
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", ws_accept(key))
        self.end_headers()
        sock = self.connection

        pid, master = pty.fork()
        if pid == 0:  # child -> the terminal session
            os.environ.setdefault("TERM", "xterm-256color")
            os.execvp("/bin/bash", ["/bin/bash", "-lc",
                      f"clear; echo 'NightShift agentic terminal — talk to the OS.'; exec {CMD}"])
            os._exit(1)

        set_winsize(master, 100, 30)
        alive = threading.Event(); alive.set()

        def pump_out():
            while alive.is_set():
                try:
                    r, _, _ = select.select([master], [], [], 0.2)
                    if master in r:
                        data = os.read(master, 8192)
                        if not data:
                            break
                        ws_send(sock, data)
                except OSError:
                    break
            alive.clear()
            try:
                ws_send(sock, "")
                sock.close()
            except OSError:
                pass

        threading.Thread(target=pump_out, daemon=True).start()
        try:
            while alive.is_set():
                opcode, payload = ws_recv(self.rfile)
                if opcode is None or opcode == 0x8:      # close
                    break
                if payload[:1] == b"\x01":               # resize control: \x01cols;rows
                    try:
                        c, r = payload[1:].decode().split(";")
                        set_winsize(master, int(c), int(r))
                    except ValueError:
                        pass
                    continue
                os.write(master, payload)
        except (OSError, ConnectionError):
            pass
        finally:
            alive.clear()
            try:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            except OSError:
                pass


if __name__ == "__main__":
    print(f"nightshift-term on :{PORT} · session: {CMD}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
