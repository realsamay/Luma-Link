"""One latest-frame slot: slow consumers never build a video backlog."""

import io
import threading
import time

import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 9_000_000


def decode_frame(data):
    with Image.open(io.BytesIO(data)) as image:
        if (
            image.format != "JPEG"
            or image.width > 3840
            or image.height > 3840
            or image.width * image.height > 9_000_000
        ):
            raise ValueError("Expected a JPEG no larger than 4K")
        image.load()
        return image.convert("RGB")


class VirtualCamera:
    def __init__(self, device=None):
        self.device = device
        self.enabled = False
        self.error = None
        self.latest = None
        self.mirror = False
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None

    def submit(self, image):
        with self.lock:
            self.latest = (image, time.monotonic())

    def clear(self):
        with self.lock:
            self.latest = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.error = None
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=3)
        self.enabled = False

    def _run(self):
        try:
            import pyvirtualcam

            # Stable webcam format across lens / input-resolution changes.
            with pyvirtualcam.Camera(
                width=1920, height=1080, fps=30, device=self.device, backend="v4l2loopback"
            ) as camera:
                self.enabled = True
                while not self.stop_event.is_set():
                    with self.lock:
                        latest = self.latest
                    if latest and time.monotonic() - latest[1] < 2:
                        frame = ImageOps.pad(latest[0], (1920, 1080), color="black")
                        if self.mirror:
                            frame = ImageOps.mirror(frame)
                        pixels = np.asarray(frame)
                    else:
                        pixels = np.zeros((1080, 1920, 3), dtype=np.uint8)
                    camera.send(pixels)
                    camera.sleep_until_next_frame()
        except (RuntimeError, OSError, ValueError, ImportError) as exc:
            self.error = f"Virtual camera unavailable: {exc}"
        finally:
            self.enabled = False
