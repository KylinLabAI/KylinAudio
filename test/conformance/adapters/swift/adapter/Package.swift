// swift-tools-version:5.9
import PackageDescription

// Build glue only: an executable that depends on the published Swift wrapper
// package by path (no recognition logic lives here).
//
// The package root sits one level below adapters/swift/ because SwiftPM derives
// a path dependency's identity from its folder name ("swift"); a package rooted
// directly in adapters/swift/ would collide with wrappers/swift/ and SwiftPM
// would reject the dependency as cyclic.
let package = Package(
    name: "conformance-swift",
    platforms: [.macOS(.v13)],
    dependencies: [
        .package(path: "../../../../../wrappers/swift"),
    ],
    targets: [
        .executableTarget(
            name: "adapter",
            dependencies: [.product(name: "KylinAudio", package: "swift")],
            path: "Sources/adapter"),
    ]
)
