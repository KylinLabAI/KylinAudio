// sampleOhosArkTsTest — NAPI glue for the OHOS ArkTS E2E sample.
//
// ArkTS cannot call a C ABI directly: every native call needs a NAPI module, so a
// consumer of this SDK writes the same kind of thin forwarding layer that ships in
// `wrappers/arkts/native`. This file is that layer for the E2E sample — it forwards
// to `libkylin_audio.so` and does no recognition work of its own
// (kylin-sdk-architecture §4). It exists here (not in the wrapper) because the
// wrapper's shipped surface is the ASR convenience pair, while the E2E case set
// (sdk-wrapper-e2e-plan.md §5.2) exercises the whole C ABI.
//
// Every function is a one-to-one marshal of one C symbol: pointer out-params become
// JS arrays/objects, and the return code is preserved verbatim so the ArkTS side can
// assert on it.

#include <napi/native_api.h>

#include <dlfcn.h>

#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include "kylin_audio.h"

namespace {

// The C ABI surface the sample asserts on (ABI-04). Kept in one place so the
// on-device dlsym probe and the ArkTS catalogue cannot drift.
const char* const kSymbols[] = {
    "kylin_audio_capabilities",
    "kylin_audio_probe",
    "kylin_audio_create",
    "kylin_audio_destroy",
    "kylin_audio_process",
    "kylin_audio_process_text",
    "kylin_audio_result_free",
    "kylin_audio_stream_create",
    "kylin_audio_stream_destroy",
    "kylin_audio_stream_feed",
    "kylin_audio_stream_feed_text",
    "kylin_audio_stream_finalize",
    "kylin_audio_tts_create",
    "kylin_audio_tts_synthesize",
    "kylin_audio_vad_create",
    "kylin_audio_vad_destroy",
    "kylin_audio_vad_detect",
    "kylin_audio_vad_stream_create",
    "kylin_audio_vad_stream_destroy",
    "kylin_audio_vad_stream_feed",
    "kylin_audio_asr_create",
    "kylin_audio_asr_destroy",
    "kylin_audio_asr_recognize",
    "kylin_audio_asr_recognize_stream",
    "kylin_audio_asr_probe",
    "kylin_audio_asr_recognize_v2",
    "kylin_audio_asr_stream_create",
    "kylin_audio_asr_stream_destroy",
    "kylin_audio_asr_stream_feed",
    "kylin_audio_asr_stream_partial",
    "kylin_audio_asr_stream_finalize",
    "kylin_last_error",
};

// ------------------------------- small helpers -------------------------------

napi_value MakeString(napi_env env, const char* text) {
    napi_value value;
    napi_create_string_utf8(env, text == nullptr ? "" : text, NAPI_AUTO_LENGTH, &value);
    return value;
}

napi_value MakeInt(napi_env env, int32_t number) {
    napi_value value;
    napi_create_int32(env, number, &value);
    return value;
}

napi_value MakeDouble(napi_env env, double number) {
    napi_value value;
    napi_create_double(env, number, &value);
    return value;
}

napi_value MakeBigInt(napi_env env, uint64_t number) {
    napi_value value;
    napi_create_bigint_uint64(env, number, &value);
    return value;
}

napi_value MakeBool(napi_env env, bool flag) {
    napi_value value;
    napi_get_boolean(env, flag, &value);
    return value;
}

void SetProp(napi_env env, napi_value object, const char* name, napi_value value) {
    napi_set_named_property(env, object, name, value);
}

napi_value Throw(napi_env env, const char* message) {
    napi_throw_error(env, nullptr, message);
    return nullptr;
}

bool GetString(napi_env env, napi_value value, std::string* out) {
    out->clear();
    if (value == nullptr) {
        return true;
    }
    napi_valuetype type;
    if (napi_typeof(env, value, &type) != napi_ok || type != napi_string) {
        return true;  // undefined / null / non-string => empty C string
    }
    size_t length = 0;
    if (napi_get_value_string_utf8(env, value, nullptr, 0,
                                   &length) != napi_ok) {
        return false;
    }
    std::vector<char> buffer(length + 1, '\0');
    if (length > 0) {
        napi_get_value_string_utf8(env, value, buffer.data(), buffer.size(), &length);
    }
    out->assign(buffer.data(), length);
    return true;
}

bool GetHandle(napi_env env, napi_value value, void** out) {
    uint64_t raw = 0;
    bool lossless = false;
    if (napi_get_value_bigint_uint64(env, value, &raw, &lossless) != napi_ok) {
        return false;
    }
    *out = reinterpret_cast<void*>(raw);
    return true;
}

bool GetPcm(napi_env env, napi_value value, const int16_t** data, size_t* count) {
    napi_typedarray_type type;
    size_t length = 0;
    void* raw = nullptr;
    napi_value buffer;
    size_t offset = 0;
    if (napi_get_typedarray_info(env, value, &type, &length, &raw, &buffer,
                                 &offset) != napi_ok) {
        return false;
    }
    if (type != napi_int16_array || raw == nullptr) {
        return false;
    }
    *data = static_cast<const int16_t*>(raw);
    *count = length;
    return true;
}

int32_t GetInt(napi_env env, napi_value value, int32_t fallback) {
    if (value == nullptr) {
        return fallback;
    }
    int32_t number = fallback;
    if (napi_get_value_int32(env, value, &number) != napi_ok) {
        return fallback;
    }
    return number;
}

napi_value MakeSegmentArray(napi_env env, const KylinSegment* segments, int count) {
    napi_value array;
    napi_create_array_with_length(env, static_cast<size_t>(count < 0 ? 0 : count), &array);
    for (int i = 0; i < count; ++i) {
        napi_value item;
        napi_create_object(env, &item);
        SetProp(env, item, "text", MakeString(env, segments[i].text));
        SetProp(env, item, "start_ms", MakeDouble(env, static_cast<double>(segments[i].start_ms)));
        SetProp(env, item, "end_ms", MakeDouble(env, static_cast<double>(segments[i].end_ms)));
        SetProp(env, item, "confidence", MakeDouble(env, segments[i].confidence));
        napi_set_element(env, array, static_cast<uint32_t>(i), item);
    }
    return array;
}

// Copies one `KylinAudioResult` into a JS object and releases the native one.
// The copy is what makes the ownership model explicit on the ArkTS side: the
// sample never holds a core pointer after a call returns.
napi_value MakeResult(napi_env env, napi_value rc_value, KylinAudioResult* result) {
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", rc_value);
    SetProp(env, object, "text", MakeString(env, result->text));
    SetProp(env, object, "metaJson", MakeString(env, result->meta_json));
    SetProp(env, object, "sampleRate", MakeDouble(env, result->sample_rate));
    SetProp(env, object, "channels", MakeInt(env, result->channels));
    SetProp(env, object, "encoding", MakeDouble(env, result->encoding));
    SetProp(env, object, "bytes", MakeDouble(env, static_cast<double>(result->bytes)));

    napi_value data;
    void* target = nullptr;
    if (result->bytes > 0 && result->data != nullptr) {
        napi_create_arraybuffer(env, result->bytes, &target, &data);
        if (target != nullptr) {
            std::memcpy(target, result->data, result->bytes);
        }
        napi_value array;
        napi_create_typedarray(env, napi_uint8_array, result->bytes, data, 0, &array);
        SetProp(env, object, "data", array);
    } else {
        napi_value empty;
        napi_create_arraybuffer(env, 0, &target, &empty);
        napi_value array;
        napi_create_typedarray(env, napi_uint8_array, 0, empty, 0, &array);
        SetProp(env, object, "data", array);
    }
    kylin_audio_result_free(result);
    return object;
}

napi_value ResultFromCall(napi_env env, int rc) {
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    return MakeResult(env, MakeInt(env, rc), &result);
}

// ------------------------------- digest -------------------------------
//
// SHA-256 (FIPS 180-4) so FUNC-08 can report the synthesized payload digest in
// the same shape as the other cells. The platform crypto kits are asynchronous,
// which would turn the case runner into a promise chain for a test-only value.

const uint32_t kSha256Round[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u,
    0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
    0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u, 0xe49b69c1u, 0xefbe4786u,
    0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
    0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
    0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u, 0xa2bfe8a1u, 0xa81a664bu,
    0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au,
    0x5b9cca4fu, 0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
};

uint32_t RotateRight(uint32_t value, int bits) {
    return (value >> bits) | (value << (32 - bits));
}

void Sha256Block(uint32_t state[8], const uint8_t block[64]) {
    uint32_t words[64];
    for (int i = 0; i < 16; ++i) {
        words[i] = (static_cast<uint32_t>(block[i * 4]) << 24) |
                   (static_cast<uint32_t>(block[i * 4 + 1]) << 16) |
                   (static_cast<uint32_t>(block[i * 4 + 2]) << 8) |
                   static_cast<uint32_t>(block[i * 4 + 3]);
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = RotateRight(words[i - 15], 7) ^ RotateRight(words[i - 15], 18) ^
                      (words[i - 15] >> 3);
        uint32_t s1 = RotateRight(words[i - 2], 17) ^ RotateRight(words[i - 2], 19) ^
                      (words[i - 2] >> 10);
        words[i] = words[i - 16] + s0 + words[i - 7] + s1;
    }
    uint32_t a = state[0], b = state[1], c = state[2], d = state[3];
    uint32_t e = state[4], f = state[5], g = state[6], h = state[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t s1 = RotateRight(e, 6) ^ RotateRight(e, 11) ^ RotateRight(e, 25);
        uint32_t choice = (e & f) ^ (~e & g);
        uint32_t temp1 = h + s1 + choice + kSha256Round[i] + words[i];
        uint32_t s0 = RotateRight(a, 2) ^ RotateRight(a, 13) ^ RotateRight(a, 22);
        uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
        uint32_t temp2 = s0 + majority;
        h = g;
        g = f;
        f = e;
        e = d + temp1;
        d = c;
        c = b;
        b = a;
        a = temp1 + temp2;
    }
    state[0] += a;
    state[1] += b;
    state[2] += c;
    state[3] += d;
    state[4] += e;
    state[5] += f;
    state[6] += g;
    state[7] += h;
}

std::string Sha256Hex(const uint8_t* data, size_t length) {
    uint32_t state[8] = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
                         0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
    size_t full = length / 64;
    for (size_t i = 0; i < full; ++i) {
        Sha256Block(state, data + i * 64);
    }
    uint8_t tail[128];
    std::memset(tail, 0, sizeof(tail));
    size_t remainder = length - full * 64;
    if (remainder > 0) {
        std::memcpy(tail, data + full * 64, remainder);
    }
    tail[remainder] = 0x80;
    size_t padded = remainder < 56 ? 64 : 128;
    uint64_t bits = static_cast<uint64_t>(length) * 8;
    for (int i = 0; i < 8; ++i) {
        tail[padded - 1 - i] = static_cast<uint8_t>((bits >> (8 * i)) & 0xffu);
    }
    Sha256Block(state, tail);
    if (padded == 128) {
        Sha256Block(state, tail + 64);
    }
    static const char* kHex = "0123456789abcdef";
    std::string out;
    out.reserve(64);
    for (uint32_t word : state) {
        for (int shift = 28; shift >= 0; shift -= 4) {
            out.push_back(kHex[(word >> shift) & 0x0fu]);
        }
    }
    return out;
}

napi_value Sha256(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    napi_typedarray_type type;
    size_t length = 0;
    void* data = nullptr;
    napi_value buffer;
    size_t offset = 0;
    if (argc < 1 || napi_get_typedarray_info(env, argv[0], &type, &length, &data,
                                             &buffer, &offset) != napi_ok ||
        type != napi_uint8_array || data == nullptr) {
        return Throw(env, "sha256(bytes): bytes must be a Uint8Array");
    }
    return MakeString(env,
                      Sha256Hex(static_cast<const uint8_t*>(data), length).c_str());
}

// ------------------------------- ABI cases -------------------------------

napi_value Capabilities(napi_env env, napi_callback_info /*info*/) {
    return MakeString(env, kylin_audio_capabilities());
}

napi_value Probe(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string capability;
    GetString(env, argc > 0 ? argv[0] : nullptr, &capability);
    return MakeInt(env, kylin_audio_probe(capability.c_str()));
}

napi_value LastError(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);

