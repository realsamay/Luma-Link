<div align="center">
<img src="lumalink/web/icon.svg" width="72" alt="Luma Link" />

# Luma Link

**Your best camera. Now on your Linux.**

A local iPhone camera companion, a calm Linux camera console, and a virtual webcam for your everyday apps.

**Preview release · Linux + iOS 16+ · Wi-Fi · Video only**
</div>

![Luma Link camera console](docs/studio.png)

## What is implemented

- Native Swift/AVFoundation companion: rear wide, ultra wide, telephoto, and front camera discovery. Available lenses depend on the iPhone.
- Remote lens selection, 720p/1080p/4K capture requests, 24/30 fps, JPEG quality, exposure compensation, torch, and capture pause.
- TLS WebSocket streaming, certificate-pinned QR pairing, one phone at a time, and bounded reconnection attempts.
- Linux console with live preview, composition grid, mirror, fullscreen, received frame rate, incoming bandwidth, and frame freshness.
- `v4l2loopback` output through `pyvirtualcam`: stable **1920×1080 at 30 fps**, letterboxed as needed. 4K refers to incoming capture/preview, not virtual-camera output.
- Optional native desktop window through pywebview, or the same console in your browser.

**This is an initial implementation, not a hardware-certified Continuity Camera replacement.** Linux integration is tested with a simulated phone. The iPhone app passes simulator and ARM64 device builds in GitHub Actions; physical-device testing is still pending. It is not yet distributed through the App Store or TestFlight.

## Start on Linux

Requires Python 3.11+ and a graphical web browser.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
luma-link
```

You can also launch with `./run.sh`, which creates a local virtual environment on first use.

The console opens at `http://127.0.0.1:8765`. The phone connects to the laptop's LAN IP over TLS on TCP port 8766. Both devices must be on the same reachable network; guest Wi-Fi client isolation may prevent this. If automatic address detection selects your VPN or another interface:

```bash
luma-link --host 192.168.1.25
```

Allow incoming TCP 8766 from your trusted local subnet in your firewall. Never forward it from the internet. Console port 8765 binds only to loopback. Keep the process running during calls. Only run one instance per user.

### Native desktop window (optional)

Install pywebview's GTK/WebKit or Qt dependencies for your distribution, then:

```bash
pip install -e '.[desktop]'
luma-link --desktop
```

