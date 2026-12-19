"""Run against an already running console: python tests/browser_smoke.py."""

import asyncio
import io
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import aiohttp
from PIL import Image
from playwright.async_api import async_playwright


async def wait_for(page, expression):
    for _ in range(100):
        if await page.evaluate("() => (" + expression + ")"):
            return
        await asyncio.sleep(0.1)
    raise AssertionError("Browser state did not settle: " + expression)


async def main():
    async with async_playwright() as playwright:
        executable = os.environ.get("CHROMIUM_PATH")
        browser = await playwright.chromium.launch(executable_path=executable)
        page = await browser.new_page(viewport={"width": 1440, "height": 1100})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto("http://127.0.0.1:8765")
        await page.wait_for_timeout(1200)
        assert await page.locator("#cameraControls").evaluate("el => el.disabled")
        await page.screenshot(path="docs/studio.png", full_page=True)
        await page.get_by_role("button", name="Connect your iPhone").click()
        await page.locator("#pairQr").wait_for(state="visible")
        await wait_for(page, "document.getElementById('pairQr').naturalWidth > 0")
        result = await page.evaluate("fetch('/api/pairing').then(r=>r.json())")
        pairing = parse_qs(urlparse(result["url"]).query)
        await page.get_by_role("button", name="Close pairing", exact=True).click()
        await page.locator("#gridButton").click()
        assert await page.locator("#gridButton").get_attribute("aria-pressed") == "true"
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.screenshot(path="/tmp/luma-mobile.png", full_page=True)
        overflow = await page.evaluate(
            "Array.from(document.querySelectorAll('body *')).filter(x=>x.getBoundingClientRect().right > innerWidth + 1).map(x=>[x.tagName,x.id,x.className,x.getBoundingClientRect().right])"
        )
        assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), overflow
        await page.screenshot(path="/tmp/luma-mobile.png", full_page=True)
        await page.set_viewport_size({"width": 1440, "height": 1100})
        out = io.BytesIO()
        Image.new("RGB", (1280, 720), (65, 91, 67)).save(out, "JPEG")
        pin = aiohttp.Fingerprint(bytes.fromhex(pairing["fingerprint"][0]))
        async with aiohttp.ClientSession() as client:  # noqa: SIM117
            async with client.ws_connect(
                f"https://{pairing['host'][0]}:{pairing['port'][0]}/phone",
                ssl=pin,
                headers={"Authorization": "Bearer " + pairing["token"][0]},
            ) as phone:
                await phone.receive_json()
                await phone.send_json(
                    {
                        "type": "hello",
                        "name": "Simulated test iPhone",
                        "lenses": [{"id": "wide", "torch": True}, {"id": "front", "torch": False}],
                    }
                )
                await phone.send_json({"type": "ack", "id": "initial"})
                await phone.send_bytes(out.getvalue())
                assert (await phone.receive_json())["type"] == "frameAck"
                await wait_for(page, "!document.getElementById('cameraControls').disabled")
                await wait_for(
                    page,
                    "!document.getElementById('video').hidden && document.getElementById('video').naturalWidth === 1280",
                )
                await page.locator('[data-lens="front"]').click()
                change = await phone.receive_json()
                assert change["settings"]["lens"] == "front"
                await phone.send_json({"type": "ack", "id": change["id"]})
                await wait_for(
                    page, "document.querySelector('[data-lens=front]').classList.contains('active')"
                )
                assert await page.locator('[data-lens="ultrawide"]').is_disabled()
                await page.locator("#pauseButton").click()
                change = await phone.receive_json()
                assert change["settings"]["streaming"] is False
                await phone.send_json({"type": "ack", "id": change["id"]})
                await wait_for(page, "document.getElementById('pauseButton').textContent.includes('Resume')")
                await page.locator("#video").wait_for(state="hidden")
        await wait_for(page, "document.getElementById('cameraControls').disabled")
        assert not errors, errors
        assert Path("docs/studio.png").exists()
        print(
            "PASS: desktop/mobile layout, QR, pinned TLS phone, live preview, lens ACK, pause, disconnect; no JS errors"
        )
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
