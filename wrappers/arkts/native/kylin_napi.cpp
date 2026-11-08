// NAPI shim for the ArkTS binding (`import native from '@kylin/native-asr'`).
//
// It converts the JS-facing surface used by KylinAudio.ets into calls on the
// libkylin_audio C ABI. No recognition logic lives here: every function forwards
// to the core (kylin-sdk-architecture §4). The shim is OHOS-ABI specific and is
// built by `native/CMakeLists.txt` against the vendor/ .so for the target ABI.

#include <napi/native_api.h>

#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include "kylin_audio.h"

namespace {

constexpr size_t kDefaultTextCapacity = 4096;

napi_value Throw(napi_env env, const char* message) {
    napi_throw_error(env, nullptr, message);
    return nullptr;
}

bool StringArg(napi_env env, napi_value value, std::string* out) {
    if (value == nullptr) {
        *out = "";
        return true;
    }
    napi_valuetype type;
    if (napi_typeof(env, value, &type) != napi_ok || type != napi_string) {
        *out = "";
        return true;
    }
    size_t length = 0;
    if (napi_get_value_string_utf8(env, value, nullptr, 0, &length) != napi_ok) {
        *out = "";
        return false;
    }
    std::vector<char> buffer(length + 1, '\0');
    napi_get_value_string_utf8(env, value, buffer.data(), buffer.size(), &length);
    *out = std::string(buffer.data(), length);
    return true;
}

bool HandleArg(napi_env env, napi_value value, void** out) {
    if (value == nullptr) {
        *out = nullptr;
        return false;
    }
    uint64_t raw = 0;
    bool lossless = false;
    if (napi_get_value_bigint_uint64(env, value, &raw, &lossless) != napi_ok) {
        *out = nullptr;
        return false;
    }
    *out = reinterpret_cast<void*>(raw);
    return true;
}

napi_value LastError(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    if (argc < 2) {
        return Throw(env, "kylin_audio_last_error(buffer, capacity) requires 2 arguments");
    }

    napi_typedarray_type type;
    size_t length = 0;
    void* data = nullptr;
    napi_value array_buffer;
    size_t offset = 0;
    if (napi_get_typedarray_info(env, argv[0], &type, &length, &data, &array_buffer,
                                 &offset) != napi_ok ||
        type != napi_uint8_array || data == nullptr) {
        return Throw(env, "kylin_audio_last_error(buffer, capacity): buffer must be a Uint8Array");
    }

    int32_t capacity = 0;
    napi_get_value_int32(env, argv[1], &capacity);
    if (capacity <= 0) {
        capacity = static_cast<int32_t>(length);
    }
    if (static_cast<size_t>(capacity) > length) {
        capacity = static_cast<int32_t>(length);
    }
    int rc = kylin_audio_last_error(static_cast<char*>(data), capacity);

    napi_value result;
    napi_create_int32(env, rc, &result);
    return result;
}

napi_value AsrCreate(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);

    std::string model_path;
    std::string config_json;
    if (argc > 0) {
        StringArg(env, argv[0], &model_path);
    }
    if (argc > 1) {
        StringArg(env, argv[1], &config_json);
    }
    const char* model = model_path.empty() ? nullptr : model_path.c_str();
    const char* config = config_json.empty() ? nullptr : config_json.c_str();
    KylinAudioAsrHandle* handle = kylin_audio_asr_create(model, config);

    napi_value result;
    napi_create_bigint_uint64(env, reinterpret_cast<uint64_t>(handle), &result);
    return result;
}