The browser console works without GTK/WebKit integration. See [pywebview's Linux setup](https://pywebview.flowrl.com/guide/installation.html).

### Enable the webcam device

On Ubuntu / Debian / Linux Mint, install the kernel module and headers:

```bash
sudo apt install v4l2loopback-dkms linux-headers-$(uname -r)
sudo modprobe v4l2loopback video_nr=10 card_label="Luma Link" exclusive_caps=1
```

Secure Boot may require enrolling the module signing key. On other distributions, install the matching v4l2loopback package and kernel headers. Ensure your user has permission to write the device. Luma Link does not run as root or change kernel settings automatically.

Click **Enable webcam** in the console, then choose **Luma Link** in OBS, Zoom, or your calling app. Some apps need restarting after the device is enabled. If multiple virtual cameras exist:

```bash
luma-link --device /dev/video10
```

## Install the iPhone companion

For installation directly from Xcode, you need a **Mac with Xcode**, an Apple development signing team (a personal team can be used for development), and an iPhone running iOS 16 or later. For iLoader, use the IPA build instructions below instead. Alternatively, Linux can cross-compile this app with xtool and its Darwin SDK; see below.

On the Mac:

```bash
brew install xcodegen
cd ios
xcodegen generate
open LumaLink.xcodeproj
```

1. Select the LumaLink target and set your development team under **Signing & Capabilities**. Change the bundle identifier if your signing team requires it.
2. Connect your iPhone, enable Developer Mode if prompted, select it as the destination, and run the app.
3. Open **Pair iPhone** in the Linux console. Scan its QR code with the iPhone's Camera app, then open the link in Luma Link. Alternatively, paste the copied pairing link in the companion.
4. Allow camera and local-network access. Keep Luma Link in the foreground. Mount the phone horizontally for the fixed landscape video orientation.
5. Choose a lens and enable the virtual webcam from the laptop.

Pairing pins this session's TLS certificate from the QR; it does not install a root certificate or bypass a mismatched pin. Restarting the Linux receiver creates a new session identity and requires pairing again. Clicking **Disconnect & create a new pairing code** revokes the current token. Pairing secrets remain in memory and are not committed or logged.

### Build locally on Linux with xtool

The `ios/Package.swift`, `ios/xtool.yml`, and `ios/Xtool-Info.plist` files use the same camera source as the Xcode project. Install [xtool and its Darwin SDK](https://xtool.sh/documentation/xtool/installation-linux/) first. Installing xtool alone does not install the Apple SDK.

```bash
swift sdk list  # should include darwin
cd ios
xtool dev build --configuration release --ipa
```

xtool writes its app/IPA output under `ios/xtool/`. The build command above does not request Apple account login or signing; import the IPA into iLoader for signing and installation. To create the SDK from an Xcode archive you already downloaded, use `xtool sdk install /path/to/Xcode.xip`.

Local environment checked on 2026-12-19: xtool 1.21.0 is installed, but `xtool sdk status` reports **Not installed**. The Swift package manifest validates; a local cross-build is not yet verified.

### Build an IPA for iLoader without owning a Mac

The repository includes **Build iPhone IPA**, a GitHub Actions workflow that builds on a hosted Mac. It produces a physical-device ARM64 IPA, not a simulator app. No Apple signing certificate is needed in CI; your sideloading tool performs signing during installation.

1. Push the project to your GitHub repository.
2. Open **Actions → Build iPhone IPA → Run workflow** (it also runs on relevant pushes to `main`).
3. After the build succeeds, download the **LumaLink-iphone-unsigned** artifact and unzip it to obtain `LumaLink.ipa`.
4. Import that file in [iLoader](https://iloader.app/) and follow its signing and installation prompts. Enter Apple credentials only into your own sideloading tool, never GitHub workflow files.
5. Open Luma Link on the iPhone and pair it with the running Linux console.

The workflow has successfully compiled and packaged a physical-device IPA. Package integrity, ARM64 iOS platform, camera/LAN usage descriptions, and pairing URL scheme have been verified. Signing, physical installation, and streaming on an actual iPhone still need testing.

If you have a Mac with Xcode and XcodeGen, `./scripts/build-iphone.sh ~/Downloads` builds the IPA directly into that Mac's Downloads folder.

## Quality and latency, honestly

This version sends independently compressed **SDR JPEG frames** over a TLS WebSocket. The phone permits one frame in flight and waits for the receiver's decode acknowledgement before sending another. Capture discards frames while busy; preview and virtual-camera consumers retain only their latest frame. This bounds application buffering, but TCP retransmissions, encoding, network round trips, device temperature, and competing traffic can still cause latency or jitter.

Use 5/6 GHz Wi-Fi and start at 1080p / 30 fps / 85% quality. Lower the resolution or quality if measured received fps drops. 4K JPEG is bandwidth-intensive. Received fps can be lower than the capture rate. The UI's **frame age** measures elapsed time since receipt on Linux, **not end-to-end latency**.

Apple's native Camera app may use processing, HDR, stabilization, and formats this capture pipeline does not reproduce. There is no guarantee of identical Camera-app output, zero latency, or zero jitter. Hardware H.264/HEVC over a real-time transport is the next major performance milestone; it is not implemented here.

Not implemented: Bluetooth video, audio/microphone forwarding, USB transport, automatic Bonjour discovery, background iPhone capture, dynamic orientation, recording, or 4K virtual-camera output. Automatic focus and white balance use device-supported continuous modes.

## Development and verification

```bash
pip install -e '.[dev]'
pytest -q
ruff check lumalink tests
node --check lumalink/web/app.js
```

For the browser integration check, start the console separately, then run:

```bash
playwright install chromium
python tests/browser_smoke.py
```

`requirements.lock` records the exact Python packages used for this build's verification. Use `pip install -r requirements.lock` before `pip install -e .` to reproduce that environment.

See [architecture and protocol](docs/architecture.md) and [hardware acceptance checklist](docs/testing.md). GitHub Actions runs Linux tests/build and an unsigned iOS simulator build when the repository is published. Simulator builds do not verify physical camera behavior.

## Publish to your GitHub repository

The project is published at [realsamay/Luma-Link](https://github.com/realsamay/Luma-Link). For a separate fork or repository, add its remote and push:

```bash
git remote add origin https://github.com/YOUR_ACCOUNT/YOUR_REPOSITORY.git
git push -u origin main
```

Do not commit TLS private keys, pairing URLs, provisioning profiles, or developer certificates. The default session identity is stored outside the repository in `~/.local/share/luma-link/`.

## References

- [Apple: camera device discovery](https://developer.apple.com/documentation/avfoundation/avcapturedevice/discoverysession)
- [Apple: JPEG export with Core Image](https://developer.apple.com/documentation/CoreImage/CIContext/jpegRepresentation%28of%3AcolorSpace%3Aoptions%3A%29)
- [pyvirtualcam and Linux v4l2loopback](https://pypi.org/project/pyvirtualcam/)
- [XcodeGen project specification](https://yonaskolb.github.io/XcodeGen/Docs/ProjectSpec.html)
