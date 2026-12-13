# Deck Generator

Deck Generator is a Windows-friendly, JSON-driven presentation and narrated video tool. It creates:

- Interactive HTML slide decks.
- 1080p or 4K MP4 videos with synchronized narration.
- SRT subtitle files.
- MP4 chapter markers and a YouTube timestamp list.
- Optional multi-page PDF and per-slide PNG exports.
- Per-deck audio, frame, clip, and manifest files.

The application uses Chromium for deterministic slide rendering and FFmpeg for audio conversion and final video assembly.

## Features

- JSON-based slides with cards, chains, comparisons, chats, code, diagrams, hubs, stats, chips, and text.
- Multiple templates and palettes.
- Custom color overrides in the UI.
- Reveal, full-motion, and still rendering modes.
- Narration generated with:
  - Microsoft Edge TTS
  - ElevenLabs
  - Google Gemini TTS
- Configurable Gemini voice names and speaking styles.
- Cached narration to avoid resynthesizing unchanged audio.
- Generated subtitles with narration timing.
- Windows GUI and command-line interfaces.

## Project layout

| Path | Purpose |
| --- | --- |
| `ui.py` | Desktop GUI for creating HTML decks and narrated MP4 files. |
| `pipeline.py` | CLI and video-generation pipeline. |
| `build.py` | JSON validation and HTML deck builder. |
| `core/engine.js` | Browser slide engine and reveal planning. |
| `templates/` | CSS templates and template definitions. |
| `palettes.json` | Available color palettes. |
| `edge-voices.json` | Edge TTS voice labels and IDs. |
| `pronunciations.json` | Case-aware whole-word replacements applied to TTS text. |
| `gemini-voices.json` | Gemini prebuilt voice names. |
| `gemini-styles.json` | Gemini style labels and prompt instructions. |
| `.env.example` | Template for local API keys. |
| `.env` | Local API-key configuration; ignored by Git. |
| `PROJECT_INSTRUCTIONS.md` | Prompt/setup instructions for generating deck JSON. |
| `output/` | Generated HTML, MP4, SRT, and build folders. |
| `tests/test_pipeline.py` | Pipeline and configuration tests. |

## Requirements

- Windows, macOS, or Linux
- Python 3.10 or newer
- Chromium installed through Playwright
- FFmpeg and FFprobe on `PATH`

Install the Python dependencies:

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Install FFmpeg:

```powershell
winget install Gyan.FFmpeg
```

Close and reopen PowerShell after installing FFmpeg, then verify:

```powershell
ffmpeg -version
ffprobe -version
```

### macOS and Linux

Use Python 3.10 or newer and install FFmpeg with the platform package manager:

```sh
# macOS
brew install ffmpeg

# Debian or Ubuntu
sudo apt update && sudo apt install ffmpeg
```

Create a virtual environment, install the Python requirements, and install Playwright Chromium:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
```

On Linux, install the browser's system libraries with `python -m playwright install --with-deps chromium`. Run `python build.py deck.json`, `python pipeline.py deck.json --dry-run`, or `python ui.py` when Tk is installed and a desktop session is available.

No API key is required for Edge TTS or dry runs.

### Docker CLI

The Docker image supports command-line HTML and MP4 builds only. It does not include or run the Tkinter desktop UI. Build the image and mount the deck folder plus its output folder:

```sh
docker build -t deckgen .
docker run --rm -v "$PWD:/work" -v "$PWD/output:/app/output" deckgen build.py /work/deck.json -o /work/output/deck.html
docker run --rm -v "$PWD:/work" -v "$PWD/output:/app/output" deckgen pipeline.py /work/deck.json -o /work/output/deck.mp4 --dry-run
```

The output mount keeps manifests and cached assets available between runs. Pass provider keys with Docker environment options when needed; they are not copied into the image.

## Quick start

### GUI

Start the desktop application:

```powershell
python ui.py
```

Or double-click `run_ui.bat`.

In the GUI:

1. Select a deck JSON file.
2. Choose a template and palette.
3. Optionally customize palette colors by clicking a color swatch.
4. Use **Preview timeline step** to open one selected reveal state without rendering a video. If that step's narration audio is cached for the selected provider and voice settings, it plays while the browser preview opens.
5. Use **Generate HTML deck** to create an interactive HTML deck.
6. Choose Edge TTS, ElevenLabs, or Gemini for an MP4.
7. Configure the provider, voice, model, and Gemini style.
8. Use **Dry run** for a silent preview with estimated narration timing.
9. Set **jobs** to control parallel synthesis and rendering, then use **Generate narrated MP4**.

### Command line: HTML

```powershell
python build.py deck.json -o output\deck.html -t default -p agents
python build.py deck.json -o output\deck-portrait.html -t default --format 9:16
```

Useful options:

- `-o`: output HTML path.
- `-t`: template name.
- `-p`: palette name.
- `-c`: one or more color overrides, for example `cyan=#00ffee violet=#b86cff`.
- `--format`: `16:9` or `9:16` output aspect ratio.
- `--watch`: rebuild the HTML whenever the source JSON file changes; stop with Ctrl+C.

