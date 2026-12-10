# AI Light Controller — Movie Light Sync 4.0 ("AI Director")

A real-time multimodal AI lighting engine in Python that analyzes both **video frames** and **system audio** on Windows to direct **Philips WiZ smart bulbs** over local UDP with cinematic, mood-aware lighting effects.

## How It Works

1. **Vision AI (CLIP):** Captures screen frames via `mss` (~1 Hz) and classifies visual context (e.g., dark horror scenes, explosions, laughter, romance, music videos, car chases) using PyTorch & HuggingFace Transformers.
2. **Audio AI (CLAP):** Captures live Windows system audio via WASAPI loopback (`pyaudiowpatch`) and recognizes audio mood cues (suspenseful music, laughter, violins, gunshots, cheering, bass/beats).
3. **AI Director Engine:** Fuses CLIP + CLAP predictions with color histograms, edge-weighted sampling, brightness, motion, and audio loudness — with temporal smoothing to prevent flickering — to classify **9 scene moods**:
   - `horror` · `suspense` · `action` · `comedy` · `romance` · `sad` · `drama` · `calm` · `party` (+ `idle` when browsing)
4. **Dynamic Lighting Synthesis:** Drives Philips WiZ bulbs over local UDP (`port 38899`) at 10 updates/sec with mood-specific palettes, transition speeds, and real-time procedural effects (slow breathing, accelerating heartbeat, candle flicker, beat pulses, laughter sparkles, jump-scare flashes).
5. **DRM Audio Fallback:** Automatically detects DRM-blacked screens (Netflix/Prime) and seamlessly continues mood-synced lighting using audio AI.
6. **Optional LLM Creative Director:** Can optionally call Anthropic's Claude Vision API every 12 seconds with a compressed frame + CLIP/CLAP readings to act as a high-level lighting designer.

## Tech Stack

- **Language:** Python 3
- **AI / ML:** PyTorch, HuggingFace Transformers (`CLIP` + `CLAP`), NumPy, Pillow, optional Anthropic Claude Vision API
- **Systems & IoT:** Local UDP socket control (Philips WiZ JSON protocol), `mss` screen capture, `pyaudiowpatch` WASAPI audio loopback, multi-threaded real-time pipeline

## Quick Start (Windows)

```bash
# 1. Install core dependencies
python -m pip install mss numpy pyaudiowpatch

# 2. Install AI libraries & download local CLIP/CLAP models (one-time, ~3 GB)
#    (or double-click "Install AI.bat")
python -m pip install --upgrade torch transformers pillow
python movie_lights.py --download-models

# 3. Verify WiZ bulb local connectivity
python test_bulb.py

# 4. Run Movie Light Sync (or double-click "Start Movie Lights.bat")
python movie_lights.py
```

### CLI Options
```bash
python movie_lights.py --mode horror       # Lock a specific mood style
python movie_lights.py --benchmark         # Measure local CLIP/CLAP inference speed
python movie_lights.py --dry-run           # Run AI Director without a physical bulb
python movie_lights.py --test              # Test bulb connection & colors
```

### Keyboard Controls (while running)
- `0` — **AUTO** (AI Director chooses mood)
- `1–9` — Lock style (`1` Cinema, `2` Party, `3` Gaming, `4` Horror, `5` Comedy, `6` Romance, `7` Sad, `8` Suspense, `9` Calm)
- `I` — Print live CLIP/CLAP top detections
- `C` — Toggle Claude Creative Director
- `F` — Toggle jump-scare/explosion flashes
- `E` — Toggle edge-weighted color sampling · `S` — Toggle subtitle filter
- `P` — Pause · `Q` — Quit

## Optional: Claude Creative Director
1. Create an API key at `platform.claude.com`.
2. Save it in a local `claude_api_key.txt` file in the project root *(gitignored by default)*.
3. Run `movie_lights.py` — Claude Director enables automatically (`C` toggles it off anytime).
