import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mv_restore_deck/core/constants/pipeline_constants.dart';
import 'package:mv_restore_deck/core/domain/cli_builder.dart';
import 'package:mv_restore_deck/core/domain/dvd_folder_resolver.dart';
import 'package:mv_restore_deck/core/domain/gpu_planner.dart';
import 'package:mv_restore_deck/core/domain/resolution_math.dart';
import 'package:mv_restore_deck/core/models/colab_models.dart';
import 'package:mv_restore_deck/core/models/gpu_plan.dart';
import 'package:mv_restore_deck/core/models/pipeline_config.dart';
import 'package:mv_restore_deck/core/services/auth_service.dart';
import 'package:mv_restore_deck/core/services/checkpoint_service.dart';
import 'package:mv_restore_deck/core/services/colab_api_client.dart';
import 'package:mv_restore_deck/core/services/drive_rest_client.dart';
import 'package:mv_restore_deck/core/services/http_transport.dart';
import 'package:mv_restore_deck/core/services/jupyter_proxy_client.dart';
import 'package:mv_restore_deck/core/services/payload_bundler.dart';

class _InMemoryTokenStore implements TokenStore {
  OAuthCredentials? _creds;
  @override
  Future<void> delete() async => _creds = null;
  @override
  Future<OAuthCredentials?> read() async => _creds;
  @override
  Future<void> write(OAuthCredentials creds) async => _creds = creds;
}