```powershell
python build.py deck.json --watch
```

Draft a valid editable deck from a Markdown/numbered outline or a plain-text script. Headings become slides, and their bullets or paragraph text become draft narration:

```powershell
python draft.py outline.txt --output deck.json --title "My presentation"
```

### Command line: MP4

```powershell
python pipeline.py deck.json --dry-run
```

Edge TTS:

```powershell
python pipeline.py deck.json --tts edge --voice en-US-AndrewNeural
```

ElevenLabs:

```powershell
$env:ELEVENLABS_API_KEY="your-elevenlabs-key"
python pipeline.py deck.json --tts elevenlabs --voice VOICE_ID --model eleven_multilingual_v2
```

Gemini:

```powershell
python pipeline.py deck.json --tts gemini --voice Kore --gemini-style friendly
```

Gemini model selection can be supplied with `--model`:

```powershell
python pipeline.py deck.json --tts gemini --model gemini-3.8-flash-tts --voice Kore --gemini-style whisper
```

Other video options:

```powershell
python pipeline.py deck.json --dry-run --scale 2 --motion reveal
python pipeline.py deck.json --tts edge --motion full
python pipeline.py deck.json --tts edge --motion off
python pipeline.py deck.json --tts gemini --jobs 4
```

- `--scale 1`: 1080p.
- `--scale 2`: 4K.
- `--motion reveal`: animate reveal effects and hold.
- `--motion full`: also keep looping motion active.
- `--motion off`: fast still rendering.
- `--jobs 3`: parallel TTS, independent Chromium frame workers, and FFmpeg clip encoders. Set from 1 to 32; the UI offers 1 to 8. The default is three jobs.

Set `settings.video.transition` to `"fade"` to fade to/from black at slide boundaries; `transition_duration` controls the fade in seconds (default 0.5). Chapters are embedded in the MP4 from slide titles, and a YouTube timestamp list is written beside it as `<name>.timestamps.txt`.

Burn primary SRT captions into the MP4 with `--burn-subtitles`, and mix optional background music with automatic narration ducking using `--music music.wav`. The FFmpeg `sidechaincompress` filter lowers the music while narration is present. A relative `--music` path is resolved from the deck JSON directory. Deck settings can also enable these defaults with `settings.video.burn_subtitles`, `settings.video.music` (path relative to the deck JSON), and `settings.video.music_volume` (greater than 0 and at most 1, default 0.25). `--subtitle-font` or `settings.video.subtitle_font` selects an installed font for burned captions.

The HTML deck font can be selected with `settings.font_family`, for example `"Nirmala UI"`. Nirmala UI supports Devanagari and is installed on the Windows environment used to verify this feature (`C:\\Windows\\Fonts\\Nirmala.ttc`). Install a Devanagari font such as Noto Sans Devanagari on other systems before selecting its family name. For burned captions, pass the same name with `--subtitle-font "Nirmala UI"`. Google's current [speech-generation supported-languages table](https://ai.google.dev/gemini-api/docs/speech-generation#supported-languages) lists Nepali for Gemini TTS.

Export slide artwork with Playwright's Chromium PDF and screenshot support:

```powershell
python export_slides.py deck.json --pdf output\deck.pdf --png-dir output\deck_slides
```

