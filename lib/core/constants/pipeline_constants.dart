/// Authoritative constants mirroring `pipeline/config.py`, `pipeline/gpu.py`,
/// `pipeline/colab_api.py`, `pipeline/mv_tools.py`, `pipeline/dvd_tools.py`,
/// and `pipeline/web_gui.py` (v2.2.1 -> v3.0.0 exact parity).
library;

const String appVersion = '3.1.0';
const String appDisplayName = 'MV Restore Deck';

// ---------------------------------------------------------------------------
// Google Colab Public API, OAuth 2.0, and Drive REST v3 Endpoints
// ---------------------------------------------------------------------------

const String colabApiBase = 'https://colaboratory.googleapis.com';
const String colabWebDomain = 'https://colab.research.google.com';
const String driveApiBase = 'https://www.googleapis.com/drive/v3';
const String driveUploadBase = 'https://www.googleapis.com/upload/drive/v3';
const String oauthAuthUrl = 'https://accounts.google.com/o/oauth2/v2/auth';
const String oauthTokenUrl = 'https://oauth2.googleapis.com/token';
const String oauthTokenInfoUrl = 'https://oauth2.googleapis.com/tokeninfo';

const String colabScope = 'https://www.googleapis.com/auth/colaboratory';
const String colabReadonlyScope =
    'https://www.googleapis.com/auth/colaboratory.readonly';
const String driveScope = 'https://www.googleapis.com/auth/drive';
const String emailScope = 'https://www.googleapis.com/auth/userinfo.email';

const List<String> defaultOAuthScopes = <String>[
  colabScope,
  driveScope,
  emailScope,
];

const String androidOAuthDeepLink = 'mvrestoredeck://oauth-done';

// ---------------------------------------------------------------------------
// Transfer Chunk Sizes & Remote VM Paths
// ---------------------------------------------------------------------------

/// Safe upload piece size (Jupyter proxy caps at 50 MB; base64 adds ~33%).
const int defaultJupyterChunkBytes = 24 * 1024 * 1024;
const int defaultJupyterDownloadChunkBytes = 32 * 1024 * 1024;
const int defaultDriveChunkBytes = 16 * 1024 * 1024;

const String remoteBundleRel = 'content/video_pipeline_bundle.tar.gz';
const String remoteJobJsonRel = 'content/video_pipeline_job.json';
const String remoteDriverRel = 'content/video_pipeline_remote_driver.py';
const String remoteLogRel = 'content/video_pipeline_job.log';
const String remoteStatusRel = 'content/video_pipeline_job_status.json';
const String remoteDriveTokenRel = 'content/.drive_access_token';
const String remoteWorkRoot = '/content/api_work';

/// Exact 12 Python modules bundled as Flutter assets and packed into `.tar.gz`.
const List<String> bundledPipelineFiles = <String>[
  'pipeline/__init__.py',
  'pipeline/colab_api.py',
  'pipeline/config.py',
  'pipeline/dvd_tools.py',
  'pipeline/encoding.py',
  'pipeline/gpu.py',
  'pipeline/interpolators.py',
  'pipeline/media_tools.py',
  'pipeline/mv_tools.py',
  'pipeline/runner.py',
  'pipeline/upscalers.py',
  'pipeline/web_gui.py',
];

// ---------------------------------------------------------------------------
// File Extensions
// ---------------------------------------------------------------------------

const Set<String> videoExtensions = <String>{
  '.mp4',
  '.mkv',
  '.mov',
  '.avi',
  '.webm',
  '.m4v',
  '.mpg',
  '.mpeg',
  '.vob',
  '.ts',
  '.m2ts',
  '.mts',
  '.wmv',
  '.flv',
};

const Set<String> audioExtensions = <String>{
  '.flac',
  '.wav',
  '.m4a',
  '.aac',
  '.mp3',
  '.ac3',
  '.ogg',
  '.opus',
};

const Set<String> dvdExtensions = <String>{
  '.iso',
  '.img',
  '.vob',
  '.ifo',
  '.bup',
  '.mkv',
  '.mpg',
  '.mpeg',
};

// ---------------------------------------------------------------------------
// Pipeline & Tool Option Enumerations (100% Parity with v2.2.1)
// ---------------------------------------------------------------------------

const List<String> targetResOptions = <String>[
  'auto_4K',
  'auto_1080p',
  '4K',
  '1080p',
  '4K_4:3',
  '1080p_4:3',
];

const List<String> qualityPresetOptions = <String>[
  'custom',
  'dvd_best_quality',
  '4k_fast_turbo',
  '1080p_balanced',
  'a100_g4_max_fidelity',
];

const List<String> upscalerEngineOptions = <String>[
  'flashvsr_plus',
  'seedvr2',
];

const List<String> vsrModeOptions = <String>['turbo', 'base', 'v1'];
const List<int> temporalCompressionOptions = <int>[4, 2, 1];

const List<String> seedvr2Fp16Models = <String>[
  'seedvr2_ema_7b_sharp_fp16.safetensors',
  'seedvr2_ema_7b_fp16.safetensors',
  'seedvr2_ema_3b_fp16.safetensors',
];

const List<String> seedvr2Fp8AndGgufModels = <String>[
  'seedvr2_ema_3b_fp8_e4m3fn.safetensors',
  'seedvr2_ema_3b-Q8_0.gguf',
  'seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors',
  'seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors',
  'seedvr2_ema_7b_sharp-Q4_K_M.gguf',
  'seedvr2_ema_7b-Q4_K_M.gguf',
];

