# Verification

Automated checks cover phone authentication, console Host/Origin/cookie boundaries, settings validation, unavailable lenses, single-phone exclusion, frame decode and preview forwarding, ACK-based settings commits, error propagation, disconnect cleanup, pairing revocation, and TLS identity generation. Browser checks cover initial layout, pairing dialog, responsive sizing, and control availability.

The Swift files can be syntax-parsed on Linux, but Apple's SDK is required for type checking and compilation. The macOS CI job performs an unsigned simulator build after publishing. No physical iPhone or v4l2loopback output is claimed tested unless recorded below.

## Physical acceptance checklist (pending)

- [ ] Build and run with Xcode on an actual iPhone; approve camera and LAN permissions.
- [ ] Scan pairing QR; reject an unrelated/mismatched certificate and revoked token.
- [ ] Verify rear wide, ultra wide, telephoto, and front lenses that the device supports.
- [ ] Switch unsupported 4K combinations; verify useful errors and continued prior capture.
- [ ] Test 24/30 fps, exposure, torch, and privacy pause/resume.
- [ ] Check landscape orientation and mirror in preview and the webcam consumer.
- [ ] Verify OBS, a browser meeting app, and a native calling app with v4l2loopback.
- [ ] Confirm black webcam output when paused/disconnected and after a stalled source.
- [ ] Move out of Wi-Fi range and return; verify bounded automatic reconnect.
- [ ] Background/foreground the app, take a phone call, deny permissions, and revoke pairing.
- [ ] Run 30 minutes at 720p/1080p; record iPhone model, iOS, kernel, WLAN, fps, bandwidth, heat, and battery drain.
- [ ] Measure glass-to-glass latency using a filmed clock; do not use frame-age telemetry as latency.
- [ ] Test 4K under sustained load and compare detail/color against native video; document differences.

Physical status: **not tested**. No iPhone or Mac is attached to this Linux development environment. Kernel module installation and device permissions are user setup steps, not automated changes made by this repository.

## Local verification record — 2026-12-19

- Python 3.12.3 on Linux: `pytest -q` → **21 passed**.
- `ruff check lumalink tests` → **passed**.
- `node --check lumalink/web/app.js` → **passed**.
- `swiftc -frontend -parse ios/LumaLink/*.swift` → **passed syntax parsing only**; not an iOS SDK build.
- Chromium browser smoke test → **passed**: desktop/mobile layout, QR rendering, certificate-pinned TLS connection from a simulated phone, JPEG preview, lens acknowledgement, capture pause, disconnect, and no JavaScript errors.
- Python wheel build → **passed**. Artifact: `dist/luma_link-0.1.0-py3-none-any.whl` (local build output, ignored by Git).
- Virtual-camera frame conversion/mirroring/privacy were checked with a fake camera backend, not a kernel device.
- macOS CI subsequently passed both the simulator and ARM64 device builds. The physical-device checklist remains pending.

## GitHub build verification — 2026-12-19

- [Linux tests and iOS simulator build](https://github.com/realsamay/Luma-Link/actions/runs/50478019296): **passed**.
- [ARM64 device IPA packaging](https://github.com/realsamay/Luma-Link/actions/runs/50478019334): **passed**.
- Downloaded IPA inspected locally: ZIP integrity passes; executable is ARM64 Mach-O with iOS device platform; camera and local-network usage descriptions and `lumalink` URL scheme are present.
- The initial package metadata used XcodeGen's default version label; the project now explicitly takes its version from `MARKETING_VERSION`.
- xtool 1.21.0 is installed locally, but its Darwin SDK is not installed. The added SwiftPM manifest validates; local cross-compilation remains unverified.
- No physical installation, camera capture, or iLoader signing result is claimed.
