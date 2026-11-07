// swift-tools-version:5.9
//
// The macOS Swift cell (plan §3/§6.1, G-18). The executable links the shipped
// libkylin_audio.dylib: KYLINAUDIO_LIB_DIR, set by the conformance runner from
// KYLINAUDIO_LIB, supplies both -L and the rpath, so the binary loads that same
// dylib at run time. Without it the source still type-checks but cannot link.
import PackageDescription
import Foundation

let libDir = ProcessInfo.processInfo.environment["KYLINAUDIO_LIB_DIR"] ?? ""
let linkFlags: [LinkerSetting] = libDir.isEmpty ? [] : [
    .unsafeFlags(["-L", libDir, "-Xlinker", "-rpath", "-Xlinker", libDir]),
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