    napi_typedarray_type type;
    size_t length = 0;
    void* data = nullptr;
    napi_value buffer;
    size_t offset = 0;
    if (argc < 1 ||
        napi_get_typedarray_info(env, argv[0], &type, &length, &data, &buffer,
                                 &offset) != napi_ok ||
        type != napi_uint8_array || data == nullptr) {
        return Throw(env, "lastError(buffer, capacity): buffer must be a Uint8Array");
    }
    int32_t capacity = GetInt(env, argc > 1 ? argv[1] : nullptr,
                              static_cast<int32_t>(length));
    if (capacity <= 0 || static_cast<size_t>(capacity) > length) {
        capacity = static_cast<int32_t>(length);
    }
    return MakeInt(env, kylin_last_error(static_cast<char*>(data), capacity));
}

// Raw symbol resolution on the device (ABI-04): `dlopen` the core and `dlsym`
// every declared export. A link-time check would not catch a symbol the app
// never references, so the probe is done at runtime.
napi_value ProbeSymbols(napi_env env, napi_callback_info /*info*/) {
    void* library = dlopen("libkylin_audio.so", RTLD_NOW);
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "declared",
            MakeInt(env, static_cast<int32_t>(sizeof(kSymbols) / sizeof(kSymbols[0]))));
    if (library == nullptr) {
        SetProp(env, object, "loaded", MakeBool(env, false));
        SetProp(env, object, "resolved", MakeInt(env, 0));
        SetProp(env, object, "missing", MakeString(env, kSymbols[0]));
        return object;
    }
    std::string missing;
    int resolved = 0;
    for (const char* symbol : kSymbols) {
        void* address = dlsym(library, symbol);
        if (address == nullptr) {
            if (!missing.empty()) {
                missing.append(",");
            }
            missing.append(symbol);
        } else {
            ++resolved;
        }
    }
    SetProp(env, object, "loaded", MakeBool(env, true));
    SetProp(env, object, "resolved", MakeInt(env, resolved));
    SetProp(env, object, "missing", MakeString(env, missing.c_str()));
    dlclose(library);
    return object;
}