napi_value AsrDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 1 || !HandleArg(env, argv[0], &handle)) {
        return Throw(env, "kylin_audio_asr_destroy(handle) requires a bigint handle");
    }
    kylin_audio_asr_destroy(reinterpret_cast<KylinAudioAsrHandle*>(handle));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value AsrRecognizeV2(napi_env env, napi_callback_info info) {
    size_t argc = 9;
    napi_value argv[9] = {nullptr, nullptr, nullptr, nullptr, nullptr,
                          nullptr, nullptr, nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    if (argc < 6) {
        return Throw(env, "kylin_audio_asr_recognize_v2 requires at least 6 arguments");
    }

    void* handle = nullptr;
    if (!HandleArg(env, argv[0], &handle)) {
        return Throw(env, "kylin_audio_asr_recognize_v2(handle, ...): handle must be a bigint");
    }

    napi_typedarray_type pcm_type;
    size_t pcm_length = 0;
    void* pcm_data = nullptr;
    napi_value pcm_buffer;
    size_t pcm_offset = 0;
    if (napi_get_typedarray_info(env, argv[1], &pcm_type, &pcm_length, &pcm_data,
                                 &pcm_buffer, &pcm_offset) != napi_ok ||
        pcm_type != napi_int16_array || pcm_data == nullptr) {
        return Throw(env, "kylin_audio_asr_recognize_v2: pcm must be an Int16Array");
    }

    int32_t num_samples = static_cast<int32_t>(pcm_length);
    napi_get_value_int32(env, argv[2], &num_samples);
    int32_t sample_rate = 0;
    napi_get_value_int32(env, argv[3], &sample_rate);

    napi_typedarray_type language_type;
    size_t language_length = 0;
    void* language_data = nullptr;
    napi_value language_buffer;
    size_t language_offset = 0;
    if (napi_get_typedarray_info(env, argv[4], &language_type, &language_length,
                                 &language_data, &language_buffer,
                                 &language_offset) != napi_ok ||
        language_type != napi_uint8_array || language_data == nullptr) {
        return Throw(env, "kylin_audio_asr_recognize_v2: language must be a Uint8Array");
    }
    int32_t language_capacity = static_cast<int32_t>(language_length);
    napi_get_value_int32(env, argv[5], &language_capacity);
    if (static_cast<size_t>(language_capacity) > language_length) {
        language_capacity = static_cast<int32_t>(language_length);
    }
    std::memset(language_data, 0, language_length);

    long long duration_ms = 0;
    long long* duration_ptr = &duration_ms;
    napi_typedarray_type duration_type;
    size_t duration_length = 0;
    void* duration_data = nullptr;
    if (argc > 6 && argv[6] != nullptr) {
        napi_value duration_buffer;
        size_t duration_offset = 0;
        if (napi_get_typedarray_info(env, argv[6], &duration_type, &duration_length,
                                     &duration_data, &duration_buffer,
                                     &duration_offset) == napi_ok &&
            duration_type == napi_bigint64_array && duration_data != nullptr) {
            duration_ptr = static_cast<long long*>(duration_data);
        }
    }

    int32_t max_segments = 256;
    if (argc > 8 && argv[8] != nullptr) {
        napi_get_value_int32(env, argv[8], &max_segments);
    }
    if (max_segments <= 0) {
        max_segments = 256;
    }

    std::vector<KylinSegment> segments(static_cast<size_t>(max_segments));

    int rc = kylin_audio_asr_recognize_v2(
        reinterpret_cast<KylinAudioAsrHandle*>(handle),
        static_cast<const int16_t*>(pcm_data), num_samples, sample_rate,
        static_cast<char*>(language_data), language_capacity,
        duration_ptr, segments.data(), max_segments);

    if (rc >= 0 && argc > 7 && argv[7] != nullptr) {
        napi_value target = argv[7];
        bool is_array = false;
        napi_is_array(env, target, &is_array);
        if (is_array) {
            int count = rc < max_segments ? rc : max_segments;
            for (int i = 0; i < count; ++i) {
                const KylinSegment& segment = segments[static_cast<size_t>(i)];
                napi_value object;
                napi_create_object(env, &object);

                napi_value text;
                napi_create_string_utf8(env, segment.text, NAPI_AUTO_LENGTH, &text);
                napi_set_named_property(env, object, "text", text);

                napi_value start_ms;
                napi_create_double(env, static_cast<double>(segment.start_ms), &start_ms);
                napi_set_named_property(env, object, "start_ms", start_ms);

                napi_value end_ms;
                napi_create_double(env, static_cast<double>(segment.end_ms), &end_ms);
                napi_set_named_property(env, object, "end_ms", end_ms);

                napi_value confidence;
                napi_create_double(env, static_cast<double>(segment.confidence), &confidence);
                napi_set_named_property(env, object, "confidence", confidence);

                napi_set_element(env, target, static_cast<uint32_t>(i), object);
            }
        }
    }

    napi_value result;
    napi_create_int32(env, rc, &result);
    return result;
}

std::string CurrentError() {
    char buffer[1024] = {0};
    kylin_audio_last_error(buffer, sizeof(buffer));
    return std::string(buffer);
}

/** Copy a `KylinAudioResult` into a JS object, then release the core buffers. */
napi_value ResultToObject(napi_env env, KylinAudioResult* result) {
    napi_value object;
    napi_create_object(env, &object);

    void* copied = nullptr;
    napi_value array_buffer = nullptr;
    if (napi_create_arraybuffer(env, result->bytes, &copied, &array_buffer) == napi_ok) {
        if (result->bytes > 0 && copied != nullptr && result->data != nullptr) {
            std::memcpy(copied, result->data, result->bytes);
        }
        napi_value data;
        napi_create_typedarray(env, napi_uint8_array, result->bytes, array_buffer, 0, &data);
        napi_set_named_property(env, object, "data", data);
    }

    napi_value text;
    if (result->text != nullptr) {
        napi_create_string_utf8(env, result->text, NAPI_AUTO_LENGTH, &text);
    } else {
        napi_get_null(env, &text);
    }
    napi_set_named_property(env, object, "text", text);

    napi_value meta;
    if (result->meta_json != nullptr) {
        napi_create_string_utf8(env, result->meta_json, NAPI_AUTO_LENGTH, &meta);
    } else {
        napi_get_null(env, &meta);
    }
    napi_set_named_property(env, object, "metaJson", meta);

    napi_value sample_rate;
    napi_create_uint32(env, result->sample_rate, &sample_rate);
    napi_set_named_property(env, object, "sampleRate", sample_rate);

    napi_value channels;
    napi_create_uint32(env, result->channels, &channels);
    napi_set_named_property(env, object, "channels", channels);

    napi_value encoding;
    napi_create_uint32(env, result->encoding, &encoding);
    napi_set_named_property(env, object, "encoding", encoding);

    kylin_audio_result_free(result);
    return object;
}

napi_value Capabilities(napi_env env, napi_callback_info info) {
    napi_value result;
    napi_create_string_utf8(env, kylin_audio_capabilities(), NAPI_AUTO_LENGTH, &result);
    return result;
}

napi_value Probe(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    if (argc < 1) {
        return Throw(env, "kylin_audio_probe(capability) requires 1 argument");
    }
    std::string capability;
    StringArg(env, argv[0], &capability);
    napi_value result;
    napi_create_int32(env, kylin_audio_probe(capability.c_str()), &result);
    return result;
}

napi_value UnifiedCreate(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string capability;
    std::string config_json;
    if (argc > 0) {
        StringArg(env, argv[0], &capability);
    }
    if (argc > 1) {
        StringArg(env, argv[1], &config_json);
    }
    KylinAudioHandle* handle = kylin_audio_create(
        capability.empty() ? nullptr : capability.c_str(),
        config_json.empty() ? nullptr : config_json.c_str());

    napi_value result;
    napi_create_bigint_uint64(env, reinterpret_cast<uint64_t>(handle), &result);
    return result;
}

napi_value UnifiedDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 1 || !HandleArg(env, argv[0], &handle)) {
        return Throw(env, "kylin_audio_destroy(handle) requires a bigint handle");
    }
    kylin_audio_destroy(reinterpret_cast<KylinAudioHandle*>(handle));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value ProcessText(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 2 || !HandleArg(env, argv[0], &handle)) {
        return Throw(env, "kylin_audio_process_text(handle, text) requires a bigint handle");
    }
    std::string text;
    StringArg(env, argv[1], &text);
    KylinAudioResult out;
    std::memset(&out, 0, sizeof(out));
    if (kylin_audio_process_text(reinterpret_cast<KylinAudioHandle*>(handle), text.c_str(), &out) < 0) {
        return Throw(env, ("kylin_audio_process_text: " + CurrentError()).c_str());
    }
    return ResultToObject(env, &out);
}

