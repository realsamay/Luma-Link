// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "LumaLink",
    platforms: [.iOS(.v16)],
    products: [.library(name: "LumaLink", targets: ["LumaLink"])],
    targets: [
        .target(name: "LumaLink", path: "LumaLink", exclude: ["Info.plist"])
    ],
    swiftLanguageModes: [.v5]
)