// ------------------------------- unified handle -------------------------------

napi_value Create(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string capability;
    std::string config;
    GetString(env, argc > 0 ? argv[0] : nullptr, &capability);
    GetString(env, argc > 1 ? argv[1] : nullptr, &config);
    void* handle = kylin_audio_create(capability.c_str(),
                                      config.empty() ? nullptr : config.c_str());
    return MakeBigInt(env, reinterpret_cast<uint64_t>(handle));
}

napi_value Destroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc > 0 && !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "destroy(handle) requires a bigint handle");
    }
    kylin_audio_destroy(reinterpret_cast<KylinAudioHandle*>(handle));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value Process(napi_env env, napi_callback_info info) {
    size_t argc = 3;
    napi_value argv[3] = {nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "process(handle, pcm, sampleRate): handle must be a bigint");
    }
    if (argc > 1 && argv[1] != nullptr) {
        napi_valuetype type;
        napi_typeof(env, argv[1], &type);
        if (type == napi_object) {
            const int16_t* pcm = nullptr;
            size_t count = 0;
            if (!GetPcm(env, argv[1], &pcm, &count)) {
                return Throw(env, "process: pcm must be an Int16Array");
            }
            KylinAudioBuffer input;
            input.data = reinterpret_cast<const uint8_t*>(pcm);
            input.bytes = count * sizeof(int16_t);
            input.sample_rate = static_cast<uint32_t>(GetInt(env, argc > 2 ? argv[2] : nullptr, 16000));
            input.channels = 1;
            input.encoding = 0;
            KylinAudioResult result;
            std::memset(&result, 0, sizeof(result));
            int rc = kylin_audio_process(reinterpret_cast<KylinAudioHandle*>(handle),
                                         &input, &result);
            return MakeResult(env, MakeInt(env, rc), &result);
        }
    }
    // Explicit NULL buffer: the C ABI answers -2, which ERR-02 asserts on.
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int rc = kylin_audio_process(reinterpret_cast<KylinAudioHandle*>(handle), nullptr,
                                 &result);
    return MakeResult(env, MakeInt(env, rc), &result);
}

