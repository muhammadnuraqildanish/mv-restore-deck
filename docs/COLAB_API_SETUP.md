# Google Colab Public API Setup Guide (`v2.2.0`)

When Google Colab's browser UI rejects GPU connections under peak load, the official **Colab Public API** (`colaboratory.googleapis.com/v1beta`) is far more dependable:
- **`POST /v1beta/runtimes` + `operations:wait`** keeps your GPU allocation queued server-side (and idempotently reattaches with a UUID4 `requestId` instead of giving up on transient timeouts).
- **GPU Priority Fallback Ladders** (`--gpu G4,H100,A100,L4`) automatically query your account's eligible specs (`runtimespecs.list`) and acquire the best available GPU with polite backoff.
- **100% Pure Python 3.10+ Standard Library** — runs natively on Windows, macOS, Linux, and Android (Termux) with zero `pip install` packages required.

---

## 1. One-Time Google Cloud & OAuth Setup (3 Minutes)

### Step 1 — Enable the APIs in Google Cloud
1. Open [Google Cloud Console](https://console.cloud.google.com/) and create (or select) a free Google Cloud project.
2. Go to **APIs & Services → Library** and enable:
   - **Colaboratory API** (`colaboratory.googleapis.com`) — *required*
   - **Google Drive API** (`drive.googleapis.com`) — *recommended for `--storage drive` datacenter-speed file transfers*
3. Note your **Project ID** (for example `my-colab-restorer-12345`). This is passed as `x-goog-user-project` (`--quota-project`).

### Step 2 — One-Time Colab Terms Check
Open [https://colab.research.google.com/](https://colab.research.google.com/) at least once while signed into the same Google account. Skipping this can cause initial HTTP `503` responses from the Colab Public API.

### Step 3 — Authenticate (Choose Option A or Option B)

#### Option A: Built-in Browser OAuth 2.0 PKCE *(Recommended — No `gcloud` Required)*
1. In Google Cloud Console, go to **APIs & Services → OAuth consent screen**, pick **External**, and add your Google email under **Test users**.
2. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID → Desktop app**.
3. Download the JSON file (`client_secret.json`).
4. Sign in via **either** the Web GUI or CLI:
   - **MV Restore Deck Web GUI:** Open the **Colab API & Runtimes** tab → load `client_secret.json` → enter your Quota Project ID → click **Start Browser OAuth Sign-In**.
   - **CLI:**
     ```bash
     python -m pipeline.colab_api auth \
       --client-secrets client_secret.json \
       --quota-project YOUR_PROJECT_ID
     ```
5. Your refresh token is saved locally on your device with strict `0600` file permissions and **never leaves your machine**.

#### Option B: `gcloud` Application Default Credentials (ADC)
If you already use Google Cloud CLI:
```bash
gcloud auth application-default login \
  --scopes=openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory,https://www.googleapis.com/auth/drive
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
```
Then pass `--auth adc --quota-project YOUR_PROJECT_ID` (or click **Verify gcloud ADC** in the Web GUI).

---

## 2. Verify Eligibility & Queue for a GPU

```bash
# Check auth status and setup checklist
python -m pipeline.colab_api setup

# Inspect your Colab tier (Free / Pro / Pro+ / Pay-As-You-Go) and eligible GPUs
python -m pipeline.colab_api specs

# Queue for the best available GPU on your ladder (up to 15 minutes)
python -m pipeline.colab_api acquire --gpu G4,H100,A100,L4 --wait-minutes 15

# List active runtimes (includes browser attach URL & proxy token TTL)
python -m pipeline.colab_api runtimes
```

---

## 3. Storage Modes (`drive` vs `local`)

| Feature | `--storage drive` *(Default)* | `--storage local` |
| :--- | :--- | :--- |
| **Transfer path** | Google Drive REST API v3 directly between Drive (`MyDrive/upscale`) and the Colab VM at datacenter speed | Chunked `24 MB` Jupyter HTTP upload from your PC/phone + Range download back to `--local-dir` |
| **Resume checkpoints** | `MyDrive/upscale/chunks/` — **100% interchangeable** with `combo_b_video_pipeline.ipynb` | `<local-dir>/chunks/` — every finished `chunk_XXXX.mp4` is synced locally immediately after completion |
| **Security model** | Only a short-lived Drive access token is bridged to `/content/.drive_access_token` (refreshed every ~40 min and wiped on exit); refresh token stays strictly local | Zero Google Drive scope required |
| **Optional PC copy** | Add `--download-dir ./outputs` to also download final masters locally | Always downloads final masters to `--local-dir` |

---

## 4. Essential CLI Reference

*(Works identically with `python -m pipeline.colab_api ...`, `python colab_api_run.py ...`, or `mv_restore_deck.pyz cli ...`.)*

```bash
# List videos in Google Drive (no GPU needed)
python -m pipeline.colab_api drive-ls --work-dir MyDrive/upscale

# Run 4K restoration on Drive video #1 with GPU fallback ladder
python -m pipeline.colab_api run \
  --storage drive \
  --input 1 \
  --preset dvd_best_quality \
  --gpu G4,H100,A100,L4 \
  --wait-minutes 20

# Run directly from a local video file with subtle 35mm film grain & -14 LUFS loudnorm
python -m pipeline.colab_api run \
  --storage local \
  --input ./my_mv.mkv \
  --local-dir ./restored_out \
  --preset 4k_fast_turbo \
  --film-grain subtle_35mm \
  --normalize-lufs -14 \
  --gpu L4,A100,G4

# Run pre-restore / finishing tools on cheap CPU High-RAM (--gpu NONE)
python -m pipeline.colab_api tool source --storage drive --input 1 --action auto_fix_all --gpu NONE
python -m pipeline.colab_api tool mv --storage drive --input auto_latest_prepped --params-json '{"action":"apply_cleanup","preset":"vhs_analog_tape"}' --gpu NONE
python -m pipeline.colab_api tool audio --storage drive --input 1 --params-json '{"audio_mode":"aac_320k","normalize_lufs":"-14"}' --gpu NONE

# Re-attach to a long-running remote job if your laptop slept or terminal closed
python -m pipeline.colab_api attach latest

# Emergency stop — immediately delete ALL active Colab runtimes to halt compute-unit burn
python -m pipeline.colab_api stop --all
```

---

## 5. Safe Auto-Disconnect Guarantee

By default (`--keep-runtime` omitted), `mv-restore-deck` calls `DELETE /v1beta/{runtime}` **only after verifying** that every expected final output file has been persisted on Google Drive (in `drive` mode) or downloaded with verified byte count to your device (in `local` mode). If persistence verification fails, the runtime is **preserved** so you never lose completed work.
