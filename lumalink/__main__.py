import argparse
import asyncio
import signal
import socket
import threading
import webbrowser
from pathlib import Path

from aiohttp import web

from .server import Studio, applications
from .tls import identity


def local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


async def serve(args, stop=None):
    context, fingerprint = identity(Path.home() / ".local/share/luma-link", args.host)
    studio = Studio(args.host, args.phone_port, fingerprint, args.device)
    ui, phone = applications(studio, args.port)
    runners = [web.AppRunner(app, access_log=None) for app in (ui, phone)]
    try:
        for runner in runners:
            await runner.setup()
        await web.TCPSite(runners[0], "127.0.0.1", args.port).start()
        await web.TCPSite(runners[1], "0.0.0.0", args.phone_port, ssl_context=context).start()
        url = f"http://127.0.0.1:{args.port}"
        print(f"Luma Link console: {url}\nPhone endpoint: {args.host}:{args.phone_port}", flush=True)
        if not args.no_browser and not args.desktop:
            webbrowser.open(url)
        if stop is None:
            stopped = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, stopped.set)
            await stopped.wait()
        else:
            while not stop.is_set():
                await asyncio.sleep(0.2)
    finally:
        if studio.phone is not None:
            await studio.phone.close()
        await asyncio.to_thread(studio.camera.stop)
        for runner in runners:
            await runner.cleanup()


def main():
    parser = argparse.ArgumentParser(description="Luma Link · iPhone webcam for Linux")
    parser.add_argument("--host", default=local_ip(), help="LAN address reachable by your iPhone")
    parser.add_argument("--port", type=int, default=8765, help="Loopback console port")
    parser.add_argument("--phone-port", type=int, default=8766, help="Encrypted phone connection port")
    parser.add_argument("--device", help="Virtual camera device, for example /dev/video10")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--desktop", action="store_true", help="Open a native window (desktop extra required)"
    )
    args = parser.parse_args()
    if args.desktop:
        try:
            import webview
        except ImportError:
            parser.error("Install the desktop extra: pip install '.[desktop]'")
        stop = threading.Event()
        worker = threading.Thread(target=lambda: asyncio.run(serve(args, stop)), daemon=True)
        worker.start()
        # Wait for listener before opening the webview.
        import time

        for _ in range(50):
            try:
                with socket.create_connection(("127.0.0.1", args.port), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.1)
        webview.create_window(
            "Luma Link",
            f"http://127.0.0.1:{args.port}",
            width=1380,
            height=900,
            min_size=(900, 680),
            background_color="#101212",
        )
        try:
            webview.start()
        finally:
            stop.set()
            worker.join(timeout=5)
    else:
        asyncio.run(serve(args))


if __name__ == "__main__":
    main()