napi_value ProcessText(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "processText(handle, text): handle must be a bigint");
    }
    std::string text;
    GetString(env, argc > 1 ? argv[1] : nullptr, &text);
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int rc = kylin_audio_process_text(reinterpret_cast<KylinAudioHandle*>(handle),
                                      text.c_str(), &result);
    return MakeResult(env, MakeInt(env, rc), &result);
}

napi_value ResultFreeZeroed(napi_env env, napi_callback_info /*info*/) {
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    kylin_audio_result_free(&result);
    return MakeInt(env, 0);
}

// ------------------------------- unified stream -------------------------------

napi_value StreamCreate(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string capability;
    std::string config;
    GetString(env, argc > 0 ? argv[0] : nullptr, &capability);
    GetString(env, argc > 1 ? argv[1] : nullptr, &config);
    void* stream = kylin_audio_stream_create(capability.c_str(),
                                             config.empty() ? nullptr : config.c_str());
    return MakeBigInt(env, reinterpret_cast<uint64_t>(stream));
}

napi_value StreamDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc > 0) {
        GetHandle(env, argv[0], &stream);
    }
    kylin_audio_stream_destroy(reinterpret_cast<KylinAudioStream*>(stream));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value StreamFeed(napi_env env, napi_callback_info info) {
    size_t argc = 3;
    napi_value argv[3] = {nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &stream)) {
        return Throw(env, "streamFeed(stream, pcm, sampleRate) requires a bigint stream");
    }
    const int16_t* pcm = nullptr;
    size_t count = 0;
    if (argc < 2 || !GetPcm(env, argv[1], &pcm, &count)) {
        return Throw(env, "streamFeed: pcm must be an Int16Array");
    }
    KylinAudioBuffer input;
    input.data = reinterpret_cast<const uint8_t*>(pcm);
    input.bytes = count * sizeof(int16_t);
    input.sample_rate = static_cast<uint32_t>(GetInt(env, argc > 2 ? argv[2] : nullptr, 16000));
    input.channels = 1;
    input.encoding = 0;
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int rc = kylin_audio_stream_feed(reinterpret_cast<KylinAudioStream*>(stream),
                                     &input, &result);
    return MakeResult(env, MakeInt(env, rc), &result);
}

napi_value StreamFeedText(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &stream)) {
        return Throw(env, "streamFeedText(stream, text) requires a bigint stream");
    }
    std::string text;
    GetString(env, argc > 1 ? argv[1] : nullptr, &text);
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int rc = kylin_audio_stream_feed_text(reinterpret_cast<KylinAudioStream*>(stream),
                                          text.c_str(), &result);
    return MakeResult(env, MakeInt(env, rc), &result);
}

