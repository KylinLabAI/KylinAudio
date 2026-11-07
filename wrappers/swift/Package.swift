// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "KylinAudio",
    platforms: [.macOS(.v13)],
    products: [
        .library(name: "KylinAudio", targets: ["KylinAudio"]),
    ],
    targets: [
        .target(name: "KylinAudio", path: "Sources/KylinAudio"),
    ]
)
