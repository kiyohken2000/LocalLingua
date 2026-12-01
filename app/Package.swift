// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "LocalLingua",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(name: "LocalLingua", path: "Sources/LocalLingua")
    ]
)