napi_value StreamFinalize(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &stream)) {
        return Throw(env, "streamFinalize(stream) requires a bigint stream");
    }
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int rc = kylin_audio_stream_finalize(reinterpret_cast<KylinAudioStream*>(stream),
                                         &result);
    return MakeResult(env, MakeInt(env, rc), &result);
}

// ------------------------------- TTS -------------------------------

napi_value TtsCreate(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string config;
    GetString(env, argc > 0 ? argv[0] : nullptr, &config);
    void* handle = kylin_audio_tts_create(config.empty() ? nullptr : config.c_str());
    return MakeBigInt(env, reinterpret_cast<uint64_t>(handle));
}

napi_value TtsSynthesize(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "ttsSynthesize(handle, text) requires a bigint handle");
    }
    std::string text;
    GetString(env, argc > 1 ? argv[1] : nullptr, &text);
    KylinAudioResult result;
    std::memset(&result, 0, sizeof(result));
    int rc = kylin_audio_tts_synthesize(reinterpret_cast<KylinAudioHandle*>(handle),
                                        text.c_str(), &result);
    return MakeResult(env, MakeInt(env, rc), &result);
}

// ------------------------------- VAD -------------------------------

napi_value VadCreate(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string model;
    std::string config;
    GetString(env, argc > 0 ? argv[0] : nullptr, &model);
    GetString(env, argc > 1 ? argv[1] : nullptr, &config);
    void* handle = kylin_audio_vad_create(model.empty() ? nullptr : model.c_str(),
                                          config.empty() ? nullptr : config.c_str());
    return MakeBigInt(env, reinterpret_cast<uint64_t>(handle));
}

napi_value VadDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc > 0) {
        GetHandle(env, argv[0], &handle);
    }
    kylin_audio_vad_destroy(reinterpret_cast<KylinVadHandle*>(handle));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

// Packs parallel starts/ends vectors into `{rc, segments:[{start,end}]}`.
napi_value VadEvents(napi_env env, int rc, const std::vector<long long>& starts,
                     const std::vector<long long>& ends) {
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", MakeInt(env, rc < 0 ? rc : 0));
    napi_value array;
    napi_create_array_with_length(env, starts.size(), &array);
    for (size_t i = 0; i < starts.size(); ++i) {
        napi_value item;
        napi_create_object(env, &item);
        SetProp(env, item, "start", MakeDouble(env, static_cast<double>(starts[i])));
        SetProp(env, item, "end", MakeDouble(env, static_cast<double>(ends[i])));
        napi_set_element(env, array, static_cast<uint32_t>(i), item);
    }
    SetProp(env, object, "segments", array);
    SetProp(env, object, "count", MakeInt(env, static_cast<int32_t>(starts.size())));
    return object;
}

napi_value VadDetect(napi_env env, napi_callback_info info) {
    size_t argc = 4;
    napi_value argv[4] = {nullptr, nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 2 || !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "vadDetect(handle, pcm, sampleRate, maxSegments) requires a bigint handle");
    }
    const int16_t* pcm = nullptr;
    size_t count = 0;
    if (!GetPcm(env, argv[1], &pcm, &count)) {
        return Throw(env, "vadDetect: pcm must be an Int16Array");
    }
    int32_t sample_rate = GetInt(env, argc > 2 ? argv[2] : nullptr, 16000);
    int32_t max_segments = GetInt(env, argc > 3 ? argv[3] : nullptr, 64);
    if (max_segments <= 0) {
        max_segments = 64;
    }
    std::vector<long long> starts(static_cast<size_t>(max_segments), 0);
    std::vector<long long> ends(static_cast<size_t>(max_segments), 0);
    int rc = kylin_audio_vad_detect(reinterpret_cast<KylinVadHandle*>(handle), pcm,
                                    static_cast<int>(count), sample_rate, starts.data(),
                                    ends.data(), max_segments);
    if (rc < 0) {
        return VadEvents(env, rc, {}, {});
    }
    int produced = rc < max_segments ? rc : max_segments;
    starts.resize(static_cast<size_t>(produced));
    ends.resize(static_cast<size_t>(produced));
    return VadEvents(env, 0, starts, ends);
}

napi_value VadStreamCreate(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string config;
    GetString(env, argc > 0 ? argv[0] : nullptr, &config);
    void* stream = kylin_audio_vad_stream_create(config.empty() ? nullptr : config.c_str());
    return MakeBigInt(env, reinterpret_cast<uint64_t>(stream));
}

