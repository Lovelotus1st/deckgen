Deck Generator
SETUP (once)
  1. Unzip everything, keep the folder structure.
  2. pip install playwright   then   playwright install chromium
  3. Install FFmpeg (Windows: winget install Gyan.FFmpeg), then reopen the terminal. Check: ffmpeg -version
USE
  python ui.py   (or double-click run_ui.bat)
    - Generate HTML deck: pick JSON + template + palette.
    - Generate narrated MP4: paste ElevenLabs key (memory only), voice/model, Generate.
      Tick "Dry run" first: silent placeholder audio, no credits, checks timing and visuals.
  Motion: Smooth reveals (default; every reveal/pop animation is rendered frame by frame, then holds),
          Full motion (also keeps looping effects moving; much slower), Stills only (fastest, no animation).
          CLI: --motion reveal|full|off   Expect roughly 3-4 minutes of rendering per 8 minutes of video in reveal mode.
  CLI: python pipeline.py agents.json -t aurora --dry-run      (add --scale 2 for 4K)
       ELEVENLABS_API_KEY=... python pipeline.py agents.json   (PowerShell: $env:ELEVENLABS_API_KEY="...")
OUTPUT  output/ holds generated HTML/MP4/SRT files and per-deck build folders.
  Each <name>_build/ contains deck.html, audio/ (one mp3 per step + manifest), frames/ (PNG per step), clips/, plan.json.
  Re-runs reuse cached audio when the voice text, voice and model are unchanged. Narration is trimmed and given
  terminal punctuation for TTS when needed. The final MP4 gets a matching .srt with sequential audio-timed captions.
Add a template: templates/<name>.css + one line in templates/templates.json.  Add a palette: palettes.json.
Claude prompt that writes the JSON + timeline: PROJECT_INSTRUCTIONS.md