const List<String> seedvr2AllowedModels = <String>[
  ...seedvr2Fp8AndGgufModels,
  ...seedvr2Fp16Models,
];

const List<String> seedvr2ColorCorrectionOptions = <String>[
  'lab',
  'wavelet',
  'wavelet_adaptive',
  'hsv',
  'adain',
  'none',
];

const List<String> interpEngineOptions = <String>['gimm_vfi', 'rife'];
const List<int> interpMultiOptions = <int>[1, 2, 4];

const List<String> exportFormatOptions = <String>[
  'h265_10bit',
  'h264_compat',
  'prores_422_hq',
];

const List<String> audioModeOptions = <String>[
  'copy_original',
  'aac_256k',
  'aac_320k',
];

const List<String> filmGrainOptions = <String>[
  'none',
  'subtle_35mm',
  'medium_35mm',
  'heavy_35mm',
];

const List<String> loudnormOptions = <String>['off', '-14', '-16', '-23'];

const List<String> gpuProfileOptions = <String>[
  'auto',
  'L4',
  'A100_40GB',
  'A100_80GB',
  'H100',
  'G4',
  'T4',
];

const List<String> colabGpuAccelerators = <String>[
  'G4',
  'H100',
  'A100',
  'L4',
  'T4',
];

const List<String> defaultGpuFallbackOrder = <String>[
  'G4',
  'A100',
  'L4',
  'H100',
  'T4',
];

const List<String> budgetGpuFallbackOrder = <String>[
  'L4',
  'T4',
  'A100',
  'G4',
];

const List<String> storageModeOptions = <String>['drive', 'local'];
const List<String> authModeOptions = <String>['auto', 'oauth2', 'adc', 'env'];
const List<String> remoteToolOptions = <String>[
  'source',
  'mv',
  'dvd',
  'compare',
  'audio',
  'checkpoints',
];

// Tool 0 — DVD Ripper
const List<String> dvdActionOptions = <String>[
  'inspect_only',
  'extract_mkv',
  'extract_and_split_chapters',
  'split_chapters',
  'remux_fix_timestamps',
];
const List<String> dvdBackendOptions = <String>[
  'auto',
  'ffmpeg_dvdvideo',
  'makemkv',
  'vob_concat',
];
const List<String> dvdContainerOptions = <String>['mkv', 'mp4'];

// Tool 1 — 720x480 & Source Fix
const List<String> sourceActionOptions = <String>[
  'inspect_only',
  'auto_fix_all',
  'ivtc_tff',
  'ivtc_bff',
  'deinterlace_tff_2x',
  'deinterlace_bff_2x',
  'deinterlace_tff_1x',
  'deinterlace_bff_1x',
  'crop_square_only',
];

// Tool 2 — MV Cleanup & QC
const List<String> mvActionOptions = <String>[
  'apply_cleanup',
  'cadence_diagnostic',
  'logo_grid',
  'broadcast_levels_qc',
  'detect_slate',
  'trim_slate',
];
const List<String> mvPresetOptions = <String>[
  'dvd_mpeg2_cleanup',
  'vhs_analog_tape',
  'digibeta_broadcast',
  'tv_rip_delogo',
  'low_bitrate_web_vcd',
  'custom',
];
const List<String> broadcastLevelOptions = <String>[
  'none',
  'ntsc_pedestal_7_5_ire',
  'full_to_limited',
  'limited_to_full',
];
const List<String> deblockOptions = <String>['none', 'weak', 'strong'];
const List<String> denoiseStrengthOptions = <String>[
  'none',
  'light',
  'medium',
  'strong',
];

// Tool 3 — Compare
const List<String> compareModeOptions = <String>[
  'side_by_side',
  'split_wipe',
  'stacked',
];

// Checkpoints
const List<String> checkpointActionOptions = <String>[
  'list',
  'delete_one',
  'delete_completed',
  'delete_all',
];

// 3-Step GCP Setup Guide (mirrored from pipeline/colab_api.py)
const String colabSetupGuideText = '''
========================================================================
GOOGLE COLAB PUBLIC API — 3-STEP SETUP (ANDROID / WINDOWS / MACOS / LINUX)
========================================================================
1. Enable the official Colab API (and Drive API for Drive storage mode)
   in a free Google Cloud project (https://console.cloud.google.com/):
     gcloud services enable colaboratory.googleapis.com drive.googleapis.com --project YOUR_PROJECT_ID
   (Or enable 'Colaboratory API' and 'Google Drive API' in Cloud Console -> APIs & Services.)

2. First-time account check (prevents HTTP 503):
   Open https://colab.research.google.com/ once in your browser with the same
   Google account so Colab Terms of Service are accepted.

3. Authenticate (pick EITHER Option A or Option B):
   Option A — Built-in OAuth 2.0 PKCE (Recommended, works on Android & Desktop with ZERO gcloud):
     a) Cloud Console -> APIs & Services -> Credentials -> Create Credentials ->
        OAuth client ID -> Desktop app -> Download JSON (client_secret.json).
        (Under OAuth consent screen, add yourself as a Test User or publish.)
     b) Load client_secret.json below and tap "Sign In with Google (PKCE)".

   Option B — Reuse gcloud Application Default Credentials (Desktop ADC):
     gcloud auth application-default login \\
       --scopes=openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory,https://www.googleapis.com/auth/drive
     gcloud auth application-default set-quota-project YOUR_PROJECT_ID
========================================================================''';