napi_value VadStreamDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc > 0) {
        GetHandle(env, argv[0], &stream);
    }
    kylin_audio_vad_stream_destroy(reinterpret_cast<KylinVadStreamHandle*>(stream));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value VadStreamFeed(napi_env env, napi_callback_info info) {
    size_t argc = 4;
    napi_value argv[4] = {nullptr, nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 2 || !GetHandle(env, argv[0], &stream)) {
        return Throw(env, "vadStreamFeed(stream, pcm, sampleRate, maxEvents) requires a bigint stream");
    }
    const int16_t* pcm = nullptr;
    size_t count = 0;
    if (!GetPcm(env, argv[1], &pcm, &count)) {
        return Throw(env, "vadStreamFeed: pcm must be an Int16Array");
    }
    int32_t sample_rate = GetInt(env, argc > 2 ? argv[2] : nullptr, 16000);
    int32_t max_events = GetInt(env, argc > 3 ? argv[3] : nullptr, 128);
    if (max_events <= 0) {
        max_events = 128;
    }
    std::vector<long long> starts(static_cast<size_t>(max_events), 0);
    std::vector<long long> ends(static_cast<size_t>(max_events), 0);
    int rc = kylin_audio_vad_stream_feed(reinterpret_cast<KylinVadStreamHandle*>(stream), pcm,
                                         static_cast<int>(count), sample_rate, starts.data(),
                                         ends.data(), max_events);
    if (rc < 0) {
        return VadEvents(env, rc, {}, {});
    }
    int produced = rc < max_events ? rc : max_events;
    starts.resize(static_cast<size_t>(produced));
    ends.resize(static_cast<size_t>(produced));
    return VadEvents(env, 0, starts, ends);
}

// ------------------------------- ASR -------------------------------

napi_value AsrCreate(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string model;
    std::string config;
    GetString(env, argc > 0 ? argv[0] : nullptr, &model);
    GetString(env, argc > 1 ? argv[1] : nullptr, &config);
    void* handle = kylin_audio_asr_create(model.empty() ? nullptr : model.c_str(),
                                          config.empty() ? nullptr : config.c_str());
    return MakeBigInt(env, reinterpret_cast<uint64_t>(handle));
}

napi_value AsrDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc > 0) {
        GetHandle(env, argv[0], &handle);
    }
    kylin_audio_asr_destroy(reinterpret_cast<KylinAudioAsrHandle*>(handle));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value AsrRecognize(napi_env env, napi_callback_info info) {
    size_t argc = 4;
    napi_value argv[4] = {nullptr, nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 2 || !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "asrRecognize(handle, pcm, sampleRate, textCapacity) requires a bigint handle");
    }
    const int16_t* pcm = nullptr;
    size_t count = 0;
    if (!GetPcm(env, argv[1], &pcm, &count)) {
        return Throw(env, "asrRecognize: pcm must be an Int16Array");
    }
    int32_t sample_rate = GetInt(env, argc > 2 ? argv[2] : nullptr, 16000);
    int32_t capacity = GetInt(env, argc > 3 ? argv[3] : nullptr, 4096);
    if (capacity <= 0) {
        capacity = 4096;
    }
    std::vector<char> text(static_cast<size_t>(capacity) + 1, '\0');
    float confidence = 0.0f;
    int rc = kylin_audio_asr_recognize(reinterpret_cast<KylinAudioAsrHandle*>(handle), pcm,
                                       static_cast<int>(count), sample_rate, text.data(),
                                       capacity, &confidence);
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", MakeInt(env, rc));
    SetProp(env, object, "text", MakeString(env, text.data()));
    SetProp(env, object, "confidence", MakeDouble(env, confidence));
    return object;
}

napi_value AsrRecognizeStream(napi_env env, napi_callback_info info) {
    size_t argc = 5;
    napi_value argv[5] = {nullptr, nullptr, nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 2 || !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "asrRecognizeStream(handle, pcm, sampleRate, textCapacity, maxSegments) requires a bigint handle");
    }
    const int16_t* pcm = nullptr;
    size_t count = 0;
    if (!GetPcm(env, argv[1], &pcm, &count)) {
        return Throw(env, "asrRecognizeStream: pcm must be an Int16Array");
    }
    int32_t sample_rate = GetInt(env, argc > 2 ? argv[2] : nullptr, 16000);
    int32_t capacity = GetInt(env, argc > 3 ? argv[3] : nullptr, 16384);
    int32_t max_segments = GetInt(env, argc > 4 ? argv[4] : nullptr, 1024);
    if (capacity <= 0) {
        capacity = 16384;
    }
    if (max_segments <= 0) {
        max_segments = 1024;
    }
    std::vector<char> text(static_cast<size_t>(capacity) + 1, '\0');
    std::vector<long long> timestamps(static_cast<size_t>(max_segments), 0);
    float confidence = 0.0f;
    int rc = kylin_audio_asr_recognize_stream(
        reinterpret_cast<KylinAudioAsrHandle*>(handle), pcm, static_cast<int>(count),
        sample_rate, text.data(), capacity, timestamps.data(), max_segments, &confidence);

    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", MakeInt(env, rc));
    SetProp(env, object, "text", MakeString(env, text.data()));
    SetProp(env, object, "confidence", MakeDouble(env, confidence));
    napi_value stamps;
    napi_create_array_with_length(env, timestamps.size(), &stamps);
    for (size_t i = 0; i < timestamps.size(); ++i) {
        napi_set_element(env, stamps, static_cast<uint32_t>(i),
                         MakeDouble(env, static_cast<double>(timestamps[i])));
    }
    SetProp(env, object, "timestampsMs", stamps);
    return object;
}

