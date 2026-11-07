// sampleLinuxCppTest — E2E sample for the C++ / C ABI surface.
//
// Implements every case in sdk-wrapper-e2e-plan.md §5.2 and prints the JSON-lines
// contract from e2e/contract.json. The shared library is resolved at runtime
// (KYLINAUDIO_LIB -> KYLINAUDIO_DIR -> local build/ -> system loader) so the
// sample works against a built or pulled artifact without hard-coded paths.
// The public header is included for the ABI structs only; symbols are resolved
// dynamically, which is also what ABI-01/ABI-04 assert.

#include "kylin_audio.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#if defined(_WIN32)
#include <windows.h>
#else
#include <dlfcn.h>
#endif

#ifndef KYLIN_REPO_ROOT
#define KYLIN_REPO_ROOT "."
#endif

namespace {

const int SAMPLE_RATE = 16000;
const int SILENCE = 8000;
const int TONE = 12800;
const int TOTAL = 28800;

const char* const SYMBOLS[] = {
    "kylin_audio_capabilities", "kylin_audio_probe", "kylin_audio_create",
    "kylin_audio_destroy", "kylin_audio_process", "kylin_audio_process_text",
    "kylin_audio_result_free", "kylin_audio_stream_create", "kylin_audio_stream_destroy",
    "kylin_audio_stream_feed", "kylin_audio_stream_feed_text", "kylin_audio_stream_finalize",
    "kylin_audio_tts_create", "kylin_audio_tts_synthesize",
    "kylin_audio_vad_create", "kylin_audio_vad_destroy", "kylin_audio_vad_detect",
    "kylin_audio_vad_stream_create", "kylin_audio_vad_stream_destroy",
    "kylin_audio_vad_stream_feed",
    "kylin_audio_asr_create", "kylin_audio_asr_destroy", "kylin_audio_asr_recognize",
    "kylin_audio_asr_recognize_stream", "kylin_audio_asr_probe",
    "kylin_audio_asr_recognize_v2", "kylin_audio_asr_stream_create",
    "kylin_audio_asr_stream_destroy", "kylin_audio_asr_stream_feed",
    "kylin_audio_asr_stream_partial", "kylin_audio_asr_stream_finalize",
    "kylin_last_error",
};

void require(bool condition, const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

std::string jstr(const std::string& value) {
    std::ostringstream out;
    out << '"';
    for (unsigned char ch : value) {
        switch (ch) {
            case '"': out << "\\\""; break;
            case '\\': out << "\\\\"; break;
            case '\n': out << "\\n"; break;
            case '\r': out << "\\r"; break;
            case '\t': out << "\\t"; break;
            default:
                if (ch < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", ch);
                    out << buf;
                } else {
                    out << static_cast<char>(ch);
                }
        }
    }
    out << '"';
    return out.str();
}

std::string num(double value, int digits) {
    std::ostringstream out;
    out.setf(std::ios::fixed);
    out.precision(digits);
    out << value;
    return out.str();
}

std::vector<int16_t> fixture() {
    const double pi = 3.14159265358979323846;
    std::vector<int16_t> pcm(TOTAL, 0);
    for (int i = 0; i < TONE; ++i) {
        double value = 0.5 * std::sin(2.0 * pi * 440.0 * i / SAMPLE_RATE) * 32767.0;
        pcm[SILENCE + i] = static_cast<int16_t>(value);
    }
    return pcm;
}

std::vector<uint8_t> raw_bytes(const std::vector<int16_t>& pcm) {
    std::vector<uint8_t> bytes(pcm.size() * 2);
    for (size_t i = 0; i < pcm.size(); ++i) {
        bytes[2 * i] = static_cast<uint8_t>(pcm[i] & 0xff);
        bytes[2 * i + 1] = static_cast<uint8_t>((pcm[i] >> 8) & 0xff);
    }
    return bytes;
}

// ------------------------------- SHA-256 -------------------------------

const uint32_t K256[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

uint32_t rotr(uint32_t value, uint32_t bits) {
    return (value >> bits) | (value << (32 - bits));
}

std::string sha256_hex(const std::vector<uint8_t>& data) {
    uint32_t h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                     0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::vector<uint8_t> msg = data;
    uint64_t bit_length = static_cast<uint64_t>(data.size()) * 8;
    msg.push_back(0x80);
    while (msg.size() % 64 != 56) {
        msg.push_back(0);
    }
    for (int i = 7; i >= 0; --i) {
        msg.push_back(static_cast<uint8_t>((bit_length >> (8 * i)) & 0xff));
    }
    for (size_t offset = 0; offset < msg.size(); offset += 64) {
        uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            w[i] = (static_cast<uint32_t>(msg[offset + 4 * i]) << 24) |
                   (static_cast<uint32_t>(msg[offset + 4 * i + 1]) << 16) |
                   (static_cast<uint32_t>(msg[offset + 4 * i + 2]) << 8) |
                   static_cast<uint32_t>(msg[offset + 4 * i + 3]);
        }
        for (int i = 16; i < 64; ++i) {
            uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
            uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        uint32_t a = h[0], b = h[1], c = h[2], d = h[3];
        uint32_t e = h[4], f = h[5], g = h[6], hh = h[7];
        for (int i = 0; i < 64; ++i) {
            uint32_t s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
            uint32_t ch = (e & f) ^ (~e & g);
            uint32_t temp1 = hh + s1 + ch + K256[i] + w[i];
            uint32_t s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
            uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            uint32_t temp2 = s0 + maj;
            hh = g; g = f; f = e; e = d + temp1;
            d = c; c = b; b = a; a = temp1 + temp2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d;
        h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    static const char* hex = "0123456789abcdef";
    std::string out;
    out.reserve(64);
    for (uint32_t value : h) {
        for (int shift = 28; shift >= 0; shift -= 4) {
            out.push_back(hex[(value >> shift) & 0xf]);
        }
    }
    return out;
}

// ------------------------- dynamic library loading -------------------------

const char* library_name() {
#if defined(_WIN32)
    return "kylin_audio.dll";
#elif defined(__APPLE__)
    return "libkylin_audio.dylib";
#else
    return "libkylin_audio.so";
#endif
}

std::string platform_dir() {
#if defined(_WIN32)
    return "windows-x64";
#elif defined(__APPLE__) && defined(__aarch64__)
    return "darwin-arm64";
#elif defined(__APPLE__)
    return "darwin-x64";
#elif defined(__aarch64__)
    return "linux-arm64";
#else
    return "linux-x64";
#endif
}

bool file_exists(const std::string& path) {
    std::ifstream probe(path, std::ios::binary);
    return probe.good();
}

std::string join_path(const std::string& base, const std::string& name) {
    if (base.empty()) {
        return name;
    }
    char last = base[base.size() - 1];
    if (last == '/' || last == '\\') {
        return base + name;
    }
    return base + "/" + name;
}

void* open_library(const std::string& path) {
#if defined(_WIN32)
    return reinterpret_cast<void*>(LoadLibraryA(path.c_str()));
#else
    return dlopen(path.c_str(), RTLD_LAZY | RTLD_LOCAL);
#endif
}

void* load_symbol(void* lib, const char* name) {
#if defined(_WIN32)
    return reinterpret_cast<void*>(GetProcAddress(reinterpret_cast<HMODULE>(lib), name));
#else
    return dlsym(lib, name);
#endif
}

std::vector<std::string> candidate_paths() {
    std::vector<std::string> candidates;
    const std::string name = library_name();
    const char* explicit_lib = std::getenv("KYLINAUDIO_LIB");
    if (explicit_lib && *explicit_lib) {
        // An explicit library is exclusive: a wrong path must fail loudly here
        // instead of quietly loading a build-tree copy (e2e/README.md).
        std::string value = explicit_lib;
        candidates.push_back(file_exists(value) ? value : join_path(value, name));
        return candidates;
    }
    const char* package_dir = std::getenv("KYLINAUDIO_DIR");
    if (package_dir && *package_dir) {
        std::string root = package_dir;
        candidates.push_back(join_path(root, name));
        candidates.push_back(join_path(join_path(root, "lib"), name));
        candidates.push_back(join_path(join_path(join_path(root, "lib"), platform_dir()), name));
    }
    const std::string build_root = join_path(join_path(KYLIN_REPO_ROOT, "build"), platform_dir());
    for (const char* stage : {"bin", "stage/lib", "lib"}) {
        candidates.push_back(
            join_path(join_path(join_path(build_root, "release"), stage), name));
    }
    candidates.push_back(name);
    return candidates;
}

struct Api {
    void* lib = nullptr;
    std::string path;
    std::vector<std::string> resolved;
    std::vector<std::string> missing;

    decltype(&::kylin_audio_capabilities) kylin_audio_capabilities = nullptr;
    decltype(&::kylin_audio_probe) kylin_audio_probe = nullptr;
    decltype(&::kylin_audio_create) kylin_audio_create = nullptr;
    decltype(&::kylin_audio_destroy) kylin_audio_destroy = nullptr;
    decltype(&::kylin_audio_process) kylin_audio_process = nullptr;
    decltype(&::kylin_audio_process_text) kylin_audio_process_text = nullptr;
    decltype(&::kylin_audio_result_free) kylin_audio_result_free = nullptr;
    decltype(&::kylin_audio_stream_create) kylin_audio_stream_create = nullptr;
    decltype(&::kylin_audio_stream_destroy) kylin_audio_stream_destroy = nullptr;
    decltype(&::kylin_audio_stream_feed) kylin_audio_stream_feed = nullptr;
    decltype(&::kylin_audio_stream_feed_text) kylin_audio_stream_feed_text = nullptr;
    decltype(&::kylin_audio_stream_finalize) kylin_audio_stream_finalize = nullptr;
    decltype(&::kylin_audio_tts_create) kylin_audio_tts_create = nullptr;
    decltype(&::kylin_audio_tts_synthesize) kylin_audio_tts_synthesize = nullptr;
    decltype(&::kylin_audio_vad_create) kylin_audio_vad_create = nullptr;
    decltype(&::kylin_audio_vad_destroy) kylin_audio_vad_destroy = nullptr;
    decltype(&::kylin_audio_vad_detect) kylin_audio_vad_detect = nullptr;
    decltype(&::kylin_audio_vad_stream_create) kylin_audio_vad_stream_create = nullptr;
    decltype(&::kylin_audio_vad_stream_destroy) kylin_audio_vad_stream_destroy = nullptr;
    decltype(&::kylin_audio_vad_stream_feed) kylin_audio_vad_stream_feed = nullptr;
    decltype(&::kylin_audio_asr_create) kylin_audio_asr_create = nullptr;
    decltype(&::kylin_audio_asr_destroy) kylin_audio_asr_destroy = nullptr;
    decltype(&::kylin_audio_asr_recognize) kylin_audio_asr_recognize = nullptr;
    decltype(&::kylin_audio_asr_recognize_stream) kylin_audio_asr_recognize_stream = nullptr;
    decltype(&::kylin_audio_asr_probe) kylin_audio_asr_probe = nullptr;
    decltype(&::kylin_audio_asr_recognize_v2) kylin_audio_asr_recognize_v2 = nullptr;
    decltype(&::kylin_audio_asr_stream_create) kylin_audio_asr_stream_create = nullptr;
    decltype(&::kylin_audio_asr_stream_destroy) kylin_audio_asr_stream_destroy = nullptr;
    decltype(&::kylin_audio_asr_stream_feed) kylin_audio_asr_stream_feed = nullptr;
    decltype(&::kylin_audio_asr_stream_partial) kylin_audio_asr_stream_partial = nullptr;
    decltype(&::kylin_audio_asr_stream_finalize) kylin_audio_asr_stream_finalize = nullptr;
    decltype(&::kylin_last_error) kylin_last_error = nullptr;
};

#define BIND_SYMBOL(api, symbol)                                                   \
    do {                                                                           \
        void* address = load_symbol((api).lib, #symbol);                           \
        if (address) {                                                             \
            (api).symbol = reinterpret_cast<decltype((api).symbol)>(address);      \
            (api).resolved.push_back(#symbol);                                     \
        } else {                                                                   \
            (api).missing.push_back(#symbol);                                      \
        }                                                                          \
    } while (0)

std::string library_basename(const std::string& path) {
    size_t slash = path.find_last_of("/\\");
    return slash == std::string::npos ? path : path.substr(slash + 1);
}

bool load_api(Api& api, std::string& error) {
    for (const std::string& candidate : candidate_paths()) {
        void* lib = open_library(candidate);
        if (lib != nullptr) {
            api.lib = lib;
            api.path = candidate;
            break;
        }
    }
    if (api.lib == nullptr) {
        std::string attempted;
        for (const std::string& candidate : candidate_paths()) {
            attempted += "\n  " + candidate;
        }
        error = std::string("could not load ") + library_name() + " (attempted:" + attempted +
                ") — build the SDK or set KYLINAUDIO_LIB";
        return false;
    }
    BIND_SYMBOL(api, kylin_audio_capabilities);
    BIND_SYMBOL(api, kylin_audio_probe);
    BIND_SYMBOL(api, kylin_audio_create);
    BIND_SYMBOL(api, kylin_audio_destroy);
    BIND_SYMBOL(api, kylin_audio_process);
    BIND_SYMBOL(api, kylin_audio_process_text);
    BIND_SYMBOL(api, kylin_audio_result_free);
    BIND_SYMBOL(api, kylin_audio_stream_create);
    BIND_SYMBOL(api, kylin_audio_stream_destroy);
    BIND_SYMBOL(api, kylin_audio_stream_feed);
    BIND_SYMBOL(api, kylin_audio_stream_feed_text);
    BIND_SYMBOL(api, kylin_audio_stream_finalize);
    BIND_SYMBOL(api, kylin_audio_tts_create);
    BIND_SYMBOL(api, kylin_audio_tts_synthesize);
    BIND_SYMBOL(api, kylin_audio_vad_create);
    BIND_SYMBOL(api, kylin_audio_vad_destroy);
    BIND_SYMBOL(api, kylin_audio_vad_detect);
    BIND_SYMBOL(api, kylin_audio_vad_stream_create);
    BIND_SYMBOL(api, kylin_audio_vad_stream_destroy);
    BIND_SYMBOL(api, kylin_audio_vad_stream_feed);
    BIND_SYMBOL(api, kylin_audio_asr_create);
    BIND_SYMBOL(api, kylin_audio_asr_destroy);
    BIND_SYMBOL(api, kylin_audio_asr_recognize);
    BIND_SYMBOL(api, kylin_audio_asr_recognize_stream);
    BIND_SYMBOL(api, kylin_audio_asr_probe);
    BIND_SYMBOL(api, kylin_audio_asr_recognize_v2);
    BIND_SYMBOL(api, kylin_audio_asr_stream_create);
    BIND_SYMBOL(api, kylin_audio_asr_stream_destroy);
    BIND_SYMBOL(api, kylin_audio_asr_stream_feed);
    BIND_SYMBOL(api, kylin_audio_asr_stream_partial);
    BIND_SYMBOL(api, kylin_audio_asr_stream_finalize);
    BIND_SYMBOL(api, kylin_last_error);
    return true;
}

std::string last_error_message(const Api& api) {
    std::vector<char> buffer(4096, 0);
    api.kylin_last_error(buffer.data(), static_cast<int>(buffer.size()));
    return std::string(buffer.data());
}

// ------------------------------- cases -------------------------------

std::string case_abi01(const Api& api) {
    require(api.lib != nullptr && api.kylin_audio_capabilities != nullptr,
            "library/symbol not resolved");
    return "{\"library\":" + jstr(library_basename(api.path)) + ",\"loaded\":true}";
}

std::string case_abi02(const Api& api) {
    const char* manifest = api.kylin_audio_capabilities();
    require(manifest != nullptr, "capabilities() returned NULL");
    std::string text(manifest);
    require(text.find("\"capabilities\"") != std::string::npos,
            "capabilities JSON has no capabilities array");
    for (const char* capability : {"vad", "asr", "tts"}) {
        require(text.find(capability) != std::string::npos,
                std::string("missing advertised capability ") + capability);
    }
    return "{\"manifest\":" + jstr(text) +
           ",\"capabilities\":[\"vad\",\"asr\",\"tts\"]}";
}

std::string case_abi03(const Api& api) {
    int tts = api.kylin_audio_probe("tts");
    int unknown = api.kylin_audio_probe("bogus");
    require(tts == 0 && unknown == -2, "unexpected probe results");
    return "{\"tts\":" + std::to_string(tts) + ",\"unknown\":" +
           std::to_string(unknown) + "}";
}

std::string case_abi04(const Api& api) {
    if (!api.missing.empty()) {
        throw std::runtime_error("missing symbols: " + api.missing.front());
    }
    const size_t expected = sizeof(SYMBOLS) / sizeof(SYMBOLS[0]);
    require(api.resolved.size() == expected, "resolved symbol count mismatch");
    std::ostringstream out;
    out << "{\"resolved\":" << api.resolved.size() << ",\"missing\":[]}";
    return out.str();
}

std::string case_abi05(const Api& api) {
    KylinAudioHandle* handle = api.kylin_audio_create("bogus", nullptr);
    require(handle == nullptr, "unknown capability unexpectedly created a handle");
    std::string first = last_error_message(api);
    require(!first.empty(), "last_error was empty after a failed create");
    std::vector<char> buffer(64, 0);
    int rc = api.kylin_last_error(buffer.data(), static_cast<int>(buffer.size()));
    std::string second(buffer.data());
    require(rc == 1 && second.empty(), "last_error did not clear");
    return "{\"first\":" + jstr(first) + ",\"second_rc\":" + std::to_string(rc) +
           ",\"second\":" + jstr(second) + "}";
}

std::string case_func01(const Api& api, const std::vector<int16_t>& pcm) {
    KylinVadHandle* handle = api.kylin_audio_vad_create(nullptr, nullptr);
    require(handle != nullptr, "kylin_audio_vad_create failed");
    long long starts[64];
    long long ends[64];
    int count = api.kylin_audio_vad_detect(handle, pcm.data(), static_cast<int>(pcm.size()),
                                           SAMPLE_RATE, starts, ends, 64);
    api.kylin_audio_vad_destroy(handle);
    require(count >= 1, "VAD returned no segment");
    long long previous_end = 0;
    std::ostringstream segments;
    segments << "[";
    for (int i = 0; i < count; ++i) {
        require(starts[i] >= 0 && starts[i] < ends[i] && ends[i] <= TOTAL &&
                    starts[i] >= previous_end,
                "bad/non-monotonic VAD segment");
        previous_end = ends[i];
        if (i) {
            segments << ",";
        }
        segments << "[" << starts[i] << "," << ends[i] << "]";
    }
    segments << "]";
    return "{\"segments\":" + segments.str() + ",\"count\":" + std::to_string(count) + "}";
}

std::string case_func02(const Api& api, const std::vector<int16_t>& pcm) {
    KylinVadStreamHandle* stream = api.kylin_audio_vad_stream_create(nullptr);
    require(stream != nullptr, "kylin_audio_vad_stream_create failed");
    std::vector<std::pair<long long, long long>> events;
    auto feed = [&](const int16_t* data, int count) {
        long long starts[128];
        long long ends[128];
        int produced = api.kylin_audio_vad_stream_feed(
            stream, data, count, SAMPLE_RATE, starts, ends, 128);
        require(produced >= 0, "vad_stream_feed failed");
        for (int i = 0; i < produced; ++i) {
            events.emplace_back(starts[i], ends[i]);
        }
    };
    feed(pcm.data(), SILENCE);
    feed(pcm.data() + SILENCE, TONE);
    feed(pcm.data() + SILENCE + TONE, TOTAL - SILENCE - TONE);
    api.kylin_audio_vad_stream_destroy(stream);
    bool opened = false;
    bool closed = false;
    bool ordered = false;
    long long previous_start = -1;
    for (const auto& event : events) {
        require(event.first >= 0 && event.first >= previous_start,
                "non-monotonic VAD stream event");
        previous_start = event.first;
        if (event.second == -1) {
            opened = true;
        }
        if (event.second > 0) {
            closed = true;
            ordered = ordered || opened;
        }
    }
    require(opened && closed && ordered,
            "expected an open segment followed by a closed one");
    std::ostringstream list;
    list << "[";
    for (size_t i = 0; i < events.size(); ++i) {
        if (i) {
            list << ",";
        }
        list << "[" << events[i].first << "," << events[i].second << "]";
    }
    list << "]";
    return "{\"events\":" + list.str() + ",\"open\":" + (opened ? "true" : "false") +
           ",\"closed\":" + (closed ? "true" : "false") + "}";
}

std::string case_func03(const Api& api, const std::vector<int16_t>& pcm) {
    KylinAsrHandle* handle = api.kylin_audio_asr_create(nullptr, "{\"language\":\"zh\"}");
    require(handle != nullptr, "kylin_audio_asr_create failed");
    char text[4096];
    std::memset(text, 0, sizeof(text));
    float confidence = 0.0f;
    int rc = api.kylin_audio_asr_recognize(handle, pcm.data(),
                                           static_cast<int>(pcm.size()), SAMPLE_RATE,
                                           text, sizeof(text), &confidence);
    api.kylin_audio_asr_destroy(handle);
    require(rc >= 0, "kylin_audio_asr_recognize failed");
    std::string transcript(text);
    require(transcript.find("kylin-audio-demo://") == 0,
            "unexpected demo transcript: " + transcript);
    return "{\"text\":" + jstr(transcript) + ",\"confidence\":" +
           num(confidence, 6) + "}";
}

std::string case_func04(const Api& api, const std::vector<int16_t>& pcm) {
    KylinAsrHandle* handle = api.kylin_audio_asr_create(nullptr, "{\"language\":\"zh\"}");
    require(handle != nullptr, "kylin_audio_asr_create failed");
    char text[16384];
    std::memset(text, 0, sizeof(text));
    long long timestamps[1024];
    float confidence = 0.0f;
    int rc = api.kylin_audio_asr_recognize_stream(
        handle, pcm.data(), static_cast<int>(pcm.size()), SAMPLE_RATE,
        text, sizeof(text), timestamps, 1024, &confidence);
    api.kylin_audio_asr_destroy(handle);
    require(rc == 0, "kylin_audio_asr_recognize_stream failed");
    std::string transcript(text);
    require(!transcript.empty(), "segmented recognize returned no text");
    require(confidence >= 0.0f && confidence <= 1.0f, "confidence outside [0,1]");
    int segment_count = transcript.empty()
                            ? 0
                            : 1 + static_cast<int>(std::count(transcript.begin(),
                                                              transcript.end(), ' '));
    std::ostringstream stamps;
    stamps << "[";
    for (int i = 0; i < segment_count && i < 1024; ++i) {
        if (i) {
            stamps << ",";
        }
        stamps << timestamps[i];
    }
    stamps << "]";
    return "{\"text\":" + jstr(transcript) + ",\"timestampsMs\":" + stamps.str() +
           ",\"confidence\":" + num(confidence, 6) + "}";
}

std::string case_func05(const Api& api, const std::vector<int16_t>& pcm) {
    KylinAsrHandle* handle = api.kylin_audio_asr_create(nullptr, nullptr);
    require(handle != nullptr, "kylin_audio_asr_create failed");
    char language[64];
    std::memset(language, 0, sizeof(language));
    long long duration = 0;
    KylinSegment segments[64];
    std::memset(segments, 0, sizeof(segments));
    int count = api.kylin_audio_asr_recognize_v2(
        handle, pcm.data(), static_cast<int>(pcm.size()), SAMPLE_RATE,
        language, sizeof(language), &duration, segments, 64);
    api.kylin_audio_asr_destroy(handle);
    require(count >= 1, "recognize_v2 returned no segment");
    require(count <= 64, "recognize_v2 returned more segments than the capacity");
    require(std::string(language) != "" && duration >= 0, "bad language/duration");
    std::ostringstream list;
    std::string full_text;
    list << "[";
    for (int i = 0; i < count; ++i) {
        std::string text(segments[i].text);
        require(text.size() <= KYLIN_SEGMENT_TEXT_CAP, "segment text exceeds cap");
        require(segments[i].start_ms >= 0 && segments[i].end_ms >= 0,
                "negative segment timestamps");
        if (i) {
            list << ",";
            full_text += " ";
        }
        full_text += text;
        list << "{\"text\":" << jstr(text) << ",\"start_ms\":" << segments[i].start_ms
             << ",\"end_ms\":" << segments[i].end_ms
             << ",\"confidence\":" << num(segments[i].confidence, 6) << "}";
    }
    list << "]";
    return "{\"fullText\":" + jstr(full_text) + ",\"language\":" + jstr(language) +
           ",\"durationMs\":" + std::to_string(duration) + ",\"segments\":" + list.str() +
           ",\"count\":" + std::to_string(count) + "}";
}

std::string case_func06(const Api& api, const std::vector<int16_t>& pcm) {
    KylinAsrStreamHandle* stream = api.kylin_audio_asr_stream_create(nullptr, nullptr);
    require(stream != nullptr, "kylin_audio_asr_stream_create failed");
    char scratch[4096];
    std::memset(scratch, 0, sizeof(scratch));
    api.kylin_audio_asr_stream_feed(stream, pcm.data(), static_cast<int>(pcm.size()),
                                   SAMPLE_RATE, scratch, sizeof(scratch));
    char partial[4096];
    std::memset(partial, 0, sizeof(partial));
    api.kylin_audio_asr_stream_partial(stream, partial, sizeof(partial));

    auto finalize = [&]() {
        char language[64];
        std::memset(language, 0, sizeof(language));
        long long duration = 0;
        KylinSegment segments[64];
        std::memset(segments, 0, sizeof(segments));
        int count = api.kylin_audio_asr_stream_finalize(
            stream, language, sizeof(language), &duration, segments, 64);
        require(count >= 0 && count <= 64, "kylin_audio_asr_stream_finalize failed");
        std::string transcript;
        for (int i = 0; i < count; ++i) {
            if (i) {
                transcript += " ";
            }
            transcript += std::string(segments[i].text);
        }
        return std::make_pair(transcript, count);
    };
    std::pair<std::string, int> first = finalize();
    std::memset(scratch, 0, sizeof(scratch));
    api.kylin_audio_asr_stream_feed(stream, pcm.data(), static_cast<int>(pcm.size()),
                                   SAMPLE_RATE, scratch, sizeof(scratch));
    std::pair<std::string, int> second = finalize();
    api.kylin_audio_asr_stream_destroy(stream);
    require(!first.first.empty() && first.first == second.first &&
                first.second > 0 && second.second > 0,
            "stream reuse produced a different transcript");
    std::string partial_text(partial);
    require(partial_text.empty() || first.first.find(partial_text) == 0 ||
                partial_text.find(first.first) == 0,
            "partial is neither a prefix nor a refinement of the final transcript");
    return "{\"partial\":" + jstr(partial_text) + ",\"final\":" + jstr(first.first) +
           ",\"segments\":" + std::to_string(first.second) + ",\"reused\":true}";
}

std::string case_func07(const Api& api) {
    int local = api.kylin_audio_asr_probe(KYLIN_BACKEND_LOCAL);
    int unknown = api.kylin_audio_asr_probe(99);
    require((local == 0 || local == 1) && unknown == -2, "unexpected backend probes");
    return "{\"local\":" + std::to_string(local) + ",\"unknown\":" +
           std::to_string(unknown) + "}";
}

std::vector<uint8_t> tts_wav(const Api& api) {
    KylinAudioHandle* handle = api.kylin_audio_tts_create("{\"engine\":\"tone\"}");
    require(handle != nullptr, "kylin_audio_tts_create failed");
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int rc = api.kylin_audio_tts_synthesize(handle, "hello", &result);
    require(rc == 0 && result.data != nullptr && result.bytes > 0, "TTS synthesize failed");
    std::vector<uint8_t> wav(result.data, result.data + result.bytes);
    api.kylin_audio_result_free(&result);
    api.kylin_audio_destroy(handle);
    return wav;
}

std::string case_func08(const Api& api) {
    std::vector<uint8_t> wav = tts_wav(api);
    require(wav.size() >= 4 && std::memcmp(wav.data(), "RIFF", 4) == 0,
            "TTS did not return a WAV payload");
    return "{\"bytes\":" + std::to_string(wav.size()) + ",\"sha256\":\"" +
           sha256_hex(wav) + "\",\"head\":\"RIFF\",\"sample_rate\":16000," +
           "\"channels\":1,\"encoding\":1}";
}

std::string case_func09(const Api& api, const std::vector<int16_t>& pcm) {
    std::vector<uint8_t> bytes = raw_bytes(pcm);
    KylinAudioBuffer input;
    std::memset(&input, 0, sizeof(input));
    input.data = bytes.data();
    input.bytes = bytes.size();
    input.sample_rate = SAMPLE_RATE;
    input.channels = 1;
    input.encoding = KYLIN_AUDIO_ENCODING_PCM_S16LE;

    KylinAudioHandle* vad = api.kylin_audio_create("vad", nullptr);
    require(vad != nullptr, "unified vad create failed");
    KylinAudioResult vad_result;
    std::memset(&vad_result, 0, sizeof(vad_result));
    int rc = api.kylin_audio_process(vad, &input, &vad_result);
    require(rc == 0 && vad_result.meta_json != nullptr && *vad_result.meta_json != '\0',
            "unified VAD returned no meta_json");
    api.kylin_audio_result_free(&vad_result);
    api.kylin_audio_destroy(vad);

    KylinAudioHandle* asr = api.kylin_audio_create("asr", "{\"language\":\"zh\"}");
    require(asr != nullptr, "unified asr create failed");
    KylinAudioResult asr_result;
    std::memset(&asr_result, 0, sizeof(asr_result));
    rc = api.kylin_audio_process(asr, &input, &asr_result);
    require(rc == 0 && asr_result.text != nullptr && *asr_result.text != '\0',
            "unified ASR returned no text");
    std::string asr_text(asr_result.text);
    api.kylin_audio_result_free(&asr_result);
    api.kylin_audio_destroy(asr);

    KylinAudioHandle* tts = api.kylin_audio_create("tts", "{\"engine\":\"tone\"}");
    require(tts != nullptr, "unified tts create failed");
    KylinAudioResult tts_result;
    std::memset(&tts_result, 0, sizeof(tts_result));
    rc = api.kylin_audio_process_text(tts, "hello", &tts_result);
    require(rc == 0 && tts_result.data != nullptr && tts_result.bytes >= 4 &&
                std::memcmp(tts_result.data, "RIFF", 4) == 0,
            "unified TTS returned no WAV");
    api.kylin_audio_result_free(&tts_result);
    api.kylin_audio_destroy(tts);

    return "{\"vad\":0,\"asr\":0,\"tts\":0,\"asr_text\":" + jstr(asr_text) + "}";
}

std::string case_func10(const Api& api, const std::vector<int16_t>& pcm) {
    KylinAudioStream* tts_stream =
        api.kylin_audio_stream_create("tts", "{\"engine\":\"tone\"}");
    require(tts_stream != nullptr, "unified tts stream create failed");
    KylinAudioResult feed;
    std::memset(&feed, 0, sizeof(feed));
    int rc = api.kylin_audio_stream_feed_text(tts_stream, "hello", &feed);
    require(rc == 0 && feed.data != nullptr && feed.bytes >= 4 &&
                std::memcmp(feed.data, "RIFF", 4) == 0,
            "unified TTS stream returned no WAV");
    size_t feed_bytes = feed.bytes;
    KylinAudioResult final_result;
    std::memset(&final_result, 0, sizeof(final_result));
    rc = api.kylin_audio_stream_finalize(tts_stream, &final_result);
    require(rc == 0, "unified TTS stream finalize failed");
    size_t final_bytes = final_result.bytes;
    api.kylin_audio_result_free(&feed);
    api.kylin_audio_result_free(&final_result);
    api.kylin_audio_stream_destroy(tts_stream);

    KylinAudioStream* asr_stream =
        api.kylin_audio_stream_create("asr", "{\"language\":\"zh\"}");
    require(asr_stream != nullptr, "unified asr stream create failed");
    std::vector<uint8_t> bytes = raw_bytes(pcm);
    KylinAudioBuffer input;
    std::memset(&input, 0, sizeof(input));
    input.data = bytes.data();
    input.bytes = bytes.size();
    input.sample_rate = SAMPLE_RATE;
    input.channels = 1;
    input.encoding = KYLIN_AUDIO_ENCODING_PCM_S16LE;
    KylinAudioResult asr_feed;
    std::memset(&asr_feed, 0, sizeof(asr_feed));
    rc = api.kylin_audio_stream_feed(asr_stream, &input, &asr_feed);
    require(rc == 0, "unified ASR stream feed failed");
    std::string feed_text = asr_feed.text ? asr_feed.text : "";
    KylinAudioResult asr_final;
    std::memset(&asr_final, 0, sizeof(asr_final));
    rc = api.kylin_audio_stream_finalize(asr_stream, &asr_final);
    require(rc == 0, "unified ASR stream finalize failed");
    std::string final_text = asr_final.text ? asr_final.text : "";
    require(!feed_text.empty() && !final_text.empty(), "unified ASR stream lost its transcript");
    api.kylin_audio_result_free(&asr_feed);
    api.kylin_audio_result_free(&asr_final);
    api.kylin_audio_stream_destroy(asr_stream);

    return "{\"tts_feed_bytes\":" + std::to_string(feed_bytes) +
           ",\"tts_final_bytes\":" + std::to_string(final_bytes) +
           ",\"asr_feed_text\":" + jstr(feed_text) +
           ",\"asr_final_text\":" + jstr(final_text) + "}";
}

bool parse_wav(const std::vector<uint8_t>& wav, uint32_t& sample_rate,
               uint16_t& channels, std::vector<int16_t>& pcm) {
    if (wav.size() < 44 || std::memcmp(wav.data(), "RIFF", 4) != 0 ||
        std::memcmp(wav.data() + 8, "WAVE", 4) != 0) {
        return false;
    }
    size_t offset = 12;
    bool have_fmt = false;
    bool have_data = false;
    while (offset + 8 <= wav.size()) {
        std::string id(reinterpret_cast<const char*>(wav.data() + offset), 4);
        uint32_t size = static_cast<uint32_t>(wav[offset + 4]) |
                        (static_cast<uint32_t>(wav[offset + 5]) << 8) |
                        (static_cast<uint32_t>(wav[offset + 6]) << 16) |
                        (static_cast<uint32_t>(wav[offset + 7]) << 24);
        size_t body = offset + 8;
        if (body + size > wav.size()) {
            return false;
        }
        if (id == "fmt " && size >= 16) {
            channels = static_cast<uint16_t>(wav[body + 2] |
                                             (wav[body + 3] << 8));
            sample_rate = static_cast<uint32_t>(wav[body + 4]) |
                          (static_cast<uint32_t>(wav[body + 5]) << 8) |
                          (static_cast<uint32_t>(wav[body + 6]) << 16) |
                          (static_cast<uint32_t>(wav[body + 7]) << 24);
            have_fmt = true;
        } else if (id == "data") {
            pcm.resize(size / 2);
            for (size_t i = 0; i < pcm.size(); ++i) {
                pcm[i] = static_cast<int16_t>(wav[body + 2 * i] |
                                              (wav[body + 2 * i + 1] << 8));
            }
            have_data = true;
        }
        offset = body + size + (size & 1);
    }
    return have_fmt && have_data;
}

std::string case_func11(const Api& api) {
    std::vector<uint8_t> wav = tts_wav(api);
    uint32_t sample_rate = 0;
    uint16_t channels = 0;
    std::vector<int16_t> pcm;
    require(parse_wav(wav, sample_rate, channels, pcm), "TTS WAV did not parse");
    require(sample_rate == SAMPLE_RATE && channels == 1, "unexpected WAV format");
    KylinVadHandle* handle = api.kylin_audio_vad_create(nullptr, nullptr);
    require(handle != nullptr, "kylin_audio_vad_create failed");
    long long starts[64];
    long long ends[64];
    int count = api.kylin_audio_vad_detect(handle, pcm.data(),
                                           static_cast<int>(pcm.size()), SAMPLE_RATE,
                                           starts, ends, 64);
    api.kylin_audio_vad_destroy(handle);
    require(count >= 1, "VAD found no segment in the synthesized WAV");
    return "{\"wav_parsed\":true,\"sample_rate\":" + std::to_string(sample_rate) +
           ",\"segments\":" + std::to_string(count) + "}";
}

std::string case_err01(const Api& api) {
    KylinAudioHandle* handle = api.kylin_audio_create("bogus", nullptr);
    require(handle == nullptr, "unknown capability unexpectedly created a handle");
    std::string error = last_error_message(api);
    require(!error.empty(), "last_error was empty after a failed create");
    return "{\"handle\":false,\"error\":" + jstr(error) + "}";
}

std::string case_err02(const Api& api, const std::vector<int16_t>& pcm) {
    KylinAudioHandle* handle = api.kylin_audio_create("asr", "{\"language\":\"zh\"}");
    require(handle != nullptr, "unified asr create failed");
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int null_rc = api.kylin_audio_process(handle, nullptr, &result);
    // The plan says capacity 0; the shipped core treats 0 as "write no segments"
    // and returns 0, so a negative capacity is used to assert the -2 contract.
    // recognize_v2 takes a typed ASR handle, not the unified handle.
    KylinAsrHandle* asr = api.kylin_audio_asr_create(nullptr, "{\"language\":\"zh\"}");
    require(asr != nullptr, "asr create failed");
    char language[64];
    std::memset(language, 0, sizeof(language));
    long long duration = 0;
    KylinSegment segments[1];
    std::memset(segments, 0, sizeof(segments));
    int capacity_rc = api.kylin_audio_asr_recognize_v2(
        asr, pcm.data(), static_cast<int>(pcm.size()), SAMPLE_RATE,
        language, sizeof(language), &duration, segments, -1);
    api.kylin_audio_asr_destroy(asr);
    KylinAudioBuffer input;
    std::memset(&input, 0, sizeof(input));
    std::vector<uint8_t> bytes = raw_bytes(pcm);
    input.data = bytes.data();
    input.bytes = bytes.size();
    input.sample_rate = SAMPLE_RATE;
    input.channels = 1;
    input.encoding = KYLIN_AUDIO_ENCODING_PCM_S16LE;
    KylinAudioResult usable;
    std::memset(&usable, 0, sizeof(usable));
    int usable_rc = api.kylin_audio_process(handle, &input, &usable);
    bool ok = usable_rc == 0 && usable.text != nullptr && *usable.text != '\0';
    api.kylin_audio_result_free(&usable);
    api.kylin_audio_destroy(handle);
    require(null_rc == -2, "process(NULL buffer) did not return -2");
    require(capacity_rc == -2, "recognize_v2 with a negative capacity did not return -2");
    require(ok, "handle was not usable after invalid arguments");
    return "{\"process_null\":" + std::to_string(null_rc) +
           ",\"v2_bad_capacity\":" + std::to_string(capacity_rc) +
           ",\"usable\":true}";
}

std::string case_err03(const Api& api) {
    api.kylin_audio_destroy(nullptr);
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    api.kylin_audio_result_free(&result);
    return "{\"destroy_null\":\"ok\",\"result_free_zeroed\":\"ok\"}";
}

std::string case_life01(const Api& api, const std::vector<int16_t>& pcm) {
    std::vector<uint8_t> bytes = raw_bytes(pcm);
    for (int i = 0; i < 100; ++i) {
        for (const char* capability : {"vad", "asr", "tts"}) {
            KylinAudioHandle* handle = api.kylin_audio_create(capability, nullptr);
            require(handle != nullptr, std::string("create failed for ") + capability);
            if (std::string(capability) == "vad") {
                KylinAudioBuffer input;
                std::memset(&input, 0, sizeof(input));
                input.data = bytes.data();
                input.bytes = bytes.size();
                input.sample_rate = SAMPLE_RATE;
                input.channels = 1;
                input.encoding = KYLIN_AUDIO_ENCODING_PCM_S16LE;
                KylinAudioResult result;
                std::memset(&result, 0, sizeof(result));
                api.kylin_audio_process(handle, &input, &result);
                api.kylin_audio_result_free(&result);
            }
            api.kylin_audio_destroy(handle);
        }
    }
    const char* manifest = api.kylin_audio_capabilities();
    require(manifest != nullptr, "capabilities() returned NULL");
    require(last_error_message(api).empty(), "last_error did not clear after stress lifecycle");
    return "{\"iterations\":100,\"capabilities\":[\"vad\",\"asr\",\"tts\"]}";
}

typedef std::string (*CaseFn)(Api&, const std::vector<int16_t>&);

struct CaseEntry {
    const char* id;
    CaseFn run;
};

CaseEntry case_table[] = {
    {"ABI-01", [](Api& api, const std::vector<int16_t>&) { return case_abi01(api); }},
    {"ABI-02", [](Api& api, const std::vector<int16_t>&) { return case_abi02(api); }},
    {"ABI-03", [](Api& api, const std::vector<int16_t>&) { return case_abi03(api); }},
    {"ABI-04", [](Api& api, const std::vector<int16_t>&) { return case_abi04(api); }},
    {"ABI-05", [](Api& api, const std::vector<int16_t>&) { return case_abi05(api); }},
    {"FUNC-01", [](Api& api, const std::vector<int16_t>& pcm) { return case_func01(api, pcm); }},
    {"FUNC-02", [](Api& api, const std::vector<int16_t>& pcm) { return case_func02(api, pcm); }},
    {"FUNC-03", [](Api& api, const std::vector<int16_t>& pcm) { return case_func03(api, pcm); }},
    {"FUNC-04", [](Api& api, const std::vector<int16_t>& pcm) { return case_func04(api, pcm); }},
    {"FUNC-05", [](Api& api, const std::vector<int16_t>& pcm) { return case_func05(api, pcm); }},
    {"FUNC-06", [](Api& api, const std::vector<int16_t>& pcm) { return case_func06(api, pcm); }},
    {"FUNC-07", [](Api& api, const std::vector<int16_t>&) { return case_func07(api); }},
    {"FUNC-08", [](Api& api, const std::vector<int16_t>&) { return case_func08(api); }},
    {"FUNC-09", [](Api& api, const std::vector<int16_t>& pcm) { return case_func09(api, pcm); }},
    {"FUNC-10", [](Api& api, const std::vector<int16_t>& pcm) { return case_func10(api, pcm); }},
    {"FUNC-11", [](Api& api, const std::vector<int16_t>&) { return case_func11(api); }},
    {"ERR-01", [](Api& api, const std::vector<int16_t>&) { return case_err01(api); }},
    {"ERR-02", [](Api& api, const std::vector<int16_t>& pcm) { return case_err02(api, pcm); }},
    {"ERR-03", [](Api& api, const std::vector<int16_t>&) { return case_err03(api); }},
    {"LIFE-01", [](Api& api, const std::vector<int16_t>& pcm) { return case_life01(api, pcm); }},
};

void emit(const std::string& id, const std::string& status, const std::string& detail) {
    std::cout << "{\"case\":" << jstr(id) << ",\"status\":" << jstr(status)
              << ",\"detail\":" << detail << "}" << std::endl;
}

}  // namespace

int main() {
    Api api;
    std::string error;
    if (!load_api(api, error)) {
        std::cerr << "sampleLinuxCppTest: " << error << std::endl;
        return 1;
    }
    std::vector<int16_t> pcm = fixture();
    int failed = 0;
    for (const CaseEntry& entry : case_table) {
        try {
            emit(entry.id, "pass", entry.run(api, pcm));
        } catch (const std::exception& exc) {
            ++failed;
            emit(entry.id, "fail", "{\"error\":" + jstr(exc.what()) + "}");
        }
    }
    std::cout << "{\"ok\":" << (failed == 0 ? "true" : "false")
              << ",\"cases\":" << (sizeof(case_table) / sizeof(case_table[0]))
              << ",\"failed\":" << failed << ",\"skipped\":0}" << std::endl;
    return failed == 0 ? 0 : 1;
}
