/// Minimal RIFF/WAVE parser for 16-bit PCM audio.
///
/// Extracts `(sample_rate, mono PCM samples)` from a `.wav` file. Stereo is
/// averaged to mono. The KylinAudio core resamples any input rate to 16 kHz
/// internally, so no resampling happens here.
library;

import 'dart:io';
import 'dart:typed_data';

/// Parsed WAV: `sampleRate` (Hz) + mono 16-bit signed PCM samples.
({int sampleRate, Int16List pcm}) parseWavFile(String path) {
  final bytes = File(path).readAsBytesSync();
  return parseWavBytes(bytes, path: path);
}

/// Parsed WAV: `sampleRate` (Hz) + mono 16-bit signed PCM samples.
({int sampleRate, Int16List pcm}) parseWavBytes(
  Uint8List bytes, {
  String? path,
}) {
  final label = path ?? 'buffer';
  if (bytes.length < 12 || _ascii(bytes, 0, 4) != 'RIFF' || _ascii(bytes, 8, 4) != 'WAVE') {
    throw FormatException('not a WAV file: $label');
  }
  // 4 + 4 + 4 (RIFF<size>WAVE), then chunks of (id, size, payload).
  var pos = 12;
  int? audioFormat;
  int? channels;
  int? sampleRate;
  int? bits;
  Int16List? pcm;

  while (pos + 8 <= bytes.length) {
    final cid = _ascii(bytes, pos, 4);
    final view = ByteData.sublistView(bytes);
    final csz = view.getUint32(pos + 4, Endian.little);
    final end = pos + 8 + csz;
    if (end > bytes.length) {
      throw FormatException('malformed WAV (truncated chunk "$cid"): $label');
    }
    final body = bytes.sublist(pos + 8, end);
    if (cid == 'fmt ') {
      if (body.length < 16) {
        throw FormatException('malformed WAV (short fmt chunk): $label');
      }
      final fmt = ByteData.sublistView(body);
      audioFormat = fmt.getUint16(0, Endian.little);
      channels = fmt.getUint16(2, Endian.little);
      sampleRate = fmt.getUint32(4, Endian.little);
      bits = fmt.getUint16(14, Endian.little);
    } else if (cid == 'data') {
      pcm = _parsePcm(body, channels ?? 1, bits ?? 16);
    }
    pos += 8 + csz + (csz & 1); // chunks are word-aligned
  }

  if (audioFormat != 1 || channels == null || sampleRate == null || bits != 16) {
    throw FormatException(
      'only 16-bit PCM mono/stereo WAV supported (fmt=$audioFormat '
      'ch=$channels bits=$bits): $label',
    );
  }
  if (pcm == null) {
    throw FormatException('malformed WAV (missing data chunk): $label');
  }
  return (sampleRate: sampleRate, pcm: pcm);
}

Int16List _parsePcm(Uint8List body, int channels, int bits) {
  if (bits != 16) {
    throw FormatException('only 16-bit PCM supported (got $bits-bit)');
  }
  final samples = Int16List(body.length ~/ 2);
  final view = ByteData.sublistView(body);
  if (channels == 1) {
    for (var i = 0; i < samples.length; i++) {
      samples[i] = view.getInt16(i * 2, Endian.little);
    }
    return samples;
  }
  if (channels == 2) {
    final n = samples.length ~/ 2;
    final mono = Int16List(n);
    for (var i = 0; i < n; i++) {
      final l = view.getInt16(i * 4, Endian.little);
      final r = view.getInt16(i * 4 + 2, Endian.little);
      mono[i] = ((l + r) ~/ 2);
    }
    return mono;
  }
  throw FormatException('only mono/stereo WAV supported (channels=$channels)');
}

String _ascii(Uint8List bytes, int offset, int length) =>
    String.fromCharCodes(bytes.sublist(offset, offset + length));