Use either or both flags. PNGs are named `slide-01.png`, etc. The PDF contains one page per slide. This reuses the installed Playwright dependency.

## API key configuration

### Gemini

Copy the example file:

```powershell
Copy-Item .env.example .env
```

Set the key in `.env`:

```dotenv
GEMINI_API_KEY=paste-your-google-ai-studio-api-key-here
```

Alternative environment-variable configuration:

```powershell
$env:GEMINI_API_KEY="your-gemini-key"
```

The `.env` file is ignored by Git. An environment variable takes precedence over `.env`.

Gemini keys can also be entered in the GUI. They remain in process memory and are not written to `.env` by the GUI.

### Optional OS keyring

The app can read keys saved in the operating system credential store. Install the optional package with `python -m pip install keyring`, then select a provider in the UI and click **Save key to OS keyring**. This explicit action stores the key using the OS keyring backend; keys are never saved to plaintext by this feature. `keyring` is not in `requirements.txt` and is imported only when keyring access is requested. Environment variables and existing `.env` settings continue to work.

### ElevenLabs

Use an environment variable:

```powershell
$env:ELEVENLABS_API_KEY="your-elevenlabs-key"
```

Or enter the key in the GUI. ElevenLabs keys are not saved to disk.

The GUI also supports memory-only ElevenLabs voice IDs and model IDs.

## Gemini voices

Gemini voices are configured in `gemini-voices.json`:

```json
[
  {"label": "Kore", "id": "Kore"},
  {"label": "Puck", "id": "Puck"},
  {"label": "Charon", "id": "Charon"}
]
```

Fields:

- `label`: display name in the UI.
- `id`: exact Gemini prebuilt voice name sent to the API.

The default voice is `Kore`.

After editing the file, restart the application or reload the voice list when the app starts.

## Gemini speaking styles

Speaking styles are configured in `gemini-styles.json`:

```json
[
  {
    "id": "whisper",
    "label": "Whisper",
    "prompt": "Speak softly in a calm whisper. Keep every word clear."
  }
]
```

Fields:

- `id`: style ID used by CLI arguments and deck settings.
- `label`: display name in the UI.
- `prompt`: natural-language delivery instruction added before the narration text.

Built-in styles include Natural, Friendly, Professional, Promotional, Whisper, Dramatic, Calm, Storytelling, News Anchor, and Energetic.

CLI selection:

```powershell
python pipeline.py deck.json --tts gemini --gemini-style whisper
```

Deck-level selection:

```json
{
  "settings": {
    "narration": {
      "gemini_style": "whisper"
    }
  }
}
```

Styles can be mixed into the generated JSON as new entries. Restart the application after changing the style config.

## Edge TTS voices

Edge TTS voices are configured in `edge-voices.json`:

```json
[
  {"label": "English (US) - Andrew (Male)", "id": "en-US-AndrewNeural"},
  {"label": "English (UK) - Sonia (Female)", "id": "en-GB-SoniaNeural"}
]
```

Add valid Microsoft Edge voice IDs to the list, restart the application, and the UI will list them automatically.

CLI selection:

```powershell
python pipeline.py deck.json --tts edge --voice en-US-AriaNeural
```

## Deck JSON format

A deck has a title, slides, and an optional timeline:

```json
{
  "title": "My Deck",
  "slides": [
    {
      "id": "intro",
      "layout": "center",
      "kicker": "Introduction",
      "title": "A clear opening",
      "blocks": [
        {
          "type": "chips",
          "items": ["Simple", "Visual", "Narrated"]
        }
      ]
    }
  ],
  "timeline": [
    {
      "slide": "intro",
      "steps": [
        {"voice": "Welcome to the deck.", "show": ["title"]},
        {"voice": "This presentation turns structured JSON into a video.", "show": ["b0"]}
      ]
    }
  ]
}
```

### Deck validation and editor schema

`build.py` validates deck JSON before creating HTML. The MP4 pipeline validates it before locating FFmpeg or launching Chromium, and the UI shows validation messages before enabling either build action. Errors include the JSON path and, for slide/timeline problems, the slide and step.

