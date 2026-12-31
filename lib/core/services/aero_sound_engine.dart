import 'dart:async';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:path/path.dart' as p;

import '../../state/native_bridge.dart';

enum AeroSoundCue {
  click('click'),
  moduleSwitch('switch'),
  complete('complete'),
  warn('warn');

  const AeroSoundCue(this.id);
  final String id;
}

/// Optional 2000s Windows 7 / Frutiger Aero crystal glass audio cue engine.
/// - Android: zero-latency synthesized PCM `AudioTrack` via `NativeBridge`.
/// - Desktop (Windows / macOS / Linux): pure-Dart 44.1 kHz 16-bit WAV buffers
///   synthesized once into temp cache and played asynchronously via native OS player.
/// - Zero external audio plugins (no KGP warnings or native CMake build breaks).
class AeroSoundEngine {
  AeroSoundEngine._();
  static final AeroSoundEngine instance = AeroSoundEngine._();

  bool enabled = false;
  final Map<AeroSoundCue, File> _desktopWavCache = <AeroSoundCue, File>{};
  DateTime _lastPlayed = DateTime.fromMillisecondsSinceEpoch(0);

  void play(AeroSoundCue cue) {
    if (!enabled || kIsWeb) return;
    final now = DateTime.now();
    // Avoid overlapping chatter on rapid taps
    if (cue == AeroSoundCue.click &&
        now.difference(_lastPlayed).inMilliseconds < 45) {
      return;
    }
    _lastPlayed = now;

    if (Platform.isAndroid) {
      unawaited(NativeBridge.instance.playAeroSound(cue.id));
      return;
    }
    if (Platform.isMacOS || Platform.isLinux || Platform.isWindows) {
      unawaited(_playDesktopCue(cue));
    }
  }

  Future<void> _playDesktopCue(AeroSoundCue cue) async {
    try {
      final wavFile = await _ensureWavFile(cue);
      if (Platform.isMacOS) {
        unawaited(Process.start('afplay', <String>[wavFile.path]));
      } else if (Platform.isLinux) {
        // Prefer PipeWire/PulseAudio paplay, fall back to ALSA aplay quietly
        try {
          unawaited(Process.start('paplay', <String>[wavFile.path]));
        } catch (_) {
          unawaited(Process.start('aplay', <String>['-q', wavFile.path]));
        }
      } else if (Platform.isWindows) {
        final escaped = wavFile.path.replaceAll("'", "''");
        unawaited(
          Process.start(
            'powershell',
            <String>[
              '-NoProfile',
              '-NonInteractive',
              '-WindowStyle',
              'Hidden',
              '-Command',
              "(New-Object Media.SoundPlayer '$escaped').PlaySync()",
            ],
          ),
        );
      }
    } catch (_) {
      // Safe no-op if desktop audio utility is unavailable in headless/CI envs
    }
  }

  Future<File> _ensureWavFile(AeroSoundCue cue) async {
    final existing = _desktopWavCache[cue];
    if (existing != null && existing.existsSync()) return existing;
    final dir = Directory(p.join(Directory.systemTemp.path, 'mv_restore_aero_sfx'));
    if (!dir.existsSync()) {
      await dir.create(recursive: true);
    }
    final file = File(p.join(dir.path, 'aero_${cue.id}_v32.wav'));
    if (!file.existsSync()) {
      final wav = synthesizeWavBytes(cue);
      await file.writeAsBytes(wav, flush: true);
    }
    _desktopWavCache[cue] = file;
    return file;
  }

  /// Pure-Dart 44.1 kHz 16-bit mono PCM WAV synthesizer (also unit-tested).
  static Uint8List synthesizeWavBytes(AeroSoundCue cue) {
    const sampleRate = 44100;
    final Int16List pcm;
    switch (cue) {
      case AeroSoundCue.click:
        pcm = _buildTone(sampleRate, 0.032, const <(double, double)>[
          (1864.66, 0.18),
          (2793.83, 0.10),
        ], 75.0);
      case AeroSoundCue.moduleSwitch:
        pcm = _buildTone(sampleRate, 0.058, const <(double, double)>[
          (1174.66, 0.20),
          (1760.0, 0.14),
          (2349.32, 0.08),
        ], 38.0);
      case AeroSoundCue.complete:
        pcm = _buildArpeggio(
          sampleRate,
          const <double>[1046.50, 1318.51, 1567.98, 2093.00],
          0.068,
          0.36,
        );
      case AeroSoundCue.warn:
        pcm = _buildArpeggio(
          sampleRate,
          const <double>[523.25, 392.00],
          0.070,
          0.19,
        );
    }
    return _wrapPcmAsWav(pcm, sampleRate);
  }

  static Int16List _buildTone(
    int sampleRate,
    double durationSec,
    List<(double, double)> harmonics,
    double decayRate,
  ) {
    final count = (sampleRate * durationSec).round().clamp(256, 44100);
    final out = Int16List(count);
    for (var i = 0; i < count; i++) {
      final t = i / sampleRate;
      final attack = (t / 0.0025).clamp(0.0, 1.0);
      final env = attack * math.exp(-t * decayRate);
      var v = 0.0;
      for (final (freq, amp) in harmonics) {
        v += math.sin(2.0 * math.pi * freq * t) * amp;
      }
      out[i] = (v * env * 32767.0).round().clamp(-32767, 32767);
    }
    return out;
  }

  static Int16List _buildArpeggio(
    int sampleRate,
    List<double> notes,
    double stepSec,
    double totalSec,
  ) {
    final count = (sampleRate * totalSec).round().clamp(512, 88200);
    final out = Int16List(count);
    for (var i = 0; i < count; i++) {
      final t = i / sampleRate;
      var v = 0.0;
      for (var idx = 0; idx < notes.length; idx++) {
        final localT = t - idx * stepSec;
        if (localT >= 0.0) {
          final attack = (localT / 0.004).clamp(0.0, 1.0);
          final env = attack * math.exp(-localT * 11.5);
          final freq = notes[idx];
          v += (math.sin(2.0 * math.pi * freq * localT) * 0.16 +
                  math.sin(2.0 * math.pi * freq * 2.0 * localT) * 0.05) *
              env;
        }
      }
      out[i] = (v * 32767.0).round().clamp(-32767, 32767);
    }
    return out;
  }

  static Uint8List _wrapPcmAsWav(Int16List samples, int sampleRate) {
    final dataBytes = samples.length * 2;
    final header = ByteData(44 + dataBytes);
    // RIFF header
    header.setUint32(0, 0x52494646, Endian.big); // "RIFF"
    header.setUint32(4, 36 + dataBytes, Endian.little);
    header.setUint32(8, 0x57415645, Endian.big); // "WAVE"
    // fmt subchunk
    header.setUint32(12, 0x666D7420, Endian.big); // "fmt "
    header.setUint32(16, 16, Endian.little); // PCM header size
    header.setUint16(20, 1, Endian.little); // PCM format
    header.setUint16(22, 1, Endian.little); // Mono
    header.setUint32(24, sampleRate, Endian.little);
    header.setUint32(28, sampleRate * 2, Endian.little); // Byte rate
    header.setUint16(32, 2, Endian.little); // Block align
    header.setUint16(34, 16, Endian.little); // Bits per sample
    // data subchunk
    header.setUint32(36, 0x64617461, Endian.big); // "data"
    header.setUint32(40, dataBytes, Endian.little);
    for (var i = 0; i < samples.length; i++) {
      header.setInt16(44 + i * 2, samples[i], Endian.little);
    }
    return header.buffer.asUint8List();
  }
}
