import asyncio
import io
import json
import secrets
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlencode

import qrcode
from aiohttp import WSMsgType, web

from .video import VirtualCamera, decode_frame

WEB = Path(__file__).parent / "web"


class Studio:
    def __init__(self, host="127.0.0.1", phone_port=8766, fingerprint="", device=None):
        self.token = secrets.token_urlsafe(32)
        self.cookie = secrets.token_urlsafe(32)
        self.host, self.phone_port, self.fingerprint = host, phone_port, fingerprint
        self.phone = None
        self.info = {}
        self.camera = VirtualCamera(device)
        self.jpeg = None
        self.frame_id = 0
        self.received = deque(maxlen=120)
        self.last_frame = 0
        self.error = None
        self.pending = {}
        self.settings = {
            "lens": "wide",
            "resolution": "1080p",
            "fps": 30,
            "quality": 0.85,
            "exposure": 0,
            "torch": False,
            "streaming": True,
        }

    def pairing_url(self):
        return "lumalink://pair?" + urlencode(
            {"host": self.host, "port": self.phone_port, "token": self.token, "fingerprint": self.fingerprint}
        )

    def state(self):
        now = time.monotonic()
        recent = [(t, n) for t, n in self.received if now - t < 3]
        span = recent[-1][0] - recent[0][0] if len(recent) > 1 else 0
        return {
            "connected": self.phone is not None,
            "device": self.info,
            "settings": self.settings,
            "pending": bool(self.pending),
            "fps": round((len(recent) - 1) / span, 1) if span else 0,
            "mbps": round(sum(n for _, n in recent[1:]) * 8 / span / 1e6, 1) if span else 0,
            "frameAge": round((now - self.last_frame) * 1000) if self.last_frame else None,
            "virtualCamera": self.camera.enabled,
            "mirror": self.camera.mirror,
            "error": self.error or self.camera.error,
            "host": self.host,
            "phonePort": self.phone_port,
        }

    async def phone_socket(self, request):
        if not secrets.compare_digest(request.headers.get("Authorization", ""), "Bearer " + self.token):
            raise web.HTTPUnauthorized()
        if self.phone is not None:
            raise web.HTTPConflict(text="An iPhone is already connected")
        ws = web.WebSocketResponse(max_msg_size=8 * 1024 * 1024, heartbeat=10)
        # Reserve the phone slot before yielding to the handshake.
        self.phone = ws
        try:
            await ws.prepare(request)
            await ws.send_json({"type": "configure", "id": "initial", "settings": self.settings})
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    try:
                        frame = await asyncio.to_thread(decode_frame, msg.data)
                    except (OSError, ValueError):
                        await ws.close(code=1003, message=b"Invalid JPEG")
                        break
                    self.jpeg = msg.data
                    self.frame_id += 1
                    self.last_frame = time.monotonic()
                    self.received.append((self.last_frame, len(msg.data)))
                    self.camera.submit(frame)
                    # ACK after decoding bounds the sender to one frame in flight.
                    await ws.send_json({"type": "frameAck"})
                elif msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                        if not isinstance(data, dict):
                            raise TypeError()
                        if data.get("type") == "hello":
                            self.info = {
                                "name": str(data.get("name", "iPhone"))[:80],
                                "lenses": data.get("lenses", [])[:8],
                            }
                        elif data.get("type") == "ack":
                            pending = self.pending.pop(data.get("id"), None)
                            if data.get("error"):
                                self.error = str(data["error"])[:300]
                            else:
                                if pending:
                                    self.settings.update(pending)
                                    if not self.settings["streaming"]:
                                        self.jpeg = None
                                        self.camera.clear()
                                self.error = None
                    except (ValueError, TypeError, KeyError):
                        await ws.close(code=1003, message=b"Invalid control message")
                        break
        finally:
            self.phone = None
            self.info = {}
            self.jpeg = None
            self.received.clear()
            self.last_frame = 0
            self.pending.clear()
            self.camera.clear()
        return ws

    async def control(self, request):
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise TypeError("Expected an object")
            action = data.get("action")
            if action == "virtual":
                if type(data.get("enabled")) is not bool:
                    raise ValueError("Expected enabled boolean")
                if data["enabled"]:
                    self.camera.start()
                else:
                    await asyncio.to_thread(self.camera.stop)
            elif action == "mirror":
                if type(data.get("enabled")) is not bool:
                    raise ValueError("Expected enabled boolean")
                self.camera.mirror = data["enabled"]
            elif action == "disconnect":
                self.token = secrets.token_urlsafe(32)
                if self.phone is not None:
                    await self.phone.close(code=1000, message=b"Unpaired from laptop")
            elif action == "configure":
                settings = validate_settings(data.get("settings"))
                if self.phone is None:
                    raise web.HTTPConflict(text="Connect an iPhone first")
                if self.pending:
                    raise web.HTTPConflict(text="Waiting for camera confirmation")
                lens = settings.get("lens")
                if lens and lens not in [
                    x.get("id") for x in self.info.get("lenses", []) if isinstance(x, dict)
                ]:
                    raise ValueError("This lens is unavailable on the connected iPhone")
                ident = secrets.token_hex(8)
                self.pending[ident] = settings
                await self.phone.send_json(
                    {"type": "configure", "id": ident, "settings": self.settings | settings}
                )
                asyncio.create_task(self.expire(ident))
            else:
                raise ValueError("Unknown action")
        except (ValueError, TypeError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        return web.json_response(self.state())

    async def expire(self, ident):
        await asyncio.sleep(8)
        if self.pending.pop(ident, None) is not None:
            self.error = "Camera did not confirm the change. Reconnect your iPhone."

    async def preview(self, request):
        ws = web.WebSocketResponse(heartbeat=15)
        await ws.prepare(request)
        last = -1
        try:
            while not ws.closed:
                if self.jpeg is not None and self.frame_id != last:
                    last = self.frame_id
                    await asyncio.wait_for(ws.send_bytes(self.jpeg), 2)
                    # Browser ACK after rendering: a slow preview cannot build a queue.
                    msg = await asyncio.wait_for(ws.receive(), 5)
                    if msg.type != WSMsgType.TEXT or msg.data != "ack":
                        break
                else:
                    await asyncio.sleep(1 / 30)
        except (TimeoutError, ConnectionError, RuntimeError):
            pass
        finally:
            await ws.close()
        return ws


def validate_settings(value):
    if not isinstance(value, dict) or not value:
        raise ValueError("Expected camera settings")
    choices = {
        "lens": {"wide", "ultrawide", "telephoto", "front"},
        "resolution": {"720p", "1080p", "4k"},
        "fps": {24, 30},
    }
    for key, val in value.items():
        if key in choices:
            if isinstance(val, bool) or not isinstance(val, (str, int)) or val not in choices[key]:
                raise ValueError(f"Invalid {key}")
        elif key in {"quality", "exposure"}:
            low, high = (0.4, 0.95) if key == "quality" else (-2, 2)
            if type(val) not in (int, float) or not low <= val <= high:
                raise ValueError(f"Invalid {key}")
        elif key in {"torch", "streaming"}:
            if type(val) is not bool:
                raise ValueError(f"Invalid {key}")
        else:
            raise ValueError(f"Unknown setting: {key}")
    return value


def applications(studio, ui_port=8765):
    origin = f"http://127.0.0.1:{ui_port}"

    @web.middleware
    async def protect(request, handler):
        if request.host != f"127.0.0.1:{ui_port}":
            raise web.HTTPForbidden(text="Use the localhost console URL")
        if (request.method != "GET" or request.path == "/preview") and request.headers.get(
            "Origin"
        ) != origin:
            raise web.HTTPForbidden()
        public = request.path in {"/", "/app.js", "/style.css", "/icon.svg"}
        if not public and not secrets.compare_digest(request.cookies.get("luma", ""), studio.cookie):
            raise web.HTTPUnauthorized()
        response = await handler(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob:; connect-src 'self' ws://127.0.0.1:*; frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    ui = web.Application(middlewares=[protect], client_max_size=8192)

    async def index(request):
        response = web.FileResponse(WEB / "index.html")
        response.set_cookie("luma", studio.cookie, httponly=True, samesite="Strict")
        return response

    async def asset(request):
        return web.FileResponse(WEB / request.match_info["asset"])

    async def state(request):
        return web.json_response(studio.state())

    async def pairing(request):
        return web.json_response({"url": studio.pairing_url()})

    async def qr(request):
        image = qrcode.make(studio.pairing_url(), box_size=6, border=3)
        out = io.BytesIO()
        image.save(out, format="PNG")
        return web.Response(body=out.getvalue(), content_type="image/png")

    ui.router.add_get("/", index)
    ui.router.add_get("/{asset:app.js|style.css|icon.svg}", asset)
    ui.router.add_get("/api/state", state)
    ui.router.add_get("/api/pairing", pairing)
    ui.router.add_get("/api/qr", qr)
    ui.router.add_post("/api/control", studio.control)
    ui.router.add_get("/preview", studio.preview)
    phone = web.Application(client_max_size=8 * 1024 * 1024)
    phone.router.add_get("/phone", studio.phone_socket)
    return ui, phone
