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
    KylinAsrHandle* handle = kylin_audio_asr_create(model, config);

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
    kylin_audio_asr_destroy(reinterpret_cast<KylinAsrHandle*>(handle));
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
        reinterpret_cast<KylinAsrHandle*>(handle),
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
