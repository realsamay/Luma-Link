import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from lumalink.video import VirtualCamera


@pytest.mark.parametrize("source", ["live", "stale", "disconnected"])
def test_virtual_output_format_mirror_and_privacy(monkeypatch, source):
    output = VirtualCamera()
    pixels = np.zeros((1080, 1920, 3), dtype=np.uint8)
    pixels[:, :960] = [255, 0, 0]
    output.submit(Image.fromarray(pixels))
    output.mirror = True
    if source == "stale":
        output.latest = (output.latest[0], time.monotonic() - 3)
    elif source == "disconnected":
        output.clear()
    received = []

    class FakeCamera:
        def __init__(self, **kwargs):
            assert kwargs["width"] == 1920 and kwargs["height"] == 1080 and kwargs["fps"] == 30

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def send(self, frame):
            received.append(frame.copy())

        def sleep_until_next_frame(self):
            output.stop_event.set()

    monkeypatch.setitem(sys.modules, "pyvirtualcam", SimpleNamespace(Camera=FakeCamera))
    output._run()
    assert len(received) == 1
    assert received[0].shape == (1080, 1920, 3)
    if source == "live":
        assert list(received[0][0, -1]) == [255, 0, 0]
        assert list(received[0][0, 0]) == [0, 0, 0]
    else:
        assert not received[0].any()
    assert not output.enabled and output.error is None
