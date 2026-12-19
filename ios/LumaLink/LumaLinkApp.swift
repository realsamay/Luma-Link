import SwiftUI
import AVFoundation

@main
struct LumaLinkApp: App {
    @StateObject private var camera = CameraController()
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            ContentView(camera: camera)
                .preferredColorScheme(.dark)
                .onOpenURL { camera.pair($0) }
                .onChange(of: phase) { value in
                    if value == .background { camera.suspend() }
                    if value == .active { camera.resume() }
                }
        }
    }
}

struct ContentView: View {
    @ObservedObject var camera: CameraController
    @State private var link = ""
    private let lime = Color(red: 0.84, green: 0.94, blue: 0.57)
    var body: some View {
        ZStack {
            Color(red: 0.06, green: 0.08, blue: 0.06).ignoresSafeArea()
            VStack(alignment: .leading, spacing: 24) {
                HStack { Text("luma link").font(.title2.weight(.semibold)); Spacer(); Text("FOR IPHONE").font(.caption2).foregroundStyle(lime) }
                Spacer()
                Image(systemName: camera.connected ? "video.badge.waveform.fill" : "camera.aperture")
                    .font(.system(size: 70, weight: .ultraLight)).foregroundStyle(lime)
                Text(camera.connected ? "A new point\nof view." : "Your camera.\nYour Linux.")
                    .font(.system(size: 48, weight: .light)).tracking(-2)
                Text(camera.status).font(.body).foregroundStyle(.secondary)
                if camera.connected {
                    Text("Control lenses, exposure, and quality from your laptop. Keep this app open while you stream.")
                        .font(.callout).foregroundStyle(.secondary)
                    Button("Disconnect", role: .destructive) { camera.disconnect() }.buttonStyle(.bordered)
                } else {
                    Text("Scan the QR code in the Linux console with your iPhone Camera app, or paste its pairing link below.")
                        .font(.callout).foregroundStyle(.secondary)
                    TextField("lumalink://pair?…", text: $link)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .padding().background(.white.opacity(0.06)).clipShape(RoundedRectangle(cornerRadius: 12))
                        .accessibilityLabel("Pairing link")
                    Button { if let url = URL(string: link) { camera.pair(url) } }
                        label: { HStack { Text("Connect to laptop"); Spacer(); Image(systemName: "arrow.up.right") }.padding(8) }
                        .buttonStyle(.borderedProminent).tint(lime).foregroundStyle(.black)
                }
                Spacer()
                HStack { Circle().fill(lime).frame(width: 5, height: 5); Text("LOCAL WI-FI · ENCRYPTED · NO CLOUD").font(.system(size: 9, design: .monospaced)).tracking(1) }.foregroundStyle(.secondary)
            }.padding(30)
        }
    }
}