napi_value TtsCreate(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string config_json;
    if (argc > 0) {
        StringArg(env, argv[0], &config_json);
    }
    KylinAudioHandle* handle =
        kylin_audio_tts_create(config_json.empty() ? nullptr : config_json.c_str());
    napi_value result;
    napi_create_bigint_uint64(env, reinterpret_cast<uint64_t>(handle), &result);
    return result;
}

napi_value TtsSynthesize(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* handle = nullptr;
    if (argc < 2 || !HandleArg(env, argv[0], &handle)) {
        return Throw(env, "kylin_audio_tts_synthesize(handle, text) requires a bigint handle");
    }
    std::string text;
    StringArg(env, argv[1], &text);
    KylinAudioResult out;
    std::memset(&out, 0, sizeof(out));
    if (kylin_audio_tts_synthesize(reinterpret_cast<KylinAudioHandle*>(handle), text.c_str(), &out) < 0) {
        return Throw(env, ("kylin_audio_tts_synthesize: " + CurrentError()).c_str());
    }
    return ResultToObject(env, &out);
}

napi_value StreamCreate(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    std::string capability;
    std::string config_json;
    if (argc > 0) {
        StringArg(env, argv[0], &capability);
    }
    if (argc > 1) {
        StringArg(env, argv[1], &config_json);
    }
    KylinAudioStream* stream = kylin_audio_stream_create(
        capability.empty() ? nullptr : capability.c_str(),
        config_json.empty() ? nullptr : config_json.c_str());
    napi_value result;
    napi_create_bigint_uint64(env, reinterpret_cast<uint64_t>(stream), &result);
    return result;
}

