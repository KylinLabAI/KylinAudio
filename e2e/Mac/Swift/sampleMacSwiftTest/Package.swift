// swift-tools-version:5.9
//
// The macOS Swift cell links the dylib staged in the app-owned bundle at lib/
// relative to this package. No module-location environment variable is used.
import PackageDescription
import Foundation

let libDir = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    .appendingPathComponent("lib").path
let linkFlags: [LinkerSetting] = [
    // The binary lives in .build/release and the staged module in ../../lib.
    .unsafeFlags(["-L", libDir, "-Xlinker", "-rpath",
                  "-Xlinker", "@loader_path/../../lib"]),
]

let package = Package(
    name: "sampleMacSwiftTest",
    products: [
        .executable(name: "sampleMacSwiftTest", targets: ["sampleMacSwiftTest"]),
    ],
    targets: [
        .systemLibrary(name: "CKylinAudio", path: "Sources/CKylinAudio"),
        .executableTarget(
            name: "sampleMacSwiftTest",
            dependencies: ["CKylinAudio"],
            path: "Sources/sampleMacSwiftTest",
            linkerSettings: linkFlags
        ),
    ]
)