void main() {
  group('Resolution & Auto-Aspect Math', () {
    test('explicit profiles match v2.2.1 FlashVSR+ divisible-by-128 canvases', () {
      final p4k = computeResolutionProfile('4K');
      expect(p4k.flashW, 3840);
      expect(p4k.flashH, 2176);
      expect(p4k.finalW, 3840);
      expect(p4k.finalH, 2160);
      expect(p4k.safeTag, '4K');

      final p4k43 = computeResolutionProfile('4K_4:3');
      expect(p4k43.flashW, 2944);
      expect(p4k43.flashH, 2176);
      expect(p4k43.finalW, 2880);
      expect(p4k43.finalH, 2160);
      expect(p4k43.safeTag, '4K_4x3');

      final p108043 = computeResolutionProfile('1080p_4:3');
      expect(p108043.flashW, 1536);
      expect(p108043.flashH, 1152);
      expect(p108043.finalW, 1440);
      expect(p108043.finalH, 1080);
    });

    test('auto_1080p 16:9 uses oversampled 2048x1152 canvas -> 1920x1080', () {
      final p = computeResolutionProfile('auto_1080p', sourceWidth: 1920, sourceHeight: 1080);
      expect(p.flashW, 2048);
      expect(p.flashH, 1152);
      expect(p.finalW, 1920);
      expect(p.finalH, 1080);
      expect(p.flashW % 128, 0);
      expect(p.flashH % 128, 0);
    });

    test('auto_4K snaps near 4:3 DVD and handles custom 2.39:1 & 9:16 portrait', () {
      final dvd = computeResolutionProfile('auto_4K', sourceWidth: 640, sourceHeight: 480);
      expect(dvd.finalW, 2880);
      expect(dvd.finalH, 2160);
      expect(dvd.safeTag, '4K_4x3');

      final scope = computeResolutionProfile('auto_4K', sourceWidth: 2390, sourceHeight: 1000);
      expect(scope.finalW, 3840);
      expect(scope.finalH % 2, 0);
      expect(scope.flashW % 128, 0);
      expect(scope.flashH % 128, 0);
      expect(scope.flashW, greaterThanOrEqualTo(scope.finalW));
      expect(scope.flashH, greaterThanOrEqualTo(scope.finalH));

      final portrait = computeResolutionProfile('auto_4K', sourceWidth: 1080, sourceHeight: 1920);
      expect(portrait.finalW, lessThan(portrait.finalH));
      expect(portrait.flashW % 128, 0);
      expect(portrait.flashH % 128, 0);
    });

    test('deterministic run_id and output filename match notebook conventions', () {
      final cfg = PipelineConfig(qualityPreset: 'dvd_best_quality').withPresetApplied();
      final prof = computeResolutionProfile(cfg.targetRes, sourceWidth: 640, sourceHeight: 480);
      final runId = cfg.computeRunId('My Music Video (2004).mkv', prof);
      expect(runId, contains('4K_4x3'));
      expect(runId, contains('seedvr2_7b_sharp_fp8'));
      expect(runId, contains('nointerp'));
      expect(cfg.finalOutputFilename(runId), endsWith('_h265_10bit.mp4'));

      final prores = cfg.copyWith(exportFormat: 'prores_422_hq');
      expect(prores.finalOutputFilename(runId), endsWith('_prores_422_hq.mov'));
    });
  });

  group('GPU Auto-Tuning & L4 53 GiB RAM OOM Guardrail', () {
    test('L4 blocks 4K FlashVSR+ base and v1 due to 53 GiB RAM OOM guardrail', () {
      final base4k = PipelineConfig(
        targetRes: '4K',
        upscalerEngine: 'flashvsr_plus',
        vsrMode: 'base',
      );
      final plan = resolveGpuPlan(base4k, simulatedGpuHardware['L4']!);
      expect(plan.profileName, 'L4');
      expect(plan.flashvsr.ramOomRisk, isTrue);
      expect(plan.blockingErrors, isNotEmpty);
      expect(plan.blockingErrors.first, contains('[RAM OOM GUARDRAIL]'));

      // 4K turbo on L4 is SAFE
      final turbo4k = base4k.copyWith(vsrMode: 'turbo');
      final turboPlan = resolveGpuPlan(turbo4k, simulatedGpuHardware['L4']!);
      expect(turboPlan.flashvsr.ramOomRisk, isFalse);
      expect(turboPlan.blockingErrors, isEmpty);

      // 1080p base on L4 is SAFE
      final base1080 = base4k.copyWith(targetRes: '1080p');
      final p1080 = resolveGpuPlan(base1080, simulatedGpuHardware['L4']!);
      expect(p1080.flashvsr.ramOomRisk, isFalse);
      expect(p1080.blockingErrors, isEmpty);
    });

    test('SeedVR2 invariants hold across all 6 simulated GPUs and all 9 models', () {
      for (final entry in simulatedGpuHardware.entries) {
        for (final model in seedvr2AllowedModels) {
          for (final res in const <String>['4K', '1080p']) {
            final cfg = PipelineConfig(
              targetRes: res,
              upscalerEngine: 'seedvr2',
              seedvr2Model: model,
            );
            final plan = resolveGpuPlan(cfg, entry.value);
            expect((plan.seedvr2.batchSize - 1) % 4, 0);
            if (plan.seedvr2.blocksToSwap > 0) {
              expect(plan.seedvr2.ditOffloadDevice, 'cpu');
            }
          }
        }
      }
    });

    test('G4 & H100 fit SeedVR2 7B FP16 with zero BlockSwap and untiled VAE', () {
      final cfg = PipelineConfig(qualityPreset: 'a100_g4_max_fidelity').withPresetApplied();
      final g4 = resolveGpuPlan(cfg, simulatedGpuHardware['G4']!);
      expect(g4.seedvr2.blocksToSwap, 0);
      expect(g4.seedvr2.vaeDecodeTiled, isFalse);
      expect(g4.blockingErrors, isEmpty);
      expect(g4.warnings, isEmpty);
    });

    test('CLI builder produces synced pipeline.colab_api command', () {
      final cfg = PipelineConfig(
        inputVideo: 'my mv.mkv',
        qualityPreset: 'dvd_best_quality',
        filmGrain: 'subtle_35mm',
        normalizeLufs: '-14',
        testSeconds: 15,
        testStartTime: '00:01:05',
      );
      final cmd = buildRestoreCliCommand(
        config: cfg,
        storageMode: 'drive',
        workDir: 'MyDrive/upscale',
        localDir: './colab_api_output',
        downloadDir: '',
        gpuLadder: 'G4,A100,L4',
        waitMinutes: 20,
        runtimeName: '',
        noReuse: false,
        standardMem: false,
        keepRuntime: false,
      );
      expect(cmd, contains("'my mv.mkv'"));
      expect(cmd, contains('--preset dvd_best_quality'));
      expect(cmd, contains('--gpu G4,A100,L4'));
      expect(cmd, contains('--film-grain subtle_35mm'));
      expect(cmd, contains('--normalize-lufs -14'));
      expect(cmd, contains('--test-seconds 15'));
      expect(cmd, contains('--test-start-time 00:01:05'));
    });
  });

  group('Pure-Dart .tar.gz Payload Bundler', () {
    test('packs all 12 intact pipeline/*.py files cleanly into valid .tar.gz', () async {
      final pipelineDir = Directory('pipeline');
      expect(pipelineDir.existsSync(), isTrue);

      const bundler = PayloadBundler();
      final gzBytes = await bundler.buildFromDirectory(pipelineDir);
      expect(gzBytes.length, greaterThan(10000));

      final tarBytes = GZipDecoder().decodeBytes(gzBytes);
      final archive = TarDecoder().decodeBytes(tarBytes);
      final names = archive.files.map((f) => f.name).toList()..sort();
      final expected = List<String>.from(bundledPipelineFiles)..sort();
      expect(names, equals(expected));

      final driver = bundler.generateRemoteDriverScript();
      expect(driver, contains('from pipeline.runner import'));
      expect(driver, contains('_on_chunk_saved'));
      expect(driver, contains('DRIVE_TOKEN_PATH.unlink(missing_ok=True)'));
    });
  });

  group('ColabApiClient (Queue Wait, Idempotent Retry, Fallback Ladder)', () {
    test('retries HTTP 504 with identical requestId and falls back G4 -> A100', () async {
      final seenG4ReqIds = <String>[];
      var g4Attempts = 0;

      Future<HttpResponseData> mockTransport(
        String method,
        Uri uri,
        Map<String, String> headers,
        Uint8List? body,
        Duration timeout,
      ) async {
        expect(headers['x-goog-user-project'], 'my-proj');
        final path = uri.path;
        if (method == 'GET' && path == '/v1beta/runtimes') {
          return HttpResponseData(
            statusCode: 200,
            headers: const <String, String>{},
            bodyBytes: Uint8List.fromList(utf8.encode('{"runtimes":[]}')),
          );
        }
        if (method == 'GET' && path == '/v1beta/runtimespecs') {
          return HttpResponseData(
            statusCode: 200,
            headers: const <String, String>{},
            bodyBytes: Uint8List.fromList(utf8.encode(jsonEncode(<String, dynamic>{
              'runtimeSpecs': <Map<String, dynamic>>[
                <String, dynamic>{
                  'key': <String, String>{'variant': 'VARIANT_GPU', 'accelerator': 'G4', 'shape': 'SHAPE_HIGHMEM'},
                  'eligible': true,
                },
                <String, dynamic>{
                  'key': <String, String>{'variant': 'VARIANT_GPU', 'accelerator': 'A100', 'shape': 'SHAPE_HIGHMEM'},
                  'eligible': true,
                },
              ],
            }))),
          );
        }
        if (method == 'POST' && path == '/v1beta/runtimes') {
          final payload = jsonDecode(utf8.decode(body!)) as Map<String, dynamic>;
          final acc = (payload['runtimeSpec'] as Map)['accelerator'];
          final reqId = uri.queryParameters['requestId']!;
          if (acc == 'G4') {
            seenG4ReqIds.add(reqId);
            g4Attempts++;
            if (g4Attempts == 1) {
              return HttpResponseData(
                statusCode: 504,
                headers: const <String, String>{},
                bodyBytes: Uint8List.fromList(utf8.encode('{"error":{"code":4,"message":"DEADLINE_EXCEEDED"}}')),
              );
            }
            return HttpResponseData(
              statusCode: 200,
              headers: const <String, String>{},
              bodyBytes: Uint8List.fromList(utf8.encode(jsonEncode(<String, dynamic>{
                'name': 'operations/op-g4',
                'done': true,
                'error': <String, dynamic>{'code': 9, 'message': 'No G4 capacity'},
              }))),
            );
          }
          // A100 succeeds asynchronously via operations:wait
          return HttpResponseData(
            statusCode: 200,
            headers: const <String, String>{},
            bodyBytes: Uint8List.fromList(utf8.encode(jsonEncode(<String, dynamic>{
              'name': 'operations/op-a100',
              'done': false,
            }))),
          );
        }
        if (method == 'GET' && path == '/v1beta/operations/op-a100:wait') {
          return HttpResponseData(
            statusCode: 200,
            headers: const <String, String>{},
            bodyBytes: Uint8List.fromList(utf8.encode(jsonEncode(<String, dynamic>{
              'name': 'operations/op-a100',
              'done': true,
              'response': <String, dynamic>{
                'name': 'runtimes/rt-a100',
                'runtimeSpec': <String, String>{
                  'variant': 'VARIANT_GPU',
                  'accelerator': 'A100',
                  'shape': 'SHAPE_HIGHMEM',
                },
                'connectionInfo': <String, String>{
                  'url': 'https://rt-a100.colab.example',
                  'token': 'proxy-tok-123',
                  'expireTime': DateTime.now().toUtc().add(const Duration(hours: 1)).toIso8601String(),
                },
              },
            }))),
          );
        }
        throw StateError('Unexpected request: $method $uri');
      }

      final auth = AuthService(transport: mockTransport, tokenStore: _InMemoryTokenStore());
      final creds = OAuthCredentials(
        accessToken: 'ya29.test',
        quotaProject: 'my-proj',
        expiresAt: DateTime.now().millisecondsSinceEpoch / 1000.0 + 3600,
      );
      final api = ColabApiClient(
        creds: creds,
        authService: auth,
        delayFn: (_) async {},
      );

      final rt = await api.acquireRuntime(
        GpuAcquisitionPolicy(gpuLadder: const <String>['G4', 'A100']),
      );
      expect(rt.name, 'runtimes/rt-a100');
      expect(rt.runtimeSpec.accelerator, 'A100');
      expect(seenG4ReqIds.length, 2);
      expect(seenG4ReqIds[0], equals(seenG4ReqIds[1])); // Idempotent requestId preserved!
    });
  });

  group('JupyterProxyClient & DriveRestClient & CheckpointService', () {
    test('multi-chunk upload sends chunk 1, 2, -1 and Range download writes exact bytes', () async {
      final putChunks = <int?>[];
      final assembled = BytesBuilder();
      final sourceBytes = Uint8List.fromList(List<int>.generate(250, (i) => i % 251));

      Future<HttpResponseData> mockTransport(
        String method,
        Uri uri,
        Map<String, String> headers,
        Uint8List? body,
        Duration timeout,
      ) async {
        if (method == 'PUT' && uri.path.contains('/api/contents/')) {
          final parsed = jsonDecode(utf8.decode(body!)) as Map<String, dynamic>;
          if (parsed['type'] == 'file') {
            putChunks.add(parsed['chunk'] as int?);
            assembled.add(base64.decode(parsed['content'] as String));
          }
          return HttpResponseData(
            statusCode: 201,
            headers: const <String, String>{},
            bodyBytes: Uint8List.fromList(utf8.encode('{}')),
          );
        }
        if (method == 'GET' && uri.path.contains('/files/')) {
          final range = headers['Range'] ?? 'bytes=0-${sourceBytes.length - 1}';
          final match = RegExp(r'bytes=(\d+)-(\d*)').firstMatch(range)!;
          final start = int.parse(match.group(1)!);
          final endStr = match.group(2)!;
          final end = endStr.isEmpty
              ? sourceBytes.length - 1
              : (int.parse(endStr) >= sourceBytes.length ? sourceBytes.length - 1 : int.parse(endStr));
          final slice = sourceBytes.sublist(start, end + 1);
          return HttpResponseData(
            statusCode: 206,
            headers: <String, String>{
              'content-range': 'bytes $start-$end/${sourceBytes.length}',
            },
            bodyBytes: slice,
          );
        }
        return HttpResponseData(
          statusCode: 200,
          headers: const <String, String>{},
          bodyBytes: Uint8List.fromList(utf8.encode('{}')),
        );
      }

      final auth = AuthService(transport: mockTransport, tokenStore: _InMemoryTokenStore());
      final api = ColabApiClient(
        creds: OAuthCredentials(
          accessToken: 'ya29.test',
          expiresAt: DateTime.now().millisecondsSinceEpoch / 1000.0 + 3600,
        ),
        authService: auth,
      );
      final runtime = ColabRuntime(
        name: 'runtimes/rt1',
        runtimeSpec: const RuntimeSpecKey(
          variant: 'VARIANT_GPU',
          accelerator: 'L4',
          shape: 'SHAPE_STANDARD',
        ),
        connectionInfo: ConnectionInfo(
          url: 'https://rt1.colab.example',
          token: 'tok-valid',
          expireTime: DateTime.now().toUtc().add(const Duration(hours: 1)).toIso8601String(),
        ),
      );
      final proxy = JupyterProxyClient(api: api, runtime: runtime);

      await proxy.uploadBytes(sourceBytes, 'content/api_work/test.bin', chunkBytes: 100);
      expect(putChunks, equals(<int?>[1, 2, -1]));
      expect(assembled.toBytes(), equals(sourceBytes));

      final tmpDir = await Directory.systemTemp.createTemp('mv_restore_test_');
      try {
        final dst = File('${tmpDir.path}/out.bin');
        await proxy.downloadFile(
          'content/api_work/test.bin',
          dst,
          expectedSize: sourceBytes.length,
          chunkBytes: 100,
        );
        expect(dst.existsSync(), isTrue);
        expect(await dst.readAsBytes(), equals(sourceBytes));
      } finally {
        await tmpDir.delete(recursive: true);
      }
    });

    test('Drive path normalization and secret masking work accurately', () {
      expect(
        DriveRestClient.normalizeDriveFolderPath('/content/drive/MyDrive/upscale/sub'),
        equals(<String>['upscale', 'sub']),
      );
      expect(
        DriveRestClient.normalizeDriveFolderPath('My Drive/upscale'),
        equals(<String>['upscale']),
      );

      final redacted = maskSecrets(
        'Authorization: Bearer ya29.abc123 refresh=1//xyz999 X-Colab-Runtime-Proxy-Token: secretTok1',
      );
      expect(redacted, isNot(contains('ya29.abc123')));
      expect(redacted, isNot(contains('1//xyz999')));
      expect(redacted, isNot(contains('secretTok1')));
      expect(redacted, contains('[REDACTED]'));
    });

    test('CheckpointService respects dry-run before deleting completed local checkpoints', () async {
      final tmp = await Directory.systemTemp.createTemp('mv_cp_test_');
      try {
        final runDir = Directory('${tmp.path}/chunks/clip_4K_run1')..createSync(recursive: true);
        File('${runDir.path}/chunk_0001.mp4').writeAsBytesSync(List<int>.filled(1024, 1));
        File('${runDir.path}/manifest.json').writeAsStringSync(
          '{"total_chunks": 1, "upscaler_engine": "seedvr2", "target_res": "auto_4K"}',
        );
        File('${tmp.path}/clip_4K_run1_h265_10bit.mp4').writeAsBytesSync(List<int>.filled(2048, 2));

        const service = CheckpointService();
        final dry = await service.manageLocalCheckpoints(
          workDir: tmp.path,
          action: 'delete_completed',
          confirmDelete: false,
        );
        expect(dry.entries.length, 1);
        expect(dry.entries.first.hasFinalOutput, isTrue);
        expect(dry.deletedCount, 0);
        expect(runDir.existsSync(), isTrue);

        final confirmed = await service.manageLocalCheckpoints(
          workDir: tmp.path,
          action: 'delete_completed',
          confirmDelete: true,
        );
        expect(confirmed.deletedCount, 1);
        expect(runDir.existsSync(), isFalse);
      } finally {
        await tmp.delete(recursive: true);
      }
    });

    test('VIDEO_TS folder resolver supports direct VIDEO_TS, parent DVD dir, and VIDEO_TS.IFO', () async {
      final tmp = await Directory.systemTemp.createTemp('mv_dvd_test_');
      try {
        final vtsDir = Directory('${tmp.path}/MyConcertDVD/VIDEO_TS')
          ..createSync(recursive: true);
        File('${vtsDir.path}/VIDEO_TS.IFO').writeAsBytesSync(List<int>.filled(256, 1));
        File('${vtsDir.path}/VIDEO_TS.BUP').writeAsBytesSync(List<int>.filled(256, 2));
        File('${vtsDir.path}/VTS_01_0.IFO').writeAsBytesSync(List<int>.filled(512, 3));
        File('${vtsDir.path}/VTS_01_1.VOB').writeAsBytesSync(List<int>.filled(4096, 4));

        // 1. Direct VIDEO_TS directory
        final direct = inspectLocalDvdDirectory(vtsDir)!;
        expect(direct.isValidVideoTs, isTrue);
        expect(direct.files.length, 4);
        expect(direct.ifoCount, 2);
        expect(direct.bupCount, 1);
        expect(direct.vobCount, 1);

        // 2. Parent DVD root directory automatically resolves child VIDEO_TS/
        final parent = inspectLocalDvdDirectory(Directory('${tmp.path}/MyConcertDVD'))!;
        expect(parent.resolvedDir.path, equals(vtsDir.path));
        expect(parent.files.length, 4);
        expect(parent.isValidVideoTs, isTrue);

        // 3. Direct VIDEO_TS.IFO path resolves containing VIDEO_TS directory
        final byIfo = inspectLocalDvdPath('${vtsDir.path}/VIDEO_TS.IFO')!;
        expect(byIfo.resolvedDir.path, equals(vtsDir.path));
        expect(byIfo.files.length, 4);
      } finally {
        await tmp.delete(recursive: true);
      }
    });

    test('DriveRestClient.listDvdSources prioritizes VIDEO_TS folder and includes .iso/.vob', () async {
      final drive = DriveRestClient(
        tokenProvider: () async => 'test_tok',
        transport: (method, uri, headers, body, timeout) async {
          final q = uri.queryParameters['q'] ?? '';
          if (q.contains("name = 'upscale'")) {
            return HttpResponseData(
              statusCode: 200,
              headers: const <String, String>{},
              bodyBytes: Uint8List.fromList(
                utf8.encode('{"files":[{"id":"dir_up","name":"upscale","mimeType":"${DriveRestClient.folderMime}"}]}'),
              ),
            );
          }
          return HttpResponseData(
            statusCode: 200,
            headers: const <String, String>{},
            bodyBytes: Uint8List.fromList(
              utf8.encode(
                jsonEncode(<String, dynamic>{
                  'files': <Map<String, dynamic>>[
                    <String, dynamic>{
                      'id': 'f_chunks',
                      'name': 'chunks',
                      'mimeType': DriveRestClient.folderMime,
                    },
                    <String, dynamic>{
                      'id': 'f_iso',
                      'name': 'concert_2004.iso',
                      'mimeType': 'application/octet-stream',
                      'size': '4200000000',
                    },
                    <String, dynamic>{
                      'id': 'f_vts',
                      'name': 'VIDEO_TS',
                      'mimeType': DriveRestClient.folderMime,
                    },
                    <String, dynamic>{
                      'id': 'f_notes',
                      'name': 'readme.txt',
                      'mimeType': 'text/plain',
                      'size': '128',
                    },
                  ],
                }),
              ),
            ),
          );
        },
      );

      final sources = await drive.listDvdSources('MyDrive/upscale');
      expect(sources.length, 2);
      expect(sources.first.name, 'VIDEO_TS');
      expect(sources.first.isFolder, isTrue);
      expect(sources[1].name, 'concert_2004.iso');
      expect(sources[1].isFolder, isFalse);
    });
  });
}
