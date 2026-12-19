# Local Voice

**Local text-to-speech for macOS.** Read web pages and documents aloud using a high-quality TTS engine that runs entirely on your machine. Your text never leaves your computer.

## What You Get

- **Chrome Extension** — select text on any web page and hear it read aloud
- **Desktop App** — paste text or drop a file, listen, and export MP3s

Both use the same local service. [Kokoro](https://github.com/hexgrad/kokoro) is the default for English and Spanish. [Piper](https://github.com/rhasspy/piper) provides Russian. Apple Silicon Macs can also use [Caramel-2 by Cloudy](https://cloudy.so/caramel) for English speech with selectable tones and live MP3 playback.

## Install

### Omarchy x86_64

See the [Omarchy installation guide](docs/omarchy-install.md) for the local Arch package, service, model setup, panel widget, and shortcuts.

### Mac Desktop App

1. Download the latest `.dmg` from [GitHub Releases](https://github.com/majesticlabs/local-voice/releases)
2. Open the `.dmg` and drag **Local Voice Desktop** to Applications
3. On first launch, macOS may warn about an unidentified developer because the app is not notarized yet. Right-click the app, choose **Open**, then click **Open** in the dialog.

If Finder still refuses to launch the app after you approve it, clear the quarantine flag and try again:

```bash
xattr -dr com.apple.quarantine "/Applications/Local Voice Desktop.app"
```

The desktop app bundles the TTS service and starts it automatically. You still need these on your system:

- [uv](https://docs.astral.sh/uv/) — `brew install uv`
- [ffmpeg](https://formulae.brew.sh/formula/ffmpeg) — `brew install ffmpeg`

On launch, the desktop app checks the local engine runtime and `ffmpeg` availability up front. Homebrew installs in `/opt/homebrew/bin` and `/usr/local/bin` are detected automatically and written into the app settings. If your `ffmpeg` binary lives somewhere unusual, you can override it in the desktop app with the optional `ffmpeg path` setting.

### Chrome Extension

Install from the [Chrome Web Store](https://chromewebstore.google.com/) (search "Local Voice Reader"), or load manually:

1. Open `chrome://extensions/`
2. Enable **Developer mode** (top right)
3. Click **Load unpacked** and select the `extension/` directory

The extension requires the TTS service running locally — either through the desktop app or started manually (see [Development](#development) below).

## Usage

### Desktop App

1. Launch **Local Voice Desktop**
2. Open **Models** and download a voice pack if you haven't installed one yet
3. Paste text or drop a `.md` / `.txt` file
4. Choose a voice and speed, then click **Speak**
5. Use **Download MP3** to export

Enable **Server mode** to expose the API to other devices on your local network (with a clear warning).

### Optional Caramel-2 voices

Caramel-2 requires Apple Silicon, macOS 14 or later, and the [MLX runtime](https://pypi.org/project/mlx/0.32.5/) included in compatible builds. The two voices share one **2.39 GB** download. The desktop app verifies the five [model files](https://huggingface.co/naklecha/caramel-2/tree/c9d3330b16626cbbf49339387c67386326aed792) before enabling either voice. Speech runs locally and works offline after setup.

1. Open **Models** in the desktop app.
2. Select **English · Caramel-2 by Cloudy**.
3. Click **Download / retry** and confirm the transfer.
4. Select **Caramel 2 Female** or **Caramel 2 Male** in the desktop app or extension.
5. Choose **Normal**, **Thinking**, **Happy**, **Excited**, **Serious**, or **Shout** under **Tone**.

Keep the default `LV_ENGINE=kokoro` setting. The service routes by voice ID. The tone control appears only for voices that support it. Use **Models → Remove selected** to remove the pack after playback stops.

### Chrome Extension

| Action | How |
|--------|-----|
| Read selected text | Select text, right-click, choose **Read aloud with Local Voice** |
| Keyboard shortcut | Select text, press `Ctrl+Shift+S` (Mac: `^+Shift+S`) |
| Stop playback | `Ctrl+Shift+X` or click Stop in the popup |
| Change voice, tone or speed | Click the extension icon |

**Reading modes:**

| Mode | Behavior |
|------|----------|
| **Selection** | Reads highlighted text. Falls back to nearest paragraph, then article. |
| **Block** | Reads the paragraph or container around your cursor. |
| **Article** | Extracts and reads the main content of the page. |

## Voices

| Voice | Language | Gender |
|-------|----------|--------|
| Bella | English | Female |
| Sarah | English | Female |
| Adam | English | Male |
| Michael | English | Male |
| Emma | English (British) | Female |
| George | English (British) | Male |
| Caramel 2 Female (optional) | English | Female |
| Caramel 2 Male (optional) | English | Male |
| Dora | Spanish | Female |
| Alex | Spanish | Male |
| Santa | Spanish | Male |
| Dmitri | Russian | Male |

## Configuration

The desktop app and extension each remember their own voice, tone and speed settings.

Override service defaults in `config.yml` or with environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `LV_HOST` | `127.0.0.1` | Bind address |
| `LV_PORT` | `5517` | Port |
| `LV_ENGINE` | `kokoro` | TTS engine |
| `LV_VOICE` | `af_bella` | Default voice |
| `LV_MAX_INPUT` | `50000` | Max text length per synthesis call (applied per chunk for streaming and export) |
| `LV_MODELS_DIR` | `service/artifacts/models` | Verified voice assets. The desktop app uses its own app data directory. |
| `LV_FFMPEG_PATH` | unset | Advanced override for standalone service runs when `ffmpeg` is installed outside standard PATH / Homebrew locations |

## Architecture

```
Chrome Extension / Desktop App        Python Service (localhost:5517)
┌────────────────────────────────┐    ┌──────────────────────────┐
│ Extension                      │    │  FastAPI                 │
│  - content script              │    │  ┌────────────────────┐  │
│  - background worker           │───▶│  │ /synthesize        │  │
│  - offscreen audio player      │    │  │ /stream            │  │
├────────────────────────────────┤    │  │ /export            │  │
│ Desktop app (Tauri)            │───▶│  │ /preprocess        │  │
│  - file upload / paste         │    │  │ /voices            │  │
│  - playback / download         │    │  │ /health            │  │
│  - server mode toggle          │    │  └────────┬───────────┘  │
└────────────────────────────────┘    │           │              │
                                      │  ┌────────▼───────────┐  │
                                      │  │ Voice router       │  │
                                      │  └────────────────────┘  │
                                      └──────────────────────────┘
```

Kokoro and Piper use `/synthesize` for up to 800 characters and a queue of `/stream` chunks for longer text. The 50,000-character limit applies per synthesis call or document chunk. Caramel-2 uses individual sentences of up to 220 characters and streams MP3 even for short text.

### Live MP3 API

`GET /voices` lists available voices and supported `tones`. A client can send this JSON to `POST /stream` to play a Caramel-2 voice as it generates audio.

```json
{"text":"Welcome back! How was your trip?","voice":"caramel-2-female","tone":"happy","rate":1.0,"format":"mp3","live":true}
```

The response includes a `job_id` and a relative `live_url`. Play that URL immediately. The service sends [streaming audio](https://fastapi.tiangolo.com/advanced/custom-response/#streamingresponse) from one continuous encoder. The regular `chunks[0].url` returns HTTP 425 until the MP3 is complete. Pass the `job_id` to `POST /export` to save the recording or `POST /stop` to cancel it. If supplied, `session_id` must be unique and contain 1–255 ASCII letters, digits, underscores or hyphens.

Requests without `live`, WAV requests and other engines keep the chunk queue. The same voice and tone work with `/synthesize` and text-based `/export`. Caramel-2 outputs 48 kHz mono audio. MP3 and [speed changes](https://ffmpeg.org/ffmpeg-filters.html#atempo) from 0.5× to 2× use FFmpeg.

The [Caramel-2 inference code](https://github.com/naklecha/caramel-2/blob/f44268ee688ffb1d857c65905e0e35a5e5dd30f8/caramel.py) was adapted from [Cloudy](https://cloudy.so) under [Apache 2.0](service/third_party/caramel2/LICENSE). See the [upstream notice](service/third_party/caramel2/NOTICE).

## Development

### Prerequisites

- macOS (Apple Silicon recommended)
- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- [ffmpeg](https://formulae.brew.sh/formula/ffmpeg)
- Chrome or Chromium-based browser
- Rust toolchain + Node.js (for desktop app builds)

### Setup

```bash
git clone https://github.com/majesticlabs/local-voice.git
cd local-voice
uv sync
```

### Run the service standalone

```bash
./run.sh
# Verify: curl http://127.0.0.1:5517/health
```

### Run the desktop app in dev mode

```bash
npx @tauri-apps/cli dev
```

This launches the Tauri window and starts the Python service as a sidecar. Don't run `./run.sh` separately.

### Build the desktop app

```bash
./build.sh
# Or build the signed app plus a DMG:
./build.sh --bundles dmg
```

`build.sh` prepares the bundled Python runtime, builds the Tauri app, clears extended attributes, seals the `.app`, and optionally creates a DMG from the signed app. Apple Silicon builds use [uv's macOS wheel target](https://docs.astral.sh/uv/reference/cli/#uv-sync--python-platform) to bundle the macOS 14 MLX runtime even on newer build machines.

Output: `src-tauri/target/release/bundle/macos/Local Voice Desktop.app`

### Adding a TTS engine

1. Create `service/providers/your_engine.py` implementing the `TTSProvider` ABC
2. Add a branch in `service/app.py:get_provider()`
3. Set `LV_ENGINE=your_engine`

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Red dot in extension popup | TTS service isn't running — launch the desktop app or run `./run.sh` |
| No audio output | Launch the desktop app and check the startup warning. Homebrew installs under `/opt/homebrew/bin` and `/usr/local/bin` are detected automatically; for custom installs, set the optional `ffmpeg path` in app settings. |
| "No readable text found" | Select text first, or switch to Article mode |
| Extension not loading | Ensure you selected the `extension/` directory, not the project root |
| Kokoro import error | Run `uv sync` to reinstall dependencies |
| macOS says the app is from an unidentified developer | Right-click → Open → Open |
| macOS still refuses to launch after approval | `xattr -dr com.apple.quarantine "/Applications/Local Voice Desktop.app"` |
| macOS says the app is damaged | Delete that copy and download the latest release. Current release builds are sealed before packaging, so the expected warning is the unidentified-developer prompt, not a damaged-app error. |

## Legal

- [MIT License](./LICENSE)
- [Privacy Policy](./PRIVACY.md) — we collect nothing
- [Terms of Service](./TERMS.md)

---

[majesticlabs.dev](https://majesticlabs.dev) · Majestic Labs LLC · Austin, TX
