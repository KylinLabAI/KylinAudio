// Cross-language conformance adapter for the C/C++ wrapper (C ABI header).
//
// Contract (test/conformance/README.md):
//   adapter <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line and exits 0. The harness owns WAV decoding and
// shape validation; this file only drives kylin_audio_asr_recognize_v2.
#include "kylin_audio.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

namespace {

std::string Escape(const std::string& input) {
    std::string out;
    out.reserve(input.size());
    for (unsigned char ch : input) {
        switch (ch) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (ch < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", ch);
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(ch));
                }
        }
    }
    return out;
}

std::string Text(const char* value) { return value ? std::string(value) : std::string(); }

}  // namespace

int main(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr, "usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>\n");
        return 2;
    }
    const char* model = argv[2][0] ? argv[2] : nullptr;
    int sample_rate = std::atoi(argv[4]);
    if (sample_rate <= 0) sample_rate = 16000;

    std::ifstream in(argv[3], std::ios::binary);
    if (!in) {
        std::fprintf(stderr, "read %s failed\n", argv[3]);
        return 1;
    }
    std::vector<unsigned char> raw((std::istreambuf_iterator<char>(in)),
                                   std::istreambuf_iterator<char>());
    std::vector<short> pcm(raw.size() / 2);
    if (!pcm.empty()) std::memcpy(pcm.data(), raw.data(), pcm.size() * 2);

    KylinAudioAsrHandle* asr = kylin_audio_asr_create(model, nullptr);
    if (!asr) {
        char err[1024] = {0};
        kylin_audio_last_error(err, sizeof(err));
        std::fprintf(stderr, "kylin_audio_asr_create: %s\n", err);
        return 1;
    }

    char language[64] = {0};
    long long duration_ms = 0;
    KylinSegment segments[256];
    const int count = kylin_audio_asr_recognize_v2(
        asr, pcm.empty() ? nullptr : pcm.data(), static_cast<int>(pcm.size()), sample_rate,
        language, static_cast<int>(sizeof(language)), &duration_ms, segments, 256);
    if (count < 0) {
        char err[1024] = {0};
        kylin_audio_last_error(err, sizeof(err));
        std::fprintf(stderr, "kylin_audio_asr_recognize_v2 (%d): %s\n", count, err);
        kylin_audio_asr_destroy(asr);
        return 1;
    }

    std::string full_text;
    std::string items;
    for (int i = 0; i < count; i += 1) {
        if (i) items += ",";
        items += "{\"text\":\"" + Escape(segments[i].text) + "\",\"start_ms\":" +
                 std::to_string(segments[i].start_ms) + ",\"end_ms\":" +
                 std::to_string(segments[i].end_ms) + ",\"confidence\":" +
                 std::to_string(segments[i].confidence) + "}";
        if (i) full_text += " ";
        full_text += segments[i].text;
    }
    std::printf(
        "{\"fullText\":\"%s\",\"language\":\"%s\",\"durationMs\":%lld,\"segments\":[%s]}\n",
        Escape(full_text).c_str(), Escape(Text(language)).c_str(), duration_ms, items.c_str());

    kylin_audio_asr_destroy(asr);
    return 0;
}