Validation checks required slide and block fields, known block types, unique slide IDs, timeline slide IDs and reveal references (`hero`, `title`, block/item indexes, and custom `ref` values), non-empty voice text when supplied, and supported settings such as `format`, `autoplay`, palette names, and colors. Silent timeline steps may omit `voice`.

The hand-written [deck.schema.json](deck.schema.json) provides editor autocomplete; the runtime validator does not load or depend on it. To enable VS Code autocomplete, add `"$schema": "./deck.schema.json"` to a deck JSON file. The `$schema` property is optional and safe to omit.

### Supported slide block types

| Type | Purpose |
| --- | --- |
| `text` | Paragraph or label text. |
| `cards` | Parallel concepts in cards. |
| `chain` | Horizontal sequence of steps. |
| `chips` | Small labels or statuses. |
| `compare` | Side-by-side alternatives. |
| `chat` | User/bot conversation messages. |
| `stat` | One prominent number or metric. |
| `code` | Code editor and optional terminal. |
| `hub` | Central topic with surrounding nodes. |
| `diagram` | Node-and-edge flow or architecture diagram. |

Use `PROJECT_INSTRUCTIONS.md` for the complete block schema and narration-writing rules.

### Timeline settings

Each timeline step can include:

- `voice`: text sent to the selected TTS provider.
- `show`: elements visible during the step.
- `hold`: minimum duration for the step, in seconds.
- `voice_id` and `language_code`: optional synthesis overrides for this step. The same fields on a slide are defaults for its steps; step values take precedence. `voice` remains the narration text.
- `subtitle`: optional text for a second subtitle track, written to `<output-name>.2.srt`.

Common reveal references:

- `hero`
- `title`
- `b0`, `b1`, and other block indexes.
- `b0.0`, `b0.1`, and other block items.
- Custom `ref` values assigned to blocks.

Slides with no timeline entry remain silent.

Pronunciation replacements are configured in the root `pronunciations.json` as a JSON object from original term to spoken form. Matching is case-sensitive, Unicode-aware and whole-word. Replacements affect TTS input only; the primary `.srt` retains the original `voice` text. Slide and step `voice_id`/`language_code` fields override the selected defaults, with step values taking precedence. `language_code` is passed to ElevenLabs; for Edge TTS, choose a language-specific `voice_id`, and Gemini follows the language of its input text.

### Narration provider settings

Deck settings can select provider defaults:

```json
{
  "settings": {
    "narration": {
      "edge_voice_id": "en-US-AndrewNeural",
      "voice_id": "ElevenLabsVoiceId",
      "model_id": "eleven_multilingual_v2",
      "gemini_voice": "Kore",
      "gemini_model": "gemini-3.8-flash-tts",
      "gemini_style": "friendly"
    },
    "video": {
      "fps": 30,
      "pad": 0.5,
      "hold": 1.5,
      "motion": "reveal",
      "transition": "fade",
      "transition_duration": 0.5,
      "burn_subtitles": false,
      "music": "music/ambient.wav",
      "music_volume": 0.25,
      "subtitle_font": "Nirmala UI"
    },
    "font_family": "Nirmala UI"
  }
}
```

Provider values passed by the UI or CLI override matching deck settings.

The three built-in engines use a shared `TTSProvider` interface for synthesis, voice listing, and audio cache keys. Edge and Gemini voices come from the repository's `edge-voices.json` and `gemini-voices.json` registries; ElevenLabs voice listing uses its API and requires an API key. Transient synthesis failures use the same three-attempt exponential backoff policy. Unit tests use `MockTTSProvider` and do not call provider APIs.

## Templates and palettes

Templates are listed in `templates/templates.json`.
Template CSS lives in `templates/<name>.css`.

Built-in styles include the clean `default`, glowing `aurora`, editorial `paper`, aquatic `ocean`,
warm `sunset`, organic `forest`, technical `blueprint`, command-line `terminal`, and quiet
monochrome `minimal` templates.

Palettes are stored in `palettes.json`. Palette overrides can be supplied through the UI or CLI.

To add a template:

1. Create `templates/my-template.css`.
2. Add an entry in `templates/templates.json`.
3. Restart the application.