napi_value AsrProbe(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    return MakeInt(env, kylin_audio_asr_probe(GetInt(env, argc > 0 ? argv[0] : nullptr, 0)));
}

napi_value AsrRecognizeV2(napi_env env, napi_callback_info info) {
    size_t argc = 4;
    napi_value argv[4] = {nullptr, nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 2 || !GetHandle(env, argv[0], &handle)) {
        return Throw(env, "asrRecognizeV2(handle, pcm, sampleRate, maxSegments) requires a bigint handle");
    }
    const int16_t* pcm = nullptr;
    size_t count = 0;
    if (!GetPcm(env, argv[1], &pcm, &count)) {
        return Throw(env, "asrRecognizeV2: pcm must be an Int16Array");
    }
    int32_t sample_rate = GetInt(env, argc > 2 ? argv[2] : nullptr, 16000);
    int32_t max_segments = GetInt(env, argc > 3 ? argv[3] : nullptr, 64);
    std::vector<char> language(64, '\0');
    long long duration_ms = 0;
    // A negative capacity must reach the core unchanged: ERR-02 asserts the -2
    // invalid-argument contract on it, so it is forwarded with a NULL array.
    std::vector<KylinSegment> segments;
    if (max_segments > 0) {
        segments.resize(static_cast<size_t>(max_segments));
    }
    int rc = kylin_audio_asr_recognize_v2(
        reinterpret_cast<KylinAudioAsrHandle*>(handle), pcm, static_cast<int>(count),
        sample_rate, language.data(), static_cast<int>(language.size()), &duration_ms,
        max_segments > 0 ? segments.data() : nullptr, max_segments);
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", MakeInt(env, rc));
    SetProp(env, object, "language", MakeString(env, language.data()));
    SetProp(env, object, "durationMs", MakeDouble(env, static_cast<double>(duration_ms)));
    int produced = rc > 0 ? (rc < max_segments ? rc : max_segments) : 0;
    SetProp(env, object, "segments", MakeSegmentArray(env, segments.data(), produced));
    SetProp(env, object, "count", MakeInt(env, produced));
    return object;
}

napi_value AsrStreamCreate(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string model;
    std::string config;
    GetString(env, argc > 0 ? argv[0] : nullptr, &model);
    GetString(env, argc > 1 ? argv[1] : nullptr, &config);
    void* stream = kylin_audio_asr_stream_create(model.empty() ? nullptr : model.c_str(),
                                                 config.empty() ? nullptr : config.c_str());
    return MakeBigInt(env, reinterpret_cast<uint64_t>(stream));
}

napi_value AsrStreamDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc > 0) {
        GetHandle(env, argv[0], &stream);
    }
    kylin_audio_asr_stream_destroy(reinterpret_cast<KylinAudioAsrStreamHandle*>(stream));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value AsrStreamFeed(napi_env env, napi_callback_info info) {
    size_t argc = 4;
    napi_value argv[4] = {nullptr, nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 2 || !GetHandle(env, argv[0], &stream)) {
        return Throw(env, "asrStreamFeed(stream, pcm, sampleRate, textCapacity) requires a bigint stream");
    }
    const int16_t* pcm = nullptr;
    size_t count = 0;
    if (!GetPcm(env, argv[1], &pcm, &count)) {
        return Throw(env, "asrStreamFeed: pcm must be an Int16Array");
    }
    int32_t sample_rate = GetInt(env, argc > 2 ? argv[2] : nullptr, 16000);
    int32_t capacity = GetInt(env, argc > 3 ? argv[3] : nullptr, 4096);
    if (capacity <= 0) {
        capacity = 4096;
    }
    std::vector<char> text(static_cast<size_t>(capacity) + 1, '\0');
    int rc = kylin_audio_asr_stream_feed(reinterpret_cast<KylinAudioAsrStreamHandle*>(stream), pcm,
                                         static_cast<int>(count), sample_rate, text.data(),
                                         capacity);
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", MakeInt(env, rc));
    SetProp(env, object, "text", MakeString(env, text.data()));
    return object;
}

