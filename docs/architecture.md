# Architecture

```mermaid
flowchart LR
  Camera[iPhone AVFoundation] --> JPEG[Core Image JPEG]
  JPEG -->|Pinned TLS WebSocket| Receiver[Linux aiohttp receiver]
  Receiver -->|Decode ACK| Camera
  Receiver --> Latest[Latest decoded frame]
  Receiver -->|Latest JPEG + render ACK| UI[Local camera console]
  Latest --> VCam[pyvirtualcam / v4l2loopback]
  VCam --> Apps[Calling and streaming apps]
  UI -->|Validated settings| Receiver
  Receiver -->|Configure / acknowledgement| Camera
```

The console listens on 127.0.0.1:8765. Only `/phone` exists on the separate TLS LAN listener (8766). No cloud services or external UI assets are required. TLS certificates use the established Python cryptography library; the iPhone uses URLSession, Security, and CryptoKit for certificate pinning.

## Pairing

A `lumalink://pair` URL contains `host`, `port`, a random 256-bit bearer token, and the SHA-256 fingerprint of the server's DER leaf certificate. The QR itself is the trust anchor: only scan the QR displayed by your own laptop. The native URLSession delegate requires an exact pin match. The phone sends the bearer token in an Authorization header, never a WebSocket URL query. Pairing is session-scoped. One phone connection is allowed. Disconnect revokes the token.

The loopback console uses an HttpOnly SameSite=Strict cookie, exact Host validation against DNS rebinding, Origin checks for mutations and WebSocket upgrades, no CORS grants, no-store responses, and a CSP. It assumes the logged-in Linux user and local processes are trusted. The TLS private key is written with mode 0600 outside the checkout. HTTP access logging is disabled. The app does not record video.

## Protocol v0.1

Transport: authenticated WebSocket `wss://LAN_ADDRESS:8766/phone`.

- Phone → Linux, text: `{"type":"hello","name":"iPhone","lenses":[{"id":"wide","name":"Back Camera","torch":true}]}`.
- Linux → phone, text: `{"type":"configure","id":"…","settings":{"lens":"wide","resolution":"1080p","fps":30,"quality":0.85,"exposure":0,"torch":false,"streaming":true}}`.
- Phone → Linux, text: `{"type":"ack","id":"…"}` or the same with `"error":"…"`. The console commits requested settings only after success. Pending requests expire after eight seconds.
- Phone → Linux, binary: complete JPEG, maximum 8 MiB. Receiver accepts JPEG up to 3840 pixels per axis and 9 million total pixels. Invalid frames close the session.
- Linux → phone, text: `{"type":"frameAck"}` after validation/decoding. The phone discards capture frames until this ACK.

Capture sends fixed landscape frames; preview shows the received frame unchanged except optional mirroring. Webcam output is always 1920×1080 RGB at 30 fps, with aspect-preserving letterboxing. Mirror applies at the Linux output. A disconnected or stalled source becomes black in the webcam after at most two seconds; explicit pause clears the frame after acknowledgement. No last-frame retention across connections.

A separate loopback `/preview` WebSocket sends JPEGs to the browser. Each browser acknowledges after image load. Slow previews time out instead of accumulating queued frames. Webcam conversion runs in its own thread; capture decoding runs off the asyncio loop.

## Known boundaries

One frame in flight deliberately bounds queuing but makes throughput dependent on round-trip time. JPEG compression costs CPU/GPU and bandwidth. TCP head-of-line blocking remains. No latency estimator, adaptive bitrate, hardware video codec, audio clock synchronization, or discovery service is included. Future real-time transport work must preserve explicit pairing, per-device lens capability reporting, bounded queues, and honest telemetry.
