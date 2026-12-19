import asyncio
import io

import pytest
from aiohttp import WSMsgType, WSServerHandshakeError
from PIL import Image

from lumalink.server import Studio, applications, validate_settings
from lumalink.tls import identity
from lumalink.video import decode_frame


@pytest.fixture
async def studio_clients(aiohttp_client, unused_tcp_port):
    studio = Studio()
    ui_app, phone_app = applications(studio, unused_tcp_port)
    ui = await aiohttp_client(ui_app, server_kwargs={"port": unused_tcp_port})
    phone = await aiohttp_client(phone_app)
    await ui.get("/")
    headers = {"Origin": f"http://127.0.0.1:{unused_tcp_port}"}
    yield studio, ui, phone, headers
    if studio.phone is not None:
        await studio.phone.close()
    studio.camera.stop()


async def connect_phone(studio, phone):
    ws = await phone.ws_connect("/phone", headers={"Authorization": "Bearer " + studio.token})
    assert (await ws.receive_json())["type"] == "configure"
    await ws.send_json(
        {
            "type": "hello",
            "name": "Test iPhone",
            "lenses": [{"id": "wide", "torch": True}, {"id": "front", "torch": False}],
        }
    )
    await ws.send_json({"type": "ack", "id": "initial"})
    await asyncio.sleep(0.02)
    return ws


def jpeg():
    out = io.BytesIO()
    Image.new("RGB", (1280, 720), (124, 180, 92)).save(out, "JPEG")
    return out.getvalue()


async def test_pairing_requires_local_cookie_and_origin(studio_clients):
    _studio, ui, phone, _headers = studio_clients
    assert (await ui.get("/api/pairing")).status == 200
    assert (await ui.get("/api/state", headers={"Host": "attacker.example"})).status == 403
    assert (await ui.post("/api/control", json={"action": "disconnect"})).status == 403
    assert (
        await ui.post(
            "/api/control", json={"action": "disconnect"}, headers={"Origin": "https://evil.example"}
        )
    ).status == 403
    ui.session.cookie_jar.clear()
    assert (await ui.get("/api/pairing")).status == 401
    with pytest.raises(WSServerHandshakeError) as error:
        await phone.ws_connect("/phone")
    assert error.value.status == 401


async def test_stream_preview_ack_and_disconnect_clears_frame(studio_clients):
    studio, ui, phone, headers = studio_clients
    ws = await connect_phone(studio, phone)
    preview = await ui.ws_connect("/preview", headers=headers)
    data = jpeg()
    await ws.send_bytes(data)
    assert (await ws.receive_json())["type"] == "frameAck"
    received = await preview.receive(timeout=2)
    assert received.type == WSMsgType.BINARY and received.data == data
    await preview.send_str("ack")
    assert studio.state()["connected"]
    assert studio.camera.latest is not None
    await preview.close()
    await ws.close()
    await asyncio.sleep(0.02)
    assert studio.jpeg is None and studio.camera.latest is None
    assert not studio.state()["connected"]


async def test_settings_commit_only_after_ack_and_errors_preserve_state(studio_clients):
    studio, ui, phone, headers = studio_clients
    ws = await connect_phone(studio, phone)
    response = await ui.post(
        "/api/control", json={"action": "configure", "settings": {"lens": "front"}}, headers=headers
    )
    assert response.status == 200
    message = await ws.receive_json()
    assert studio.settings["lens"] == "wide"
    await ws.send_json({"type": "ack", "id": message["id"]})
    await asyncio.sleep(0.02)
    assert studio.settings["lens"] == "front"
    await ui.post(
        "/api/control", json={"action": "configure", "settings": {"resolution": "4k"}}, headers=headers
    )
    message = await ws.receive_json()
    await ws.send_json({"type": "ack", "id": message["id"], "error": "Unsupported resolution"})
    await asyncio.sleep(0.02)
    assert studio.settings["resolution"] == "1080p"
    assert studio.error == "Unsupported resolution"
    await ws.close()


async def test_unavailable_lens_and_second_phone_rejected(studio_clients):
    studio, ui, phone, headers = studio_clients
    ws = await connect_phone(studio, phone)
    response = await ui.post(
        "/api/control", json={"action": "configure", "settings": {"lens": "ultrawide"}}, headers=headers
    )
    assert response.status == 400
    with pytest.raises(WSServerHandshakeError) as error:
        await phone.ws_connect("/phone", headers={"Authorization": "Bearer " + studio.token})
    assert error.value.status == 409
    await ws.close()


async def test_invalid_video_disconnects_and_revocation_rotates_token(studio_clients):
    studio, ui, phone, headers = studio_clients
    ws = await connect_phone(studio, phone)
    await ws.send_bytes(b"not a jpeg")
    assert (await ws.receive()).type == WSMsgType.CLOSE
    await ws.close()
    previous = studio.token
    response = await ui.post("/api/control", json={"action": "disconnect"}, headers=headers)
    assert response.status == 200 and studio.token != previous
    with pytest.raises(WSServerHandshakeError):
        await phone.ws_connect("/phone", headers={"Authorization": "Bearer " + previous})


@pytest.mark.parametrize(
    "settings",
    [
        {},
        [],
        {"fps": True},
        {"fps": 60},
        {"resolution": "8k"},
        {"quality": float("nan")},
        {"quality": 1},
        {"torch": 1},
        {"exposure": 3},
        {"lens": []},
        {"execute": "bad"},
    ],
)
def test_invalid_settings(settings):
    with pytest.raises(ValueError):
        validate_settings(settings)


def test_jpeg_decode_and_reject_other_formats():
    assert decode_frame(jpeg()).size == (1280, 720)
    out = io.BytesIO()
    Image.new("RGB", (32, 32)).save(out, "PNG")
    with pytest.raises(ValueError):
        decode_frame(out.getvalue())


def test_tls_identity_permissions_and_fingerprint(tmp_path):
    _context, fingerprint = identity(tmp_path, "192.168.1.25")
    assert len(fingerprint) == 64
    assert (tmp_path / "server.key").stat().st_mode & 0o777 == 0o600
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    cert = x509.load_pem_x509_certificate((tmp_path / "server.pem").read_bytes())
    assert cert.fingerprint(hashes.SHA256()).hex() == fingerprint
