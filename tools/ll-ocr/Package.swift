// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "ll-ocr",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(name: "ll-ocr", path: "Sources/ll-ocr")
    ]
)