napi_value AsrStreamPartial(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &stream)) {
        return Throw(env, "asrStreamPartial(stream, textCapacity) requires a bigint stream");
    }
    int32_t capacity = GetInt(env, argc > 1 ? argv[1] : nullptr, 4096);
    if (capacity <= 0) {
        capacity = 4096;
    }
    std::vector<char> text(static_cast<size_t>(capacity) + 1, '\0');
    int rc = kylin_audio_asr_stream_partial(reinterpret_cast<KylinAudioAsrStreamHandle*>(stream),
                                            text.data(), capacity);
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", MakeInt(env, rc));
    SetProp(env, object, "text", MakeString(env, text.data()));
    return object;
}

napi_value AsrStreamFinalize(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 1 || !GetHandle(env, argv[0], &stream)) {
        return Throw(env, "asrStreamFinalize(stream, maxSegments) requires a bigint stream");
    }
    int32_t max_segments = GetInt(env, argc > 1 ? argv[1] : nullptr, 64);
    if (max_segments <= 0) {
        max_segments = 64;
    }
    std::vector<char> language(64, '\0');
    long long duration_ms = 0;
    std::vector<KylinSegment> segments(static_cast<size_t>(max_segments));
    int rc = kylin_audio_asr_stream_finalize(
        reinterpret_cast<KylinAudioAsrStreamHandle*>(stream), language.data(),
        static_cast<int>(language.size()), &duration_ms, segments.data(), max_segments);
    napi_value object;
    napi_create_object(env, &object);
    SetProp(env, object, "rc", MakeInt(env, rc));
    SetProp(env, object, "language", MakeString(env, language.data()));
    SetProp(env, object, "durationMs", MakeDouble(env, static_cast<double>(duration_ms)));
    int produced = rc > 0 ? (rc < max_segments ? rc : max_segments) : 0;
    SetProp(env, object, "segments", MakeSegmentArray(env, segments.data(), produced));
    SetProp(env, object, "count", MakeInt(env, produced));
    return object;
}

// ------------------------------- registration -------------------------------

napi_value Init(napi_env env, napi_value exports) {
    napi_property_descriptor descriptors[] = {
        {"capabilities", nullptr, Capabilities, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"probe", nullptr, Probe, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"lastError", nullptr, LastError, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"probeSymbols", nullptr, ProbeSymbols, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"sha256", nullptr, Sha256, nullptr, nullptr, nullptr, napi_default, nullptr},

        {"create", nullptr, Create, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"destroy", nullptr, Destroy, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"process", nullptr, Process, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"processText", nullptr, ProcessText, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"resultFreeZeroed", nullptr, ResultFreeZeroed, nullptr, nullptr, nullptr, napi_default, nullptr},

        {"streamCreate", nullptr, StreamCreate, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"streamDestroy", nullptr, StreamDestroy, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"streamFeed", nullptr, StreamFeed, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"streamFeedText", nullptr, StreamFeedText, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"streamFinalize", nullptr, StreamFinalize, nullptr, nullptr, nullptr, napi_default, nullptr},

        {"ttsCreate", nullptr, TtsCreate, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"ttsSynthesize", nullptr, TtsSynthesize, nullptr, nullptr, nullptr, napi_default, nullptr},

        {"vadCreate", nullptr, VadCreate, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"vadDestroy", nullptr, VadDestroy, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"vadDetect", nullptr, VadDetect, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"vadStreamCreate", nullptr, VadStreamCreate, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"vadStreamDestroy", nullptr, VadStreamDestroy, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"vadStreamFeed", nullptr, VadStreamFeed, nullptr, nullptr, nullptr, napi_default, nullptr},

        {"asrCreate", nullptr, AsrCreate, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrDestroy", nullptr, AsrDestroy, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrRecognize", nullptr, AsrRecognize, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrRecognizeStream", nullptr, AsrRecognizeStream, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrProbe", nullptr, AsrProbe, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrRecognizeV2", nullptr, AsrRecognizeV2, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrStreamCreate", nullptr, AsrStreamCreate, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrStreamDestroy", nullptr, AsrStreamDestroy, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrStreamFeed", nullptr, AsrStreamFeed, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrStreamPartial", nullptr, AsrStreamPartial, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"asrStreamFinalize", nullptr, AsrStreamFinalize, nullptr, nullptr, nullptr, napi_default, nullptr},
    };
    napi_define_properties(env, exports,
                           sizeof(descriptors) / sizeof(descriptors[0]),
                           descriptors);
    return exports;
}

napi_module kylinE2eModule = {
    1, 0, nullptr, Init, "kylin_e2e", nullptr, {nullptr}
};

}  // namespace

extern "C" __attribute__((constructor)) void RegisterKylinE2eModule() {
    napi_module_register(&kylinE2eModule);
}
