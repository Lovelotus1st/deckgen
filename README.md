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

https://www.google.com/search?smstk=ChhWVWJPWWNBWGgxQkdyT3hJejE1RW5Tdz0QARgAKAA%3D&smstidx=9&q=github+how+to+make+private+repository+public&udm=50&csuir=1&aep=34&kgs=f6e65238a65110cc&shem=agpl,aiolsbe,asdpe,asple,epsd1,esd2e,rimspwouoe,sdpie&shndl=37&shmd=H4sIAAAAAAAA_3VRO04DMRBVEAWiQaKkGlGikCUNBeIKnGE1aw_2KF6PZc9mQ5eCQ3AUzsCpsEOAAtFY_rzfPJ-_np6_nTjeEowEKcuYFFRgShaVQD1BpiQws3oYpC5kHd2qFsBoYSMbyQJYT4BBKUfUplUVKNAWIwQcyhJKVSAwEcF4kULAESaG2bPxB7ty8IoNhaGiPVYVmyVZmSM8S4ZnmhuZzUH9KNMeMIRqwCMHzO1p2zBsm8VvhiU84eZnQBOoYoep7iQaLrSE7woqS2mnMAQxm6tHr5rKQ9fN87xyRet0ZmVk7EoVMP626UmHPPbFY6Ze_TQOETmsUnTXl99sJ-ICrZC7m6WrTU4DeJlb2PErFW9b263pwir5BdI0BDa7_cV-8X72sej_y8EjOirdkOtvcHRHJ9e7jJYparfe_bnrKz9azLZf39_Z1KJ-AqZoYfkHAgAA&shmds=v1_Ac3VAozAPAxBdflT6jgc1GxCSavdSQDcoYTEowfbRIF2L3Sq7Q&source=sh/x/aim/m1/1