To add a palette:

1. Add a named palette object to `palettes.json`.
2. Restart the application.
3. The palette appears in the GUI palette selector.

## Rendering behavior

For every timeline step, the pipeline:

1. Loads the JSON and builds the browser deck.
2. Calculates the reveal plan.
3. Synthesizes or reuses narration audio.
4. Captures rendered frames or stills.
5. Creates one MP4 clip per slide step.
6. Concatenates clips into the final MP4.
7. Writes matching SRT subtitle files, a YouTube timestamp list, and slide chapters in the MP4.

Silent text-free steps use generated silent audio only when needed for timing.

## Audio caching

Audio caching is stored in:

```text
output/<deck-name>_build/audio/manifest.json
```

An audio file is reused when its text, provider, voice, model, style, voice settings, and dry-run state match. ElevenLabs `language_code` also participates in its cache key when set; older jobs without a language code keep their existing cache keys.

Frame and clip outputs are tracked per step in `render-manifest.json` inside the deck's build folder. A rerun reuses completed clips, or reuses matching frames and encodes only the clip when needed. The manifest is updated atomically as work finishes, so interrupted builds resume from the last completed step outputs. Animated JPEG frame sequences are retained in `frames/` to allow clip-only retries; change a slide, reveal list, hold, narration, voice settings, output format, or rendering options to invalidate only affected step outputs.

Delete one step's MP3 or clear the build folder to force regeneration.

## Generated output

For `deck.json`, files are generally written to:

```text
output/deck.html
output/deck.mp4
output/deck.srt
output/deck.2.srt          # only when second subtitles are configured
output/deck.timestamps.txt
output/deck_build/
  deck.html
  plan.json
  clips.txt
  audio/
  frames/
  clips/
```

The build folder contains intermediate files useful for debugging and re-rendering.

## Validation and tests

Validate JSON files:

```powershell
python -m json.tool deck.json
python -m json.tool gemini-voices.json
python -m json.tool gemini-styles.json
python -m json.tool edge-voices.json
```

Run unit tests:

```powershell
python -m unittest tests.test_pipeline
```

Compile Python sources:

```powershell
python -m compileall -q build.py pipeline.py ui.py
```

## Troubleshooting

### The UI reports that a JSON config is malformed

Ensure each config file is a valid JSON array. Items must be separated by commas, and the final item must not have a trailing comma.

Example:

```json
[
  {"label": "One", "id": "one"},
  {"label": "Two", "id": "two"}
]
```

### Gemini says `No Gemini API key`

Check one of these locations:

- `.env`
- `GEMINI_API_KEY` environment variable
- Gemini API key field in the UI

Restart the UI after changing `.env`.

### Gemini HTTP 400 or model unavailable

Verify that:

- The model is enabled for the key.
- The model ID matches an available Gemini TTS model.
- The voice ID exists in `gemini-voices.json`.
- The style ID exists in `gemini-styles.json`.

The default model is `gemini-3.8-flash-tts`, and the default voice is `Kore`. This matches Google's [Text-to-speech generation (TTS), “Single-speaker TTS” and “Supported models” sections](https://ai.google.dev/gemini-api/docs/speech-generation): the REST example uses `gemini-3.8-flash-tts` and `Kore`, and the supported-models table lists that model. The current implementation uses the documented `v1beta/interactions` request format. The migration changes Gemini cache keys once so pre-migration audio is regenerated; Edge and ElevenLabs cache keys are unchanged.

### ElevenLabs key missing

Set `ELEVENLABS_API_KEY`, paste the key in the GUI, or use `--dry-run`.

### Playwright or Chromium is missing

```powershell
python -m pip install playwright
python -m playwright install chromium
```

### FFmpeg or FFprobe is missing

Install FFmpeg and reopen the terminal:

```powershell
winget install Gyan.FFmpeg
```

### Edge TTS synthesis fails

The pipeline retries transient connection and rate-limit failures. Invalid voice IDs are not retried.

Verify the ID in `edge-voices.json` or pass an exact Edge voice ID with `--voice`.

### The UI is missing newly added voices or styles

Validate the JSON and restart `ui.py`. The UI loads all voice and style config files during startup.
