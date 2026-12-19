import AVFoundation
import Combine
import CoreImage
import CryptoKit
import ImageIO
import Foundation
import Security
import UIKit

struct Pairing {
    let endpoint: URL
    let token: String
    let fingerprint: String
    init(_ url: URL) throws {
        guard url.scheme == "lumalink", url.host == "pair",
              let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { throw CameraError.message("Invalid pairing link") }
        let items = parts.queryItems ?? []
        func value(_ name: String) -> String? { items.first(where: { $0.name == name })?.value }
        guard let host = value("host"), !host.isEmpty,
              let portText = value("port"), let port = Int(portText), (1...65535).contains(port),
              let token = value("token"), token.count >= 32,
              let pin = value("fingerprint"), pin.count == 64,
              pin.allSatisfy({ $0.isHexDigit }) else { throw CameraError.message("Incomplete pairing link") }
        var endpoint = URLComponents()
        endpoint.scheme = "wss"; endpoint.host = host; endpoint.port = port; endpoint.path = "/phone"
        guard let address = endpoint.url else { throw CameraError.message("Invalid laptop address") }
        self.endpoint = address; self.token = token; self.fingerprint = pin.lowercased()
    }
}

enum CameraError: LocalizedError {
    case message(String)
    var errorDescription: String? { if case .message(let text) = self { return text }; return nil }
}