napi_value StreamDestroy(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 1 || !HandleArg(env, argv[0], &stream)) {
        return Throw(env, "kylin_audio_stream_destroy(handle) requires a bigint handle");
    }
    kylin_audio_stream_destroy(reinterpret_cast<KylinAudioStream*>(stream));
    napi_value undefined;
    napi_get_undefined(env, &undefined);
    return undefined;
}

napi_value StreamFeedText(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {nullptr, nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 2 || !HandleArg(env, argv[0], &stream)) {
        return Throw(env, "kylin_audio_stream_feed_text(handle, text) requires a bigint handle");
    }
    std::string text;
    StringArg(env, argv[1], &text);
    KylinAudioResult out;
    std::memset(&out, 0, sizeof(out));
    if (kylin_audio_stream_feed_text(reinterpret_cast<KylinAudioStream*>(stream), text.c_str(), &out) < 0) {
        return Throw(env, ("kylin_audio_stream_feed_text: " + CurrentError()).c_str());
    }
    return ResultToObject(env, &out);
}

napi_value StreamFinalize(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {nullptr};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    void* stream = nullptr;
    if (argc < 1 || !HandleArg(env, argv[0], &stream)) {
        return Throw(env, "kylin_audio_stream_finalize(handle) requires a bigint handle");
    }
    KylinAudioResult out;
    std::memset(&out, 0, sizeof(out));
    if (kylin_audio_stream_finalize(reinterpret_cast<KylinAudioStream*>(stream), &out) < 0) {
        return Throw(env, ("kylin_audio_stream_finalize: " + CurrentError()).c_str());
    }
    return ResultToObject(env, &out);
}

napi_value Init(napi_env env, napi_value exports) {
    napi_property_descriptor descriptors[] = {
        {"kylin_audio_asr_create", nullptr, AsrCreate, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_asr_destroy", nullptr, AsrDestroy, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_asr_recognize_v2", nullptr, AsrRecognizeV2, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_last_error", nullptr, LastError, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_capabilities", nullptr, Capabilities, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_probe", nullptr, Probe, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_create", nullptr, UnifiedCreate, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_destroy", nullptr, UnifiedDestroy, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_process_text", nullptr, ProcessText, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_tts_create", nullptr, TtsCreate, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_tts_synthesize", nullptr, TtsSynthesize, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_stream_create", nullptr, StreamCreate, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_stream_destroy", nullptr, StreamDestroy, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_stream_feed_text", nullptr, StreamFeedText, nullptr, nullptr,
         nullptr, napi_default, nullptr},
        {"kylin_audio_stream_finalize", nullptr, StreamFinalize, nullptr, nullptr,
         nullptr, napi_default, nullptr},
    };
    napi_define_properties(env, exports,
                           sizeof(descriptors) / sizeof(descriptors[0]),
                           descriptors);
    return exports;
}

napi_module kylinModule = {
    1, 0, nullptr, Init, "kylin_native_asr", nullptr, {nullptr}
};

}  // namespace

extern "C" __attribute__((constructor)) void RegisterKylinNativeAsr() {
    napi_module_register(&kylinModule);
}