// All capture and transport state is owned by this serial queue. Published UI state is main-thread only.
final class CameraController: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    @Published var status = "Ready when you are."
    @Published var connected = false
    private let queue = DispatchQueue(label: "app.lumalink.capture", qos: .userInitiated)
    private let capture = AVCaptureSession()
    private let output = AVCaptureVideoDataOutput()
    private let context = CIContext(options: [.cacheIntermediates: false])
    private let colorSpace = CGColorSpaceCreateDeviceRGB()
    private var input: AVCaptureDeviceInput?
    private var pairing: Pairing?
    private var transport: PinnedTransport?
    private var socket: URLSessionWebSocketTask?
    private var generation = 0
    private var attempts = 0
    private var suspended = false
    private var sending = false
    private var sentAt = Date.distantPast
    private var quality: CGFloat = 0.85
    private var fps: Double = 30
    private var lastFrame = CMTime.invalid
    private var streaming = true
    private var devices: [String: AVCaptureDevice] = [:]

    override init() {
        super.init()
        let discovery = AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera, .builtInUltraWideCamera, .builtInTelephotoCamera], mediaType: .video, position: .unspecified)
        for device in discovery.devices {
            let id: String
            if device.position == .front { id = "front" }
            else if device.deviceType == .builtInUltraWideCamera { id = "ultrawide" }
            else if device.deviceType == .builtInTelephotoCamera { id = "telephoto" }
            else { id = "wide" }
            devices[id] = device
        }
        output.alwaysDiscardsLateVideoFrames = true
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.setSampleBufferDelegate(self, queue: queue)
        NotificationCenter.default.addObserver(self, selector: #selector(interrupted), name: AVCaptureSession.wasInterruptedNotification, object: capture)
        NotificationCenter.default.addObserver(self, selector: #selector(interruptionEnded), name: AVCaptureSession.interruptionEndedNotification, object: capture)
        NotificationCenter.default.addObserver(self, selector: #selector(runtimeError), name: AVCaptureSession.runtimeErrorNotification, object: capture)
    }

    private func publish(_ message: String, connected: Bool) {
        DispatchQueue.main.async {
            self.status = message; self.connected = connected
            UIApplication.shared.isIdleTimerDisabled = connected
        }
    }

    func pair(_ url: URL) {
        do {
            let value = try Pairing(url)
            AVCaptureDevice.requestAccess(for: .video) { allowed in
                self.queue.async {
                    guard allowed else { self.publish("Allow camera access in Settings → Luma Link.", connected: false); return }
                    self.close(); self.pairing = value; self.attempts = 0; self.suspended = false; self.connect()
                }
            }
        } catch { publish(error.localizedDescription, connected: false) }
    }

    func disconnect() {
        queue.async { self.pairing = nil; self.close(); self.publish("Disconnected. Scan a QR code to pair again.", connected: false) }
    }
    func suspend() {
        queue.async { self.suspended = true; self.close(); self.publish("Paused while the app is in the background.", connected: false) }
    }
    func resume() {
        queue.async {
            guard self.suspended else { return }
            self.suspended = false; self.attempts = 0
            if self.pairing != nil { self.connect() }
        }
    }
    @objc private func interrupted() { publish("Camera interrupted by iOS. Keep this app in the foreground.", connected: true) }
    @objc private func interruptionEnded() { queue.async { if self.streaming && self.socket != nil { self.capture.startRunning() } } }
    @objc private func runtimeError() { queue.async { self.failed("The camera stopped. Reconnecting…", generation: self.generation) } }

    private func close() {
        generation += 1
        socket?.cancel(with: .goingAway, reason: nil); socket = nil
        transport?.invalidate(); transport = nil
        if capture.isRunning { capture.stopRunning() }
        if let device = input?.device, device.hasTorch {
            do { try device.lockForConfiguration(); device.torchMode = .off; device.unlockForConfiguration() } catch { /* Camera is unavailable during teardown. */ }
        }
        sending = false; lastFrame = .invalid
    }

    private func connect() {
        guard let pairing = pairing, !suspended else { return }
        generation += 1
        let gen = generation
        publish("Connecting to \(pairing.endpoint.host ?? "your laptop")…", connected: false)
        let transport = PinnedTransport(fingerprint: pairing.fingerprint)
        self.transport = transport
        var request = URLRequest(url: pairing.endpoint)
        request.setValue("Bearer \(pairing.token)", forHTTPHeaderField: "Authorization")
        request.timeoutInterval = 10
        let task = transport.session.webSocketTask(with: request)
        task.maximumMessageSize = 64 * 1024
        socket = task; task.resume()
        send(["type": "hello", "name": UIDevice.current.name,
              "lenses": devices.sorted(by: {$0.key < $1.key}).map { ["id": $0.key, "name": $0.value.localizedName, "torch": $0.value.hasTorch] as [String: Any] }])
        receive(gen)
    }

    private func send(_ message: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: message),
              let text = String(data: data, encoding: .utf8), let socket = socket else { return }
        let gen = generation
        socket.send(.string(text)) { error in
            if let error = error { self.queue.async { self.failed(error.localizedDescription, generation: gen) } }
        }
    }

    private func receive(_ gen: Int) {
        socket?.receive { result in
            self.queue.async {
                guard gen == self.generation else { return }
                switch result {
                case .failure(let error): self.failed(error.localizedDescription, generation: gen)
                case .success(let message):
                    if case .string(let text) = message,
                       let data = text.data(using: .utf8),
                       let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                        if json["type"] as? String == "frameAck" { self.sending = false }
                        if json["type"] as? String == "configure", let settings = json["settings"] as? [String: Any] {
                            let id = json["id"] as? String ?? ""
                            do {
                                try self.configure(settings)
                                self.attempts = 0
                                self.send(["type": "ack", "id": id])
                                self.publish(self.streaming ? "Connected. Your laptop is in control." : "Camera paused from your laptop.", connected: true)
                            } catch {
                                self.send(["type": "ack", "id": id, "error": error.localizedDescription])
                                self.publish(error.localizedDescription, connected: true)
                            }
                        }
                    }
                    self.receive(gen)
                }
            }
        }
    }

    private func failed(_ reason: String, generation gen: Int) {
        guard gen == generation else { return }
        close()
        guard pairing != nil, !suspended else { return }
        attempts += 1
        guard attempts <= 5 else {
            publish("Connection failed. Check Wi‑Fi and scan a fresh pairing code. \(reason)", connected: false)
            return
        }
        publish("Connection interrupted. Reconnecting (\(attempts)/5)…", connected: false)
        let expected = generation
        queue.asyncAfter(deadline: .now() + min(pow(2, Double(attempts - 1)), 8)) {
            if expected == self.generation { self.connect() }
        }
    }

    private func configure(_ settings: [String: Any]) throws {
        guard let lens = settings["lens"] as? String, let device = devices[lens] else { throw CameraError.message("This iPhone does not have that lens.") }
        let resolution = settings["resolution"] as? String ?? "1080p"
        let width: Int32 = resolution == "4k" ? 3840 : resolution == "720p" ? 1280 : 1920
        let height: Int32 = width * 9 / 16
        let requestedFPS = settings["fps"] as? Double ?? 30
        let torch = settings["torch"] as? Bool ?? false
        let running = settings["streaming"] as? Bool ?? true
        guard !torch || device.hasTorch else { throw CameraError.message("This lens has no torch.") }
        guard let format = device.formats.first(where: {
            let size = CMVideoFormatDescriptionGetDimensions($0.formatDescription)
            return size.width == width && size.height == height && $0.videoSupportedFrameRateRanges.contains(where: { $0.minFrameRate <= requestedFPS && $0.maxFrameRate >= requestedFPS })
        }) else { throw CameraError.message("\(resolution) at \(Int(requestedFPS)) fps is unavailable on this lens. Choose a lower resolution.") }
        let newInput = try AVCaptureDeviceInput(device: device)
        capture.beginConfiguration()
        capture.sessionPreset = .inputPriority
        let oldInput = input
        if let oldInput = oldInput { capture.removeInput(oldInput) }
        guard capture.canAddInput(newInput) else {
            if let oldInput = oldInput { capture.addInput(oldInput) }
            capture.commitConfiguration()
            throw CameraError.message("Could not switch cameras.")
        }
        capture.addInput(newInput)
        if capture.outputs.isEmpty {
            guard capture.canAddOutput(output) else {
                capture.removeInput(newInput)
                if let oldInput = oldInput { capture.addInput(oldInput) }
                capture.commitConfiguration()
                throw CameraError.message("Could not create video output.")
            }
            capture.addOutput(output)
        }
        do {
            try device.lockForConfiguration()
            defer { device.unlockForConfiguration() }
            device.activeFormat = format
            let duration = CMTime(value: 1, timescale: Int32(requestedFPS))
            device.activeVideoMinFrameDuration = duration; device.activeVideoMaxFrameDuration = duration
            let bias = Float(settings["exposure"] as? Double ?? 0)
            device.setExposureTargetBias(min(max(bias, device.minExposureTargetBias), device.maxExposureTargetBias), completionHandler: nil)
            if device.isFocusModeSupported(.continuousAutoFocus) { device.focusMode = .continuousAutoFocus }
            if device.isWhiteBalanceModeSupported(.continuousAutoWhiteBalance) { device.whiteBalanceMode = .continuousAutoWhiteBalance }
            if device.hasTorch {
                if torch && running { try device.setTorchModeOn(level: 0.5) } else { device.torchMode = .off }
            }
        } catch {
            capture.removeInput(newInput)
            if let oldInput = oldInput { capture.addInput(oldInput) }
            capture.commitConfiguration()
            throw error
        }
        if let connection = output.connection(with: .video) {
            if connection.isVideoOrientationSupported { connection.videoOrientation = .landscapeRight }
            if connection.isVideoMirroringSupported { connection.automaticallyAdjustsVideoMirroring = false; connection.isVideoMirrored = false }
        }
        capture.commitConfiguration()
        input = newInput
        quality = CGFloat(settings["quality"] as? Double ?? 0.85)
        fps = requestedFPS; streaming = running
        lastFrame = .invalid
        if streaming && !capture.isRunning { capture.startRunning() }
        if !streaming && capture.isRunning { capture.stopRunning() }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard streaming, let socket = socket else { return }
        if sending {
            if Date().timeIntervalSince(sentAt) > 5 { failed("Video acknowledgement timed out", generation: generation) }
            return
        }
        let time = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        if lastFrame.isValid && CMTimeGetSeconds(time - lastFrame) < (1 / fps) * 0.9 { return }
        guard let buffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let image = CIImage(cvPixelBuffer: buffer)
        guard let jpeg = context.jpegRepresentation(of: image, colorSpace: colorSpace,
                  options: [CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): quality]) else { return }
        guard jpeg.count < 8 * 1024 * 1024 else { publish("Frame too large. Reduce JPEG quality on your laptop.", connected: true); return }
        sending = true; sentAt = Date(); lastFrame = time
        let gen = generation
        socket.send(.data(jpeg)) { error in
            if let error = error { self.queue.async { self.failed(error.localizedDescription, generation: gen) } }
        }
    }
}

// The QR is the out-of-band trust anchor. Never accept a certificate that differs from its pin.
final class PinnedTransport: NSObject, URLSessionDelegate {
    private let fingerprint: String
    private(set) lazy var session = URLSession(configuration: .ephemeral, delegate: self, delegateQueue: nil)
    init(fingerprint: String) { self.fingerprint = fingerprint; super.init() }
    func invalidate() { session.invalidateAndCancel() }
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust,
              let certificate = SecTrustGetCertificateAtIndex(trust, 0) else {
            completionHandler(.cancelAuthenticationChallenge, nil); return
        }
        let bytes = SecCertificateCopyData(certificate) as Data
        let actual = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        guard actual == fingerprint else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}
