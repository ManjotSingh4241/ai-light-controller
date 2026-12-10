"""
Movie Light Sync - v4.0  "AI Director"
Your Philips WiZ bulb, directed by AI while you watch videos on your Windows laptop.

How it thinks
  1. Picture AI (CLIP) looks at the screen about once a second and recognises what is
     happening: a ghost in the dark, people laughing, a couple kissing, an explosion,
     a music video, a funeral, a car chase ...
  2. Sound AI (CLAP) listens to the last few seconds: scary music, laughter, a romantic
     song, sad violins, gunshots, crying, dhol/bhangra, a crowd cheering ...
  3. The Director combines both (plus colours, brightness, motion and loudness),
     remembers the last few seconds so it doesn't flip-flop, and decides the scene type:
        horror, suspense, action, comedy, romance, sad, drama, calm, party
  4. It then designs the lighting for that mood: palette, brightness, speed and effects
     (breathing, heartbeat, candle flicker, beat pulses, laughter sparkles, scare flashes).
  5. Optional: Claude (Anthropic's AI) acts as creative director. Every few seconds it
     looks at the scene plus the AI readings, thinks about it, and designs the lighting.
     Needs an API key - see "HOW TO USE.txt".

Netflix / Prime: when the picture is blocked (black), the sound AI still knows the mood.

Setup (once):  python -m pip install mss numpy pyaudiowpatch
AI (once):     double-click "Install AI.bat"  (= python -m pip install torch transformers pillow)
Run:           double-click "Start Movie Lights.bat"  (or: python movie_lights.py)
Options:       --mode horror | --test | --download-models | --benchmark | --dry-run

Keys while running (click the black window first):
  0 AUTO (AI decides)  1 Cinema  2 Party  3 Gaming  4 Horror  5 Comedy  6 Romance
  7 Sad  8 Suspense  9 Calm
  I what the AI sees and hears   C Claude on/off   F flashes on/off
  E edge focus   S subtitle filter   P pause   Q quit
"""

import base64
import colorsys
import io
import json
import math
import os
import random
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import warnings

import numpy as np

try:
    import mss
except ImportError:
    mss = None

try:
    import pyaudiowpatch as pyaudio
except ImportError:
    pyaudio = None

try:
    import msvcrt          # Windows keyboard input
except ImportError:
    msvcrt = None

HERE = os.path.dirname(os.path.abspath(__file__))

# ============================ Settings you can change ============================
BULB_IP = "192.168.1.2"     # your bulb. None = always search the network
START_MODE = "auto"         # auto (AI decides) / cinema / party / gaming / horror / comedy /
                            # romance / sad / suspense / calm
UPDATES_PER_SEC = 10

EDGE_FOCUS = True           # read colours mostly from the screen edges
EDGE_WEIGHT = 3.0
SUBTITLE_FILTER = True      # ignore subtitles and corner logos
FLASHES = True              # lightning / explosion / scare flashes (F key toggles)
IDLE_WHEN_NOT_VIDEO = True  # browsing or working? -> calm warm light instead of syncing

# --- AI brain ---
USE_AI = True
AI_QUALITY = "best"         # "best" = most accurate (bigger download) / "fast" = lighter
AI_CPU_THREADS = 4          # CPU cores the AI may use (your laptop has 8)
SHOW_AI_THINKING = True     # print the Director's reasoning when the scene type changes

# --- Claude creative director (optional, needs an API key) ---
USE_CLAUDE = "auto"         # "auto" = on if a key is found, False = never
CLAUDE_MODEL = "claude-haiku-5-5"     # fast and cheap; "claude-sonnet-5-5" = smarter
CLAUDE_EVERY_SECONDS = 12   # how often Claude looks at the scene
CLAUDE_KEY_FILE = "claude_api_key.txt"
CLAUDE_API_URL = "https://api.anthropic.com/v1/messages"

MIN_DIM, MAX_DIM = 10, 100  # bulb brightness range (WiZ allows 10-100)
BLACK_SECONDS = 2.0         # black screen this long -> picture blocked (Netflix/Prime)
WHITE_TEMP = 3000           # white light in grey scenes (2200 warm ... 6500 cool)
COLOR_SENSITIVITY = 0.12
HUE_BINS = 36
# =================================================================================

PORT = 38899
VERSION = "4.0"

MOODS = ["horror", "suspense", "action", "comedy", "romance", "sad", "drama", "calm", "party"]
MI = {m: i for i, m in enumerate(MOODS)}


# =============================== Lighting styles ===============================
# follow   = how much the bulb copies the screen colour (1) vs the mood palette (0)
# dim      = brightness range (%), sat = colour strength, calm/fast = transition speed
# pulse    = how much bass/loud hits push brightness, anim = ambient effect
STYLES = {
    "cinema":   dict(name="Cinema",   follow=1.00, palette=[], dim=(10, 100), sat=1.3,
                     calm=0.10, fast=0.60, pulse=0.35, anim=None,
                     look="follows the screen colours"),
    "gaming":   dict(name="Gaming",   follow=0.95, palette=[(255, 90, 10)], dim=(25, 100), sat=1.4,
                     calm=0.70, fast=1.00, pulse=0.50, anim=None,
                     look="instant reactions to the game"),
    "horror":   dict(name="Horror",   follow=0.25, palette=[(20, 30, 150), (25, 95, 60), (150, 0, 0)],
                     dim=(10, 30), sat=1.0, calm=0.06, fast=0.35, pulse=0.20, anim="breathe",
                     look="cold, dim blue/green, slow breathing, red flash on scares"),
    "suspense": dict(name="Suspense", follow=0.35, palette=[(0, 90, 140), (30, 40, 130)],
                     dim=(12, 40), sat=0.9, calm=0.07, fast=0.40, pulse=0.20, anim="heartbeat",
                     look="dim teal with a heartbeat that speeds up as tension rises"),
    "action":   dict(name="Action",   follow=0.85, palette=[(255, 90, 10), (0, 120, 255)],
                     dim=(35, 100), sat=1.5, calm=0.50, fast=1.00, pulse=0.90, anim=None,
                     look="fast screen colours, bass punches, explosion bursts"),
    "comedy":   dict(name="Comedy",   follow=0.55, palette=[(255, 190, 40), (255, 110, 40), (255, 80, 160), (40, 200, 200)],
                     dim=(55, 100), sat=1.4, calm=0.25, fast=0.60, pulse=0.40, anim="bounce",
                     look="bright and cheerful, sparkles when people laugh"),
    "romance":  dict(name="Romance",  follow=0.30, palette=[(255, 50, 110), (255, 110, 40), (200, 40, 160)],
                     dim=(22, 55), sat=1.1, calm=0.05, fast=0.20, pulse=0.10, anim="candle",
                     look="soft rose and amber with a gentle candle flicker"),
    "sad":      dict(name="Sad",      follow=0.30, palette=[(60, 90, 220), (110, 100, 200)],
                     dim=(12, 38), sat=0.7, calm=0.04, fast=0.15, pulse=0.05, anim="breathe",
                     look="soft, dim blue with slow breathing"),
    "drama":    dict(name="Drama",    follow=0.45, palette=[(255, 190, 140)], dim=(25, 60), sat=0.6,
                     calm=0.08, fast=0.30, pulse=0.10, anim=None,
                     look="steady warm light that doesn't distract"),
    "calm":     dict(name="Calm",     follow=0.75, palette=[(80, 180, 200), (120, 200, 120)],
                     dim=(25, 80), sat=1.1, calm=0.06, fast=0.20, pulse=0.10, anim="shimmer",
                     look="gentle screen colours with a slow shimmer"),
    "party":    dict(name="Party",    follow=0.60, palette=[(255, 0, 140), (0, 200, 255), (255, 170, 0), (140, 0, 255)],
                     dim=(45, 100), sat=1.8, calm=0.40, fast=1.00, pulse=1.00, anim="beat",
                     look="vivid colours that jump and pulse on the beat"),
    "idle":     dict(name="Idle",     follow=0.00, palette=[(255, 190, 130)], dim=(60, 60), sat=1.0,
                     calm=0.05, fast=0.05, pulse=0.00, anim=None,
                     look="calm warm light (no video playing)"),
}
MODE_KEYS = {"0": "auto", "1": "cinema", "2": "party", "3": "gaming", "4": "horror", "5": "comedy",
             "6": "romance", "7": "sad", "8": "suspense", "9": "calm"}
ANIMS = ["breathe", "heartbeat", "candle", "shimmer", "bounce", "beat", "wave"]

# Scene settings the picture AI can spot -> colour atmosphere (and an effect)
SETTING_TINTS = {
    "night": ((40, 60, 200), None), "sunset": ((255, 110, 30), None), "fire": ((255, 80, 0), "candle"),
    "underwater": ((0, 160, 255), "wave"), "snow": ((170, 210, 255), None), "neon": ((220, 0, 255), None),
    "candle": ((255, 120, 30), "candle"), "space": ((90, 30, 200), "shimmer"), "forest": ((60, 200, 80), None),
    "desert": ((255, 160, 60), None), "storm": ((80, 100, 180), None),
}


# ============================ What the AI looks for ============================
# (description, {mood: weight}). The AI scores every description against the picture or
# sound; the weights turn that into a vote for each scene type.
VISION_CONCEPTS = [
    ("a still from a horror movie",                       {"horror": 1}),
    ("a creepy ghost or monster in the dark",             {"horror": 1}),
    ("a terrified person screaming in fear",              {"horror": .7, "suspense": .3}),
    ("blood and gore",                                    {"horror": .7, "action": .3}),
    ("a dark abandoned house at night",                   {"horror": .6, "suspense": .4}),
    ("a still from a thriller movie",                     {"suspense": 1}),
    ("a person hiding in the shadows",                    {"suspense": .7, "horror": .3}),
    ("a detective investigating a crime scene",           {"suspense": .7, "drama": .3}),
    ("a tense standoff with guns drawn",                  {"suspense": .5, "action": .5}),
    ("a still from an action movie",                      {"action": 1}),
    ("a huge explosion with fire and smoke",              {"action": 1}),
    ("a high speed car chase",                            {"action": 1}),
    ("people fighting, punching and kicking",             {"action": 1}),
    ("soldiers in a battle",                              {"action": .7, "drama": .3}),
    ("a still from a comedy movie",                       {"comedy": 1}),
    ("people laughing together",                          {"comedy": .8, "party": .2}),
    ("a person making a funny silly face",                {"comedy": 1}),
    ("a colorful cartoon",                                {"comedy": .7, "calm": .3}),
    ("a still from a romantic movie",                     {"romance": 1}),
    ("a couple kissing",                                  {"romance": 1}),
    ("a couple holding hands at sunset",                  {"romance": .8, "calm": .2}),
    ("a romantic candlelight dinner",                     {"romance": 1}),
    ("a bride and groom at a wedding",                    {"romance": .5, "party": .5}),
    ("a still from a sad tragic movie",                   {"sad": 1}),
    ("a person crying with tears",                        {"sad": 1}),
    ("a funeral",                                         {"sad": .8, "drama": .2}),
    ("a lonely person looking out a rainy window",        {"sad": .8, "calm": .2}),
    ("a still from a drama movie",                        {"drama": 1}),
    ("two people having a serious conversation",          {"drama": 1}),
    ("a courtroom or a meeting room",                     {"drama": 1}),
    ("a worried person thinking deeply",                  {"drama": .7, "suspense": .3}),
    ("a beautiful peaceful landscape",                    {"calm": 1}),
    ("a calm ocean and beach",                            {"calm": 1}),
    ("a quiet green forest",                              {"calm": 1}),
    ("a nature documentary",                              {"calm": 1}),
    ("a music video",                                     {"party": 1}),
    ("people dancing at a party",                         {"party": 1}),
    ("a singer performing on stage with colorful lights", {"party": 1}),
    ("people doing bhangra dance in colorful clothes",    {"party": 1}),
    ("a man posing next to a luxury car",                 {"party": .7, "drama": .3}),
]
NOT_VIDEO_CONCEPTS = ["a screenshot of a website", "a computer desktop with icons and windows",
                      "a document or spreadsheet with text", "a code editor"]
SETTING_CONCEPTS = [
    ("a scene at night", "night"), ("a city at night with lights", "night"),
    ("a sunset or golden hour sky", "sunset"), ("fire and flames", "fire"),
    ("underwater in the ocean", "underwater"), ("snow and ice", "snow"),
    ("a nightclub with neon lights", "neon"), ("candlelight in a dark room", "candle"),
    ("outer space with stars", "space"), ("a green forest", "forest"), ("a desert", "desert"),
    ("a thunderstorm with rain", "storm"), ("a bright sunny day", None), ("a warmly lit room indoors", None),
]
AUDIO_CONCEPTS = [
    ("people laughing",                             {"comedy": 1}),
    ("an audience laughing at a joke",              {"comedy": 1}),
    ("playful comical cartoon music",               {"comedy": .8, "party": .2}),
    ("scary horror movie music",                    {"horror": 1}),
    ("eerie creepy ambient drone",                  {"horror": .6, "suspense": .4}),
    ("a woman screaming in terror",                 {"horror": .9, "suspense": .1}),
    ("a creaking door",                             {"horror": .6, "suspense": .4}),
    ("dark ominous orchestral music",               {"horror": .5, "suspense": .5}),
    ("tense suspenseful thriller music",            {"suspense": 1}),
    ("a ticking clock",                             {"suspense": .8, "drama": .2}),
    ("a heartbeat",                                 {"suspense": .7, "horror": .3}),
    ("heavy nervous breathing",                     {"suspense": .5, "horror": .5}),
    ("footsteps",                                   {"suspense": .7, "drama": .3}),
    ("explosions",                                  {"action": 1}),
    ("gunshots",                                    {"action": .8, "suspense": .2}),
    ("cars racing with roaring engines",            {"action": 1}),
    ("epic intense action music with drums",        {"action": 1}),
    ("triumphant heroic orchestral music",          {"action": .8, "drama": .2}),
    ("energetic rock music with electric guitars",  {"action": .7, "party": .3}),
    ("people fighting and punching",                {"action": 1}),
    ("glass breaking",                              {"action": .6, "suspense": .4}),
    ("a police siren",                              {"action": .6, "suspense": .4}),
    ("a romantic love song",                        {"romance": 1}),
    ("soft romantic piano music",                   {"romance": .7, "calm": .3}),
    ("a person speaking softly and tenderly",       {"romance": .6, "calm": .4}),
    ("a slow emotional ballad",                     {"sad": .5, "romance": .5}),
    ("sad emotional music with violin",             {"sad": 1}),
    ("a person crying",                             {"sad": 1}),
    ("a baby crying",                               {"sad": .5, "drama": .5}),
    ("melancholic slow piano music",                {"sad": .7, "calm": .3}),
    ("people arguing and shouting angrily",         {"drama": .7, "action": .3}),
    ("a serious conversation between people",       {"drama": 1}),
    ("people talking calmly",                       {"drama": .5, "calm": .5}),
    ("church bells",                                {"calm": .5, "drama": .5}),
    ("upbeat dance music with heavy bass",          {"party": 1}),
    ("bhangra music with dhol drums",               {"party": 1}),
    ("hip hop music with rapping",                  {"party": .9, "action": .1}),
    ("a pop song with singing",                     {"party": .7, "romance": .3}),
    ("a crowd cheering",                            {"party": .6, "action": .4}),
    ("fireworks",                                   {"party": .6, "action": .4}),
    ("peaceful calm ambient music",                 {"calm": 1}),
    ("relaxing soft instrumental music",            {"calm": 1}),
    ("gentle acoustic guitar music",                {"calm": .6, "romance": .4}),
    ("birds singing in nature",                     {"calm": 1}),
    ("gentle rain",                                 {"calm": .6, "sad": .4}),
    ("ocean waves",                                 {"calm": 1}),
    ("a crackling fireplace",                       {"calm": .6, "romance": .4}),
    ("wind blowing",                                {"calm": .5, "suspense": .5}),
    ("thunder",                                     {"suspense": .6, "horror": .4}),
]
LAUGH_CONCEPTS = {"people laughing", "an audience laughing at a joke"}

# picture model, [sound models] (two sound models together hear more reliably)
AI_MODELS = {
    "best": ("openai/clip-vit-large-patch14", ["laion/clap-htsat-unfused", "laion/larger_clap_music_and_speech"]),
    "fast": ("laion/CLIP-ViT-B-32-laion2B-s34B-b79K", ["laion/larger_clap_music_and_speech"]),
}


def mood_matrix(concepts):
    w = np.zeros((len(concepts), len(MOODS)), np.float32)
    for i, (_, votes) in enumerate(concepts):
        for m, v in votes.items():
            w[i, MI[m]] = v
    prior = w.sum(axis=0) / len(concepts) + 1e-6       # so moods with more descriptions aren't favoured
    return w, prior


def concept_votes(probs, w, prior):
    v = (probs[:, None] * w).sum(axis=0) / prior
    return v / (v.sum() + 1e-9)


# ================================== Bulb ==================================
def find_bulb(timeout=3.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout)
    try:
        s.sendto(json.dumps({"method": "getPilot", "params": {}}).encode(), ("255.255.255.255", PORT))
        _, addr = s.recvfrom(1024)
        return addr[0]
    except (socket.timeout, OSError):
        return None
    finally:
        s.close()


class Bulb:
    def __init__(self, ip):
        self.ip = ip
        self.addr = (ip, PORT)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def check(self):
        self.sock.settimeout(2)
        try:
            self.sock.sendto(json.dumps({"method": "getPilot", "params": {}}).encode(), self.addr)
            data, _ = self.sock.recvfrom(2048)
            return data.decode(errors="replace")
        except (socket.timeout, OSError):
            return None
        finally:
            self.sock.setblocking(False)

    def _send(self, payload):
        try:
            self.sock.sendto(json.dumps(payload).encode(), self.addr)
        except OSError:
            pass

    def set_color(self, r, g, b, dim):
        """Soft colours (skin, beige...) use the bulb's real warm-white LED for their
        'white' part, because the RGB LEDs alone turn them pink/purple."""
        r, g, b = (float(max(0, min(255, v))) for v in (r, g, b))
        w = min(r, g, b)
        r, g, b = r - w, g - w, b - w
        dim = int(max(MIN_DIM, min(MAX_DIM, dim)))
        if max(r, g, b) < 15:
            self._send({"method": "setPilot", "params": {"state": True, "temp": WHITE_TEMP, "dimming": dim}})
            return
        k = 255 / max(r, g, b, w)
        params = {"state": True, "r": int(r * k), "g": int(g * k), "b": int(b * k), "dimming": dim}
        if w * k >= 10:
            params["w"] = int(w * k)
        self._send({"method": "setPilot", "params": params})

    def set_white(self, temp=2700, dim=80):
        self._send({"method": "setPilot", "params": {"state": True, "temp": temp, "dimming": dim}})


class NoBulb:
    """Used with --dry-run: does everything except talk to a bulb."""
    ip = "dry-run"

    def set_color(self, *a):
        pass

    def set_white(self, *a, **k):
        pass


def connect_bulb():
    print("Looking for the bulb... (press Ctrl+C to cancel)")
    start, attempt = time.time(), 0
    try:
        while True:
            attempt += 1
            if BULB_IP:
                bulb = Bulb(BULB_IP)
                if bulb.check() is not None:
                    print(f"Bulb answered at {BULB_IP}.")
                    return bulb
            if not BULB_IP or attempt % 3 == 0:
                ip = find_bulb(timeout=2.0)
                if ip:
                    bulb = Bulb(ip)
                    if bulb.check() is not None:
                        if ip != BULB_IP:
                            print(f"Found the bulb at {ip}. (Tip: put this in BULB_IP at the top of the file.)")
                        return bulb
            print(f"  still waiting for the bulb... {int(time.time() - start)}s "
                  "(is it switched on at the wall? same Wi-Fi?)", end="\r")
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nCancelled.")
        return None


# ================================== Screen ==================================
_mask_cache = {}
HUE_GROUPS = {"red": (345, 15), "orange": (15, 45), "yellow": (45, 70), "green": (70, 160),
              "cyan": (160, 200), "blue": (200, 260), "purple": (260, 300), "pink": (300, 345)}


def spatial_weights(h, w, edge_focus):
    key = (h, w, edge_focus)
    if key not in _mask_cache:
        wt = np.ones((h, w), np.float32)
        if edge_focus:
            ys, xs = np.mgrid[0:h, 0:w]
            border = (ys < h * 0.2) | (ys > h * 0.8) | (xs < w * 0.2) | (xs > w * 0.8)
            wt[border] = EDGE_WEIGHT
        _mask_cache[key] = wt
    return _mask_cache[key]


def overlay_zones(h, w):
    key = ("ov", h, w)
    if key not in _mask_cache:
        ys, xs = np.mgrid[0:h, 0:w]
        subs = (ys > h * 0.75) & (xs > w * 0.1) & (xs < w * 0.9)
        corners = ((ys < h * 0.13) | (ys > h * 0.87)) & ((xs < w * 0.16) | (xs > w * 0.84))
        _mask_cache[key] = (subs, corners)
    return _mask_cache[key]


def rgb_to_hsv_arrays(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(axis=-1), rgb.min(axis=-1)
    delta = mx - mn
    sat = delta / (mx + 1e-6)
    d = np.where(delta == 0, 1, delta)
    hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6.0
    return hue, sat, mx


def analyze_screen(frame_bgra, edge_focus, subtitle_filter, boost, want_image=False):
    """One screen frame -> dominant colour, brightness, motion sample, colour stats
    (and a picture for the AI when asked)."""
    rgb = frame_bgra[::12, ::12, 2::-1].astype(np.float32)
    h, w = rgb.shape[:2]
    out = {"small": rgb, "is_black": bool(rgb.max() < 5)}
    if want_image:
        step = max(1, frame_bgra.shape[1] // 640)
        out["image"] = np.ascontiguousarray(frame_bgra[::step, ::step, 2::-1])

    hue, sat, mx = rgb_to_hsv_arrays(rgb)
    lum = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    weight = spatial_weights(h, w, edge_focus).copy()
    if subtitle_filter:
        subs, corners = overlay_zones(h, w)
        whiteish = (sat < 0.25) & (mx > 170)
        yellow_text = (hue > 40 / 360) & (hue < 65 / 360) & (sat > 0.5) & (mx > 200)
        weight[(subs & (whiteish | yellow_text)) | (corners & whiteish)] = 0

    valid = weight > 0
    mean_lum = float((lum * weight).sum() / max(weight.sum(), 1))
    out["dim"] = MIN_DIM + (MAX_DIM - MIN_DIM) * min(1.0, mean_lum / 170)
    out["brightness"] = min(1.0, mean_lum / 170)

    lit = valid & (lum > 12)
    colorful = lit & (sat > COLOR_SENSITIVITY)
    cw = (sat * mx * weight * colorful).ravel()
    hue_f = hue.ravel()
    deg = hue_f * 360
    total = cw.sum() + 1e-6
    groups = {}
    for name, (a, b) in HUE_GROUPS.items():
        sel = ((deg >= a) | (deg < b)) if a > b else ((deg >= a) & (deg < b))
        groups[name] = float(cw[sel].sum() / total)
    out["stats"] = dict(mean_lum=mean_lum, colorful=float(colorful.sum() / max(lit.sum(), 1)),
                        mean_sat=float(sat[lit].mean()) if lit.any() else 0.0, groups=groups)

    if lit.sum() < 20:
        out["color"] = np.array([255, 110, 40], np.float32)
        out["dim"] = MIN_DIM
        return out
    if cw.sum() < 0.02 * (weight * lit).sum() * 255:
        out["color"] = np.array([255, 190, 130], np.float32)
        return out

    bins = (hue_f * HUE_BINS).astype(int) % HUE_BINS
    hist = np.bincount(bins, weights=cw, minlength=HUE_BINS)
    hist = hist + 0.5 * (np.roll(hist, 1) + np.roll(hist, -1))
    best = int(hist.argmax())
    near = np.abs(((bins - best + HUE_BINS // 2) % HUE_BINS) - HUE_BINS // 2) <= 1
    pick = near & (cw > 0)
    ang = hue_f[pick] * 2 * np.pi
    pw = cw[pick]
    hh = (np.arctan2((np.sin(ang) * pw).sum(), (np.cos(ang) * pw).sum()) / (2 * np.pi)) % 1.0
    ss = min(1.0, float(np.average(sat.ravel()[pick], weights=pw)) * boost)
    out["color"] = np.array(colorsys.hsv_to_rgb(hh, ss, 1.0), np.float32) * 255
    return out


# ================================== Sound ==================================
class AudioListener:
    """Listens to what the laptop is playing (not the microphone). Keeps the last
    10 seconds for the sound AI, and loudness/bass for instant reactions."""
    RING_SECONDS = 10

    def __init__(self):
        self.p = pyaudio.PyAudio()
        wasapi = self.p.get_host_api_info_by_type(pyaudio.paWASAPI)
        spk = self.p.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if not spk.get("isLoopbackDevice"):
            for lb in self.p.get_loopback_device_info_generator():
                if spk["name"] in lb["name"]:
                    spk = lb
                    break
        self._setup(max(1, int(spk["maxInputChannels"])), int(spk["defaultSampleRate"]))
        self.stream = self.p.open(format=pyaudio.paInt16, channels=self.channels, rate=self.rate,
                                  input=True, input_device_index=spk["index"],
                                  frames_per_buffer=1024, stream_callback=self._callback)

    def _setup(self, channels, rate):
        self.channels, self.rate = channels, rate
        self.lock = threading.Lock()
        self.ring = np.zeros(int(rate * self.RING_SECONDS), np.float32)
        self.pos = 0
        self.level = self.bass = self.peak = self.bass_peak = 0.0
        self.last = 0.0

    def _callback(self, data, frames, info, status):
        self.feed(np.frombuffer(data, dtype=np.int16))
        return (None, pyaudio.paContinue)

    def feed(self, samples):
        a = samples.astype(np.float32) / 32768
        n = a.size - a.size % self.channels
        if n <= 0:
            return
        mono = a[:n].reshape(-1, self.channels).mean(axis=1)
        level = float(np.sqrt(np.mean(mono ** 2)))
        bass = 0.0
        if len(mono) > 64:
            spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
            freqs = np.fft.rfftfreq(len(mono), 1 / self.rate)
            band = spec[(freqs > 20) & (freqs < 150)]
            if band.size:
                bass = float(np.sqrt(np.mean(band ** 2)) / len(mono) * 4)
        with self.lock:
            k = len(mono)
            if k >= len(self.ring):
                self.ring[:] = mono[-len(self.ring):]
                self.pos = 0
            else:
                end = self.pos + k
                if end <= len(self.ring):
                    self.ring[self.pos:end] = mono
                else:
                    cut = len(self.ring) - self.pos
                    self.ring[self.pos:] = mono[:cut]
                    self.ring[:k - cut] = mono[cut:]
                self.pos = end % len(self.ring)
            self.level, self.bass = level, bass
            self.peak = max(self.peak, level)
            self.bass_peak = max(self.bass_peak, bass)
            self.last = time.time()

    def read(self):
        """Loudest level and bass since the last read (0 if silent)."""
        with self.lock:
            if time.time() - self.last > 0.5:
                self.peak = self.bass_peak = 0.0
            out = (self.peak, self.bass_peak)
            self.peak = self.bass_peak = 0.0
        return out

    def recent(self, seconds=7.0):
        """The last few seconds of sound at 48 kHz (what the sound AI expects)."""
        with self.lock:
            stale = time.time() - self.last > 1.0
            n = min(len(self.ring), int(seconds * self.rate))
            clip = np.roll(self.ring, -self.pos)[-n:].copy()
        if stale:
            clip[:] = 0
        if self.rate != 48000 and len(clip) > 1:
            t_new = np.arange(0, len(clip) * 48000 / self.rate) * self.rate / 48000
            clip = np.interp(t_new, np.arange(len(clip)), clip).astype(np.float32)
        return clip

    def close(self):
        try:
            self.stream.stop_stream()
            self.stream.close()
            self.p.terminate()
        except Exception:
            pass


# ================================== AI brain ==================================
class SceneAI(threading.Thread):
    """Runs the picture AI and the sound AI in the background, on your laptop."""

    def __init__(self, quality="best", audio=None, verbose=True):
        super().__init__(daemon=True)
        self.quality = quality if quality in AI_MODELS else "best"
        self.audio = audio
        self.verbose = verbose
        self.status = "starting"          # starting / loading / ready / missing / error
        self.error = None
        self.frame = None
        self.frame_time = 0.0
        self.vision = None                # latest picture reading
        self.hearing = None               # latest sound reading
        self.vision_every = 1.0
        self.audio_every = 1.5
        self.speed = {}
        self.device = "cpu"

    # -- called by the main loop --
    def wants_frame(self, now):
        return self.status == "ready" and now - self.frame_time >= self.vision_every * 0.9

    def offer_frame(self, image, now):
        self.frame, self.frame_time = image, now

    # -- background work --
    def load(self):
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        warnings.filterwarnings("ignore")
        try:
            import torch
            from PIL import Image
            from transformers import CLIPModel, CLIPProcessor, ClapModel, ClapProcessor
            from transformers.utils import logging as hf_logging
        except ImportError as e:
            self.status, self.error = "missing", str(e)
            return False
        hf_logging.set_verbosity_error()
        try:
            hf_logging.disable_progress_bar()
            from huggingface_hub.utils import logging as hub_logging
            hub_logging.set_verbosity_error()
        except Exception:
            pass
        self.torch, self.Image = torch, Image
        self.status = "loading"
        try:
            torch.set_num_threads(max(1, AI_CPU_THREADS))
            try:
                torch.set_num_interop_threads(1)
            except RuntimeError:
                pass
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            vname, anames = AI_MODELS[self.quality]
            if self.verbose:
                print(f"\n[AI] Loading the picture AI and {len(anames)} sound AI model(s)... "
                      "(the first time this downloads them, please wait)")
            dtype = torch.float16 if self.device == "cuda" else torch.float32
            kw = {"dtype": dtype} if self.device == "cuda" else {}
            self.dtype = dtype
            self.vm = CLIPModel.from_pretrained(vname, **kw).to(self.device).eval()
            self.vp = CLIPProcessor.from_pretrained(vname)
            names = [c for c, _ in VISION_CONCEPTS] + NOT_VIDEO_CONCEPTS
            self.v_text = self._text(self.vm, self.vp.tokenizer, names)
            self.s_text = self._text(self.vm, self.vp.tokenizer, [c for c, _ in SETTING_CONCEPTS])
            self.v_scale = float(self.vm.logit_scale.exp())
            self.ears = []
            for aname in anames:
                am = ClapModel.from_pretrained(aname, **kw).to(self.device).eval()
                ap = ClapProcessor.from_pretrained(aname)
                self.ears.append((am, ap, self._text(am, ap.tokenizer, [c for c, _ in AUDIO_CONCEPTS]),
                                  float(am.logit_scale_a.exp())))
            self.vw, self.vprior = mood_matrix(VISION_CONCEPTS)
            self.aw, self.aprior = mood_matrix(AUDIO_CONCEPTS)

            # warm up + measure speed, then pick how often to look/listen
            t0 = time.time()
            self._see(np.zeros((360, 640, 3), np.uint8))
            self._see(np.zeros((360, 640, 3), np.uint8))
            tv = (time.time() - t0) / 2
            t0 = time.time()
            self._hear(np.random.default_rng(0).normal(0, 0.05, 48000 * 5).astype(np.float32))
            ta = time.time() - t0
            self.speed = {"vision_ms": tv * 1000, "audio_ms": ta * 1000}
            self.vision_every = max(0.8, 3.5 * tv)        # leaves most of the CPU for your movie
            self.audio_every = max(1.0, 3.5 * ta)
        except Exception as e:
            self.status, self.error = "error", f"{type(e).__name__}: {e}"
            return False
        self.status = "ready"
        return True

    def _emb(self, out):
        return out if self.torch.is_tensor(out) else out.pooler_output

    def _text(self, model, tok, texts):
        with self.torch.no_grad():
            t = tok(texts, padding=True, return_tensors="pt").to(self.device)
            e = self._emb(model.get_text_features(**t)).float()
        return e / e.norm(dim=-1, keepdim=True)

    def _see(self, rgb):
        img = self.Image.fromarray(rgb)
        side = max(img.size)                                   # keep the whole frame (no cropping)
        canvas = self.Image.new("RGB", (side, side))
        canvas.paste(img, ((side - img.size[0]) // 2, (side - img.size[1]) // 2))
        x = self.vp.image_processor(images=canvas, return_tensors="pt").to(self.device)
        x = {k: (v.to(self.dtype) if v.is_floating_point() else v) for k, v in x.items()}
        with self.torch.no_grad():
            e = self._emb(self.vm.get_image_features(**x)).float()
        e = e / e.norm(dim=-1, keepdim=True)
        probs = (self.v_scale * e @ self.v_text.T).softmax(-1)[0].cpu().numpy()
        n = len(VISION_CONCEPTS)
        scene_probs = probs[:n] / max(probs[:n].sum(), 1e-9)
        sp = (self.v_scale * e @ self.s_text.T).softmax(-1)[0].cpu().numpy()
        si = int(sp.argmax())
        order = np.argsort(-scene_probs)[:3]
        return dict(time=time.time(),
                    moods=concept_votes(scene_probs, self.vw, self.vprior),
                    top=[(VISION_CONCEPTS[i][0], float(scene_probs[i])) for i in order],
                    not_video=float(probs[n:].sum()),
                    setting=(SETTING_CONCEPTS[si][1], float(sp[si]), SETTING_CONCEPTS[si][0]))

    def _hear(self, clip):
        all_probs = []
        for am, ap, a_text, a_scale in self.ears:
            x = ap.feature_extractor(clip, sampling_rate=48000, return_tensors="pt")
            x = {k: v.to(self.device) for k, v in x.items()}
            x = {k: (v.to(self.dtype) if v.is_floating_point() else v) for k, v in x.items()}
            with self.torch.no_grad():
                e = self._emb(am.get_audio_features(**x)).float()
            e = e / e.norm(dim=-1, keepdim=True)
            all_probs.append((a_scale * e @ a_text.T).softmax(-1)[0].cpu().numpy())
        probs = np.mean(all_probs, axis=0)
        order = np.argsort(-probs)[:3]
        laugh = sum(float(probs[i]) for i, (c, _) in enumerate(AUDIO_CONCEPTS) if c in LAUGH_CONCEPTS)
        return dict(time=time.time(), silent=False,
                    moods=concept_votes(probs, self.aw, self.aprior),
                    top=[(AUDIO_CONCEPTS[i][0], float(probs[i])) for i in order], laughter=laugh)

    def run(self):
        if not self.load():
            return
        next_v = next_a = 0.0
        used_frame = 0.0
        while True:
            now = time.time()
            busy = False
            try:
                if self.frame is not None and self.frame_time > used_frame and now >= next_v:
                    used_frame = self.frame_time
                    self.vision = self._see(self.frame)
                    next_v = now + self.vision_every
                    busy = True
                if self.audio is not None and now >= next_a:
                    clip = self.audio.recent(5.0)
                    if float(np.sqrt(np.mean(clip ** 2))) < 0.004:
                        self.hearing = dict(time=time.time(), silent=True, moods=None, top=[], laughter=0.0)
                    else:
                        self.hearing = self._hear(clip)
                    next_a = now + self.audio_every
                    busy = True
            except Exception as e:                 # never let the AI crash the lights
                self.error = f"{type(e).__name__}: {e}"
                time.sleep(1.0)
            if not busy:
                time.sleep(0.05)


def heuristic_moods(stats, motion, level, bass_ratio):
    """Simple reading from colours, brightness, motion and loudness. Used on its own
    when the AI isn't installed, and as a small extra vote when it is."""
    v = np.full(len(MOODS), 0.15, np.float32)
    if stats is None:
        return v / v.sum()
    g, lum, sat = stats["groups"], stats["mean_lum"], stats["mean_sat"]
    if lum < 45:
        v[MI["horror"]] += 0.5; v[MI["suspense"]] += 0.6; v[MI["sad"]] += 0.2
        if sat < 0.3:
            v[MI["horror"]] += 0.3
    if motion > 0.06:
        v[MI["action"]] += 0.8; v[MI["party"]] += 0.4
    elif motion < 0.02:
        v[MI["drama"]] += 0.3; v[MI["calm"]] += 0.3
    if lum > 120 and sat > 0.4:
        v[MI["comedy"]] += 0.5; v[MI["party"]] += 0.3; v[MI["calm"]] += 0.3
    if (g["pink"] + g["red"] * 0.5) > 0.45 and motion < 0.05:
        v[MI["romance"]] += 0.5
    if (g["blue"] + g["cyan"]) > 0.5 and motion < 0.04 and lum < 110:
        v[MI["sad"]] += 0.4; v[MI["calm"]] += 0.3
    if bass_ratio > 1.8:
        v[MI["party"]] += 0.4; v[MI["action"]] += 0.3
    if level > 0.15:
        v[MI["action"]] += 0.3
    return v / v.sum()


# ============================ Claude creative director ============================
CLAUDE_SYSTEM = (
    "You are the lighting director for one smart RGB bulb in a living room while someone watches "
    "a video on their laptop. Understand the scene's genre and emotion and design light that makes "
    "the moment feel bigger without distracting from the screen. Keep dark, scary or sad scenes dim; "
    "make happy scenes bright and warm; follow the music in songs and music videos. "
    "The local AI readings you get can be wrong - when they disagree with the picture, trust the picture. "
    "Reply with one JSON object only, no other text.")

CLAUDE_FORMAT = (
    'Reply with JSON: {"scene": "<what is happening, max 12 words>", '
    '"mood": "horror|suspense|action|comedy|romance|sad|drama|calm|party|idle", '
    '"confidence": 0.0-1.0, "colors": [[r,g,b], ...1 to 3 room colours], "brightness": 10-100, '
    '"energy": 0.0-1.0, "effect": "none|breathe|heartbeat|candle|shimmer|bounce|beat|wave", '
    '"reason": "<why this lighting fits, max 20 words>"}. '
    '"idle" means it is not a video (for example a website or desktop).')

PRICES = {"haiku": (0.10, 0.50), "sonnet": (2.0, 10.0), "opus": (4.0, 20.0)}   # $ per million tokens


def load_claude_key():
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    path = os.path.join(HERE, CLAUDE_KEY_FILE)
    if not key and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                key = f.read().strip()
        except OSError:
            key = ""
    return key if key.startswith("sk-") else ""


def parse_director_json(text):
    """Pull the JSON object out of Claude's reply and clean it up. Returns None if unusable."""
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        d = json.loads(text[a:b + 1])
    except ValueError:
        return None
    mood = str(d.get("mood", "")).lower().strip()
    if mood not in MOODS and mood != "idle":
        return None

    def num(x, lo, hi, default):
        try:
            return max(lo, min(hi, float(x)))
        except (TypeError, ValueError):
            return default

    colors = []
    for c in d.get("colors", []) or []:
        try:
            r, g, bb = (int(max(0, min(255, float(v)))) for v in list(c)[:3])
            if max(r, g, bb) > 0:
                colors.append((r, g, bb))
        except (TypeError, ValueError):
            continue
    effect = str(d.get("effect", "none")).lower().strip()
    return dict(mood=mood, confidence=num(d.get("confidence"), 0, 1, 0.6), colors=colors[:3],
                brightness=num(d.get("brightness"), MIN_DIM, MAX_DIM, None),
                energy=num(d.get("energy"), 0, 1, None),
                effect=effect if effect in ANIMS else None,
                scene=str(d.get("scene", ""))[:90], reason=str(d.get("reason", ""))[:140])


class ClaudeDirector(threading.Thread):
    HOLD = 25.0     # how long one decision stays in effect

    def __init__(self, key, model=CLAUDE_MODEL, every=CLAUDE_EVERY_SECONDS, url=CLAUDE_API_URL):
        super().__init__(daemon=True)
        self.key, self.model, self.every, self.url = key, model, every, url
        self.enabled = True
        self.request = None
        self.result = None
        self.last_sent = 0.0
        self.error = None
        self.dead = None
        self.extras = True                  # thinking/effort settings (dropped if the API refuses them)
        self.tokens_in = self.tokens_out = self.calls = 0
        self.wake = threading.Event()

    def wants(self, now, urgent=False):
        if not self.enabled or self.dead or self.request is not None:
            return False
        gap = now - self.last_sent
        return gap >= self.every or (urgent and gap >= 5.0)

    def submit(self, image, text):
        self.request = (image, text)
        self.last_sent = time.time()
        self.wake.set()

    def weight(self, now):
        """How strongly the latest decision still counts (1 = fresh, 0 = expired)."""
        if not self.enabled or self.result is None:
            return 0.0
        return max(0.0, 1.0 - (now - self.result["time"]) / self.HOLD)

    def _body(self, image, text):
        content = []
        if image is not None:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                        "data": image}})
        content.append({"type": "text", "text": text + "\n\n" + CLAUDE_FORMAT})
        body = {"model": self.model, "max_tokens": 500, "system": CLAUDE_SYSTEM,
                "messages": [{"role": "user", "content": content}]}
        if self.extras:
            body["output_config"] = {"effort": "low"}
            if "haiku" in self.model:
                body["thinking"] = {"type": "disabled"}
        return body

    def _post(self, body):
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST", headers={
            "x-api-key": self.key, "anthropic-version": "2026-10-21", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())

    def _encode(self, rgb):
        if rgb is None:
            return None
        try:
            from PIL import Image
        except ImportError:
            return None
        img = Image.fromarray(rgb)
        img.thumbnail((512, 512))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=70)
        return base64.b64encode(buf.getvalue()).decode()

    def run(self):
        backoff = 0
        while True:
            self.wake.wait(1.0)
            self.wake.clear()
            if self.request is None:
                continue
            image, text = self.request
            try:
                body = self._body(self._encode(image), text)
                try:
                    resp = self._post(body)
                except urllib.error.HTTPError as e:
                    msg = e.read().decode(errors="replace")[:300]
                    if e.code == 400 and self.extras:
                        self.extras = False          # retry once with the plainest request
                        body.pop("thinking", None)
                        body.pop("output_config", None)
                        resp = self._post(body)
                    elif e.code in (401, 403):
                        self.dead = "the API key was refused (check claude_api_key.txt)"
                        raise
                    else:
                        raise urllib.error.HTTPError(e.url, e.code, msg, e.headers, None)
                usage = resp.get("usage", {}) or {}
                self.tokens_in += int(usage.get("input_tokens", 0) or 0)
                self.tokens_out += int(usage.get("output_tokens", 0) or 0)
                self.calls += 1
                txt = "\n".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
                d = parse_director_json(txt)
                if d:
                    d["time"] = time.time()
                    self.result = d
                    self.error = None
                else:
                    self.error = "Claude's reply couldn't be read"
                backoff = 0
            except urllib.error.HTTPError as e:
                self.error = f"HTTP {e.code}"
                if e.code in (429, 500, 502, 503, 529):
                    backoff = min(60, backoff * 2 or 10)
                    self.last_sent = time.time() + backoff - self.every
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"[:120]
            finally:
                self.request = None

    def cost_text(self):
        for k, (pin, pout) in PRICES.items():
            if k in self.model:
                usd = self.tokens_in / 1e6 * pin + self.tokens_out / 1e6 * pout
                return f"{self.calls} looks, about ${usd:.3f}"
        return f"{self.calls} looks, {self.tokens_in} in / {self.tokens_out} out tokens"


# ================================== Director ==================================
class Director:
    """Combines all the evidence, remembers the last few seconds, and decides the scene type
    without flip-flopping."""

    def __init__(self):
        self.p = np.full(len(MOODS), 1 / len(MOODS), np.float32)
        self.active = "cinema"
        self.since = time.time()
        self.pending, self.pending_since = None, 0.0
        self.not_video_since = None
        self.last_cut = 0.0
        self.unsure_since = None

    def update(self, now, dt, evidence, cut, not_video):
        if cut:
            self.last_cut = now
        tot = sum(w for _, w in evidence)
        if tot > 0:
            fused = sum(v * w for v, w in evidence) / tot
            tau = 1.5 if now - self.last_cut < 2.0 else 5.0
            a = 1 - math.exp(-dt / tau)
            self.p = self.p + (fused - self.p) * a
            self.p = self.p / self.p.sum()

        if not_video:
            self.not_video_since = self.not_video_since or now
        else:
            self.not_video_since = None

        i = int(self.p.argmax())
        pc = float(self.p[i])
        if pc < 0.2:
            self.unsure_since = self.unsure_since or now
        else:
            self.unsure_since = None
        if IDLE_WHEN_NOT_VIDEO and self.not_video_since and now - self.not_video_since > 4.0:
            target = "idle"
        elif pc < 0.2:
            # unclear: keep the current mood for a while instead of flip-flopping
            support = float(self.p[MI[self.active]]) if self.active in MI else 0.0
            keep = self.active in MI and support >= 0.13 and now - self.unsure_since < 12.0
            target = self.active if keep else "cinema"
        else:
            target = MOODS[i]

        if target == self.active:
            self.pending = None
            return False
        if target != self.pending:
            self.pending, self.pending_since = target, now
        pa = float(self.p[MI[self.active]]) if self.active in MI else 0.0
        need = 1.0 if (pc - pa > 0.25 or target == "idle" or self.active == "idle") else 2.5
        if now - self.pending_since >= need and (now - self.since >= 4.0 or pc - pa > 0.25):
            self.active, self.since, self.pending = target, now, None
            return True
        return False

    def confidence(self):
        return float(self.p[MI[self.active]]) if self.active in MI else float(self.p.max())


# ================================ Style engine ================================
def nearest_hue(colors, target):
    if not colors:
        return None
    th = colorsys.rgb_to_hsv(*(np.asarray(target) / 255.0))[0]
    best, bd = colors[0], 9.0
    for c in colors:
        h = colorsys.rgb_to_hsv(*(np.asarray(c) / 255.0))[0]
        d = min(abs(h - th), 1 - abs(h - th))
        if d < bd:
            best, bd = c, d
    return best


class StyleEngine:
    """Turns the chosen style + what's on screen + sound into the bulb colour and brightness."""
    NUMS = ["follow", "sat", "calm", "fast", "pulse"]

    def __init__(self):
        s = STYLES["cinema"]
        self.key = "cinema"
        self.v = {k: float(s[k]) for k in self.NUMS}
        self.v["dim_lo"], self.v["dim_hi"] = map(float, s["dim"])
        self.anim = {a: 0.0 for a in ANIMS}
        self.cur_color = np.array([255, 180, 120], np.float32)
        self.cur_dim = 50.0
        self.pal_color = np.array([255, 180, 120], np.float32)
        self.pal_index = 0
        self.beat_energy = 0.0
        self.sparkle = 0.0
        self.sparkle_color = np.array([255, 200, 60], np.float32)
        self.flash = None
        self.blackout_until = 0.0
        self.level_avg = 0.02
        self.t_phase = 0.0
        self.effect_name = "-"

    def step(self, now, dt, key, shot, screen_ok, action, is_cut, level, bass_ratio, beat,
             tension, setting, claude, laugh_hit):
        style = STYLES[key]
        self.key = key
        ease = 1 - math.exp(-dt / 2.0)
        targets = {k: float(style[k]) for k in self.NUMS}
        targets["dim_lo"], targets["dim_hi"] = map(float, style["dim"])

        # Claude's decision (if any) bends the style
        cw = claude["weight"] if claude else 0.0
        if cw > 0 and claude.get("energy") is not None:
            e = claude["energy"]
            targets["calm"] = targets["calm"] * (1 - cw) + (0.04 + 0.4 * e) * cw
            targets["fast"] = targets["fast"] * (1 - cw) + (0.2 + 0.8 * e) * cw
        for k, t in targets.items():
            self.v[k] += (t - self.v[k]) * ease

        anim_target = style["anim"]
        set_name, set_conf = (setting or (None, 0.0))[:2]
        if set_name and set_conf > 0.4 and key not in ("cinema", "gaming", "idle"):
            tint_anim = SETTING_TINTS.get(set_name, (None, None))[1]
            if tint_anim and anim_target in (None, "shimmer"):
                anim_target = tint_anim
        if cw > 0.3 and claude.get("effect"):
            anim_target = claude["effect"]
        for a in ANIMS:
            self.anim[a] += ((1.0 if a == anim_target else 0.0) - self.anim[a]) * ease
        self.effect_name = anim_target or "-"

        # mood palette (Claude's colours win while fresh), tinted by the setting
        palette = [np.array(c, np.float32) for c in style["palette"]]
        if cw > 0.3 and claude.get("colors"):
            palette = [np.array(c, np.float32) for c in claude["colors"]]
        if set_name in SETTING_TINTS and set_conf > 0.35 and palette and key not in ("idle",):
            tint = np.array(SETTING_TINTS[set_name][0], np.float32)
            k = 0.35 * min(1.0, set_conf)
            palette = [c * (1 - k) + tint * k for c in palette]
        if palette:
            if key in ("party", "comedy") and len(palette) > 1:
                if beat or laugh_hit:
                    self.pal_index = (self.pal_index + 1) % len(palette)
                target_pal = palette[self.pal_index % len(palette)]
            elif screen_ok:
                target_pal = nearest_hue(palette, shot["color"])
            else:
                target_pal = palette[0]
            pe = 1.0 if is_cut else 1 - math.exp(-dt / 1.5)
            self.pal_color += (np.asarray(target_pal, np.float32) - self.pal_color) * pe

        follow = self.v["follow"] if screen_ok else 0.0
        if not palette:
            follow = 1.0 if screen_ok else 0.0
            if not screen_ok:                       # picture blocked and no palette: gentle sound colours
                calm_c, loud_c = np.array([60, 80, 255], np.float32), np.array([255, 110, 30], np.float32)
                self.pal_color = calm_c + (loud_c - calm_c) * min(1.0, level * 8)
        color = shot["color"] * follow + self.pal_color * (1 - follow)

        lo, hi = self.v["dim_lo"], self.v["dim_hi"]
        if screen_ok:
            dim = lo + (hi - lo) * shot["brightness"]
        else:
            dim = lo + (hi - lo) * (0.3 + 0.7 * min(1.0, level * 6))
        if cw > 0 and claude.get("brightness") is not None:
            dim = dim * (1 - 0.6 * cw) + claude["brightness"] * 0.6 * cw

        speed = 1.0 if is_cut else self.v["calm"] + (self.v["fast"] - self.v["calm"]) * action
        if speed >= 1.0:
            self.cur_color, self.cur_dim = color.copy(), float(dim)
        else:
            self.cur_color += (color - self.cur_color) * speed
            self.cur_dim += (dim - self.cur_dim) * speed

        out_c = self.cur_color.copy()
        out_d = self.cur_dim

        # ---- ambient effects ----
        self.level_avg = self.level_avg * 0.97 + level * 0.03
        a = self.anim
        if a["breathe"] > 0.01:
            period = 9.0 if key == "sad" else 7.0
            f = 1 - 0.3 * (0.5 + 0.5 * math.sin(2 * math.pi * now / period))
            out_d *= 1 + (f - 1) * a["breathe"]
        if a["heartbeat"] > 0.01:
            bpm = 55 + 55 * tension
            self.t_phase = (self.t_phase + dt * bpm / 60) % 1.0
            ph = self.t_phase
            pulse = math.exp(-((ph - 0.05) / 0.09) ** 2) + 0.6 * math.exp(-((ph - 0.32) / 0.09) ** 2)
            f = 0.65 + 0.6 * pulse
            out_d *= 1 + (f - 1) * a["heartbeat"]
        if a["candle"] > 0.01:
            n = (math.sin(now * 7.3) + math.sin(now * 11.1 + 1.3) * 0.6 + math.sin(now * 2.9 + 0.4) * 0.8) / 2.4
            f = 0.85 + 0.12 * n + random.uniform(-0.04, 0.04)
            out_d *= 1 + (f - 1) * a["candle"]
            warm = out_c * np.array([1.0, 0.85, 0.6], np.float32)
            out_c = out_c * (1 - 0.4 * a["candle"]) + warm * 0.4 * a["candle"]
        if a["shimmer"] > 0.01:
            h, s, v = colorsys.rgb_to_hsv(*(np.clip(out_c, 0, 255) / 255.0))
            h = (h + 0.035 * math.sin(now / 5.0) * a["shimmer"]) % 1.0
            out_c = np.array(colorsys.hsv_to_rgb(h, s, v), np.float32) * 255
        if a["bounce"] > 0.01:
            ratio = level / (self.level_avg + 1e-3)
            out_d *= 1 + 0.25 * min(1.0, max(0.0, ratio - 1.0)) * a["bounce"]
        if a["beat"] > 0.01:
            if beat:
                self.beat_energy = 1.0
            out_d += (100 - out_d) * 0.6 * self.beat_energy * a["beat"]
            self.beat_energy *= math.exp(-dt / 0.18)
        if a["wave"] > 0.01:
            wave = 0.5 + 0.5 * math.sin(now * 0.9)
            wc = np.array([0, 120 + 100 * wave, 255], np.float32)
            out_c = out_c * (1 - 0.3 * a["wave"]) + wc * 0.3 * a["wave"]

        # laughter sparkle (comedy)
        if laugh_hit and key == "comedy":
            self.sparkle = 1.0
            self.sparkle_color = np.array(random.choice(STYLES["comedy"]["palette"]), np.float32)
        if self.sparkle > 0.01:
            out_c = out_c * (1 - self.sparkle) + self.sparkle_color * self.sparkle
            out_d = out_d + (100 - out_d) * 0.5 * self.sparkle
            self.sparkle *= math.exp(-dt / 0.35)

        # bass / loud-hit pulse
        out_d += self.v["pulse"] * 30 * min(1.5, max(0.0, bass_ratio - 1.2))
        out_d = min(out_d, max(self.v["dim_hi"] + 25, 40) if key != "idle" else 60)

        # flashes (lightning, explosions, scares)
        if self.flash:
            f = self.flash.strength(now)
            if f <= 0:
                self.flash = None
            else:
                out_c = out_c * (1 - f) + self.flash.color * f
                out_d = out_d * (1 - f) + self.flash.dim * f
        if now < self.blackout_until and not self.flash:
            out_d = MIN_DIM
            out_c = np.array([120, 0, 0], np.float32)
        return out_c, max(MIN_DIM, min(MAX_DIM, out_d))


# ================================== Events ==================================
class Flash:
    def __init__(self, name, color, dim, duration):
        self.name, self.color, self.dim = name, np.array(color, np.float32), dim
        self.start, self.duration = time.time(), duration

    def strength(self, now):
        return max(0.0, 1 - (now - self.start) / self.duration) ** 0.6


class EventDetector:
    """Lightning (picture), explosions, gunshots and scares (sound)."""

    def __init__(self):
        self.level_avg = 0.01
        self.bass_avg = 0.005
        self.prev_lum = None
        self.cooldown_until = 0.0
        self.warmup = 30

    def update(self, now, level, bass, stats, scary):
        ratio = level / (self.level_avg + 0.003)
        bass_ratio = bass / (self.bass_avg + 0.002)
        lum = stats["mean_lum"] if stats else None
        event = None
        if self.warmup > 0:
            self.warmup -= 1
        elif now >= self.cooldown_until:
            if lum is not None and self.prev_lum is not None and lum > 110 \
                    and lum > self.prev_lum * 1.8 and stats["mean_sat"] < 0.25:
                event = Flash("lightning", (200, 220, 255), 100, 0.35)
            elif scary and level > 0.05 and ratio > 3.0:
                event = Flash("SCARE", (255, 0, 0), 100, 0.5)
            elif level > 0.07 and bass_ratio > 3.0 and ratio > 2.0:
                event = Flash("explosion", (255, 110, 15), 100, 0.8)
            elif level > 0.06 and ratio > 4.0 and bass_ratio < 2.5:
                event = Flash("gunshot", (255, 235, 190), 100, 0.18)
            if event:
                self.cooldown_until = now + max(0.4, event.duration)
        self.level_avg = self.level_avg * 0.97 + level * 0.03
        self.bass_avg = self.bass_avg * 0.97 + bass * 0.03
        if lum is not None:
            self.prev_lum = lum
        return event, bass_ratio, ratio


def style_event(ev, key):
    """Make a flash fit the current style (or drop it)."""
    if key in ("idle", "romance", "sad", "calm", "party"):
        return None                                   # party already pulses on the beat
    if key in ("horror", "suspense") and ev.name in ("explosion", "gunshot"):
        return Flash("SCARE", (255, 0, 0), 100, 0.5)  # in scary scenes every big hit is a scare
    if key == "comedy" and ev.name in ("explosion", "gunshot", "SCARE"):
        return None                                   # comedy gets laughter sparkles instead
    if key == "drama" and ev.name != "lightning":
        return None
    return ev


class BeatTracker:
    def __init__(self):
        self.avg, self.last = 0.005, 0.0

    def update(self, now, bass):
        beat = bass > max(0.015, self.avg * 1.6) and now - self.last > 0.28
        self.avg = self.avg * 0.92 + bass * 0.08
        if beat:
            self.last = now
        return beat


# ================================== Helpers ==================================
def short(text, n):
    return text if len(text) <= n else text[:n - 1] + "~"


def explain(key, conf, ai, claude, heard_only):
    s = STYLES[key]
    if key == "idle":
        return "Director: IDLE - this looks like a website or desktop, not a video.\n          Lighting: " + s["look"] + "."
    if key == "cinema":
        return "Director: CINEMA - the scene type isn't clear, so the light simply follows the screen."
    parts = []
    if ai and ai.vision and not heard_only:
        c, p = ai.vision["top"][0]
        parts.append(f"saw '{c}' ({p:.0%})")
    if ai and ai.hearing and not ai.hearing.get("silent") and ai.hearing["top"]:
        c, p = ai.hearing["top"][0]
        parts.append(f"heard '{c}' ({p:.0%})")
    if claude and claude.result and claude.weight(time.time()) > 0:
        parts.append(f"Claude: \"{claude.result['scene']}\"")
    why = "; ".join(parts) if parts else "colours, brightness, motion and sound"
    return f"Director: {s['name'].upper()} ({conf:.0%}) because {why}.\n          Lighting: {s['look']}."


def claude_brief(ai, director, level, motion, brightness, black):
    lines = []
    if black:
        lines.append("Screen capture is blocked (streaming DRM) - judge from the sound readings.")
    if ai and ai.vision and not black:
        lines.append("Picture AI sees: " + ", ".join(f"{c} ({p:.0%})" for c, p in ai.vision["top"]))
        st = ai.vision["setting"]
        lines.append(f"Setting guess: {st[2]} ({st[1]:.0%})")
    if ai and ai.hearing:
        if ai.hearing.get("silent"):
            lines.append("Sound: silence")
        else:
            lines.append("Sound AI hears: " + ", ".join(f"{c} ({p:.0%})" for c, p in ai.hearing["top"]))
    top = np.argsort(-director.p)[:3]
    lines.append("Current mood estimate: " + ", ".join(f"{MOODS[i]} {director.p[i]:.0%}" for i in top))
    lines.append(f"Loudness {min(1.0, level * 5):.2f}, motion {'fast' if motion > 0.06 else 'calm'}, "
                 f"screen brightness {brightness:.0%}.")
    return "\n".join(lines)


def print_info(ai, director, claude):
    print("\n" + "-" * 70)
    if ai and ai.status == "ready":
        if ai.vision:
            print("Picture AI:", "; ".join(f"{c} {p:.0%}" for c, p in ai.vision["top"]))
            st = ai.vision["setting"]
            print(f"  setting: {st[2]} {st[1]:.0%}   not-a-video: {ai.vision['not_video']:.0%}")
        if ai.hearing:
            print("Sound AI:  ", "silence" if ai.hearing.get("silent") else
                  "; ".join(f"{c} {p:.0%}" for c, p in ai.hearing["top"]))
        print(f"  speed: picture {ai.speed.get('vision_ms', 0):.0f} ms, sound {ai.speed.get('audio_ms', 0):.0f} ms "
              f"(device: {ai.device})")
    else:
        print("AI:", ai.status if ai else "off", (ai.error or "") if ai else "")
    print("Mood estimate:")
    for i in np.argsort(-director.p):
        print(f"  {MOODS[i]:9} {'#' * int(director.p[i] * 40):40} {director.p[i]:.0%}")
    if claude:
        r = claude.result
        state = "on" if claude.enabled else "off"
        print(f"Claude ({state}, {claude.cost_text()})" + (f": {r['scene']} -> {r['mood']} | {r['reason']}" if r else ""))
        if claude.error:
            print("  last problem:", claude.error)
    print("-" * 70)


def read_keys(state):
    if msvcrt is None:
        return []
    keys = []
    while msvcrt.kbhit():
        keys.append(msvcrt.getwch().lower())
    return keys


def color_test(bulb):
    for name, rgb in [("RED", (255, 0, 0)), ("ORANGE", (255, 100, 0)), ("YELLOW", (255, 220, 0)),
                      ("GREEN", (0, 255, 0)), ("CYAN", (0, 255, 255)), ("BLUE", (0, 0, 255)),
                      ("PURPLE", (160, 0, 255)), ("PINK", (255, 0, 150)),
                      ("PEACH / skin tone", (255, 180, 137)), ("BEIGE", (230, 200, 160)),
                      ("WHITE", (255, 255, 255))]:
        print("  Bulb should be:", name)
        bulb.set_color(*rgb, 100)
        time.sleep(2)
    bulb.set_white()


def ai_only(mode):
    """--download-models / --benchmark: load the AI without the bulb."""
    print(f"Movie Light Sync {VERSION}: preparing the AI ({AI_QUALITY} quality)...")
    ai = SceneAI(AI_QUALITY, None)
    ok = ai.load()
    if not ok:
        if ai.status == "missing":
            print("The AI libraries aren't installed. Run: python -m pip install torch transformers pillow")
        else:
            print("Couldn't load the AI:", ai.error)
        return 1
    print(f"AI ready. Picture AI: {ai.speed['vision_ms']:.0f} ms per look, "
          f"sound AI: {ai.speed['audio_ms']:.0f} ms per listen (on {ai.device}).")
    if mode == "benchmark":
        if ai.speed["vision_ms"] > 1500 and AI_QUALITY == "best":
            print('Tip: this computer is a bit slow for "best". Set AI_QUALITY = "fast" in movie_lights.py.')
        else:
            print("Your laptop handles this easily.")
    return 0


# ================================== Main ==================================
def main():
    try:
        sys.stdout.reconfigure(errors="replace")      # never crash on unusual characters
    except Exception:
        pass
    args = [a.lower() for a in sys.argv[1:]]
    if "--download-models" in args:
        sys.exit(ai_only("download"))
    if "--benchmark" in args:
        sys.exit(ai_only("benchmark"))

    mode = START_MODE
    if "--mode" in args:
        i = args.index("--mode")
        if i + 1 < len(args) and (args[i + 1] in STYLES or args[i + 1] == "auto"):
            mode = args[i + 1]
    if mode not in STYLES and mode != "auto":
        mode = "auto"

    print(f"Movie Light Sync {VERSION} - AI Director")
    if mss is None:
        print("The screen capture library is missing. Run: python -m pip install mss")
        return
    bulb = NoBulb() if "--dry-run" in args else connect_bulb()
    if bulb is None:
        return
    if "--test" in args:
        color_test(bulb)
        return

    audio = None
    if pyaudio is not None:
        try:
            audio = AudioListener()
        except Exception as e:
            print(f"Sound unavailable ({e}). Picture only.")
    else:
        print("Sound unavailable (pyaudiowpatch not installed). Picture only.")

    ai = None
    if USE_AI:
        ai = SceneAI(AI_QUALITY, audio)
        ai.start()

    claude = None
    key = load_claude_key() if USE_CLAUDE else ""
    if key:
        claude = ClaudeDirector(key)
        claude.start()
        print(f"[Claude] Creative director ON ({CLAUDE_MODEL}). It gets a small screenshot every "
              f"{CLAUDE_EVERY_SECONDS}s. Press C to turn it off.")

    state = dict(mode=mode, edge=EDGE_FOCUS, subs=SUBTITLE_FILTER, flashes=FLASHES, paused=False)
    director = Director()
    engine = StyleEngine()
    events = EventDetector()
    beats = BeatTracker()
    prev_small, motion_avg = None, 0.0
    black_since, source = None, None
    last_event, last_print = "-", 0.0
    ai_announced = False
    last_t = time.time()
    last_laugh = 0.0
    last_image = None
    claude_dead_told = False
    last_hear_time, last_hear_moods = 0.0, None
    was_blocked = False
    step = 1.0 / UPDATES_PER_SEC

    print("Keys: 0 AUTO | 1 Cinema 2 Party 3 Gaming 4 Horror 5 Comedy 6 Romance 7 Sad 8 Suspense 9 Calm")
    print("      I = what the AI sees/hears, C = Claude on/off, F = flashes, E = edges, S = subtitles, "
          "P = pause, Q = quit")
    print(f"Mode: {'AUTO (AI decides)' if mode == 'auto' else STYLES[mode]['name']}")
    with (mss.MSS if hasattr(mss, "MSS") else mss.mss)() as sct:
        monitor = sct.monitors[1]
        try:
            while True:
                t0 = time.time()
                dt = min(0.5, t0 - last_t)
                last_t = t0

                for k in read_keys(state):
                    if k in MODE_KEYS:
                        state["mode"] = MODE_KEYS[k]
                        name = "AUTO (AI decides)" if state["mode"] == "auto" else STYLES[state["mode"]]["name"]
                        print(f"\n>> Mode: {name}")
                    elif k == "e":
                        state["edge"] = not state["edge"]
                        print(f"\n>> Edge focus: {'ON' if state['edge'] else 'OFF'}")
                    elif k == "s":
                        state["subs"] = not state["subs"]
                        print(f"\n>> Subtitle filter: {'ON' if state['subs'] else 'OFF'}")
                    elif k == "f":
                        state["flashes"] = not state["flashes"]
                        print(f"\n>> Flashes: {'ON' if state['flashes'] else 'OFF'}")
                    elif k == "c":
                        if claude:
                            claude.enabled = not claude.enabled
                            print(f"\n>> Claude director: {'ON' if claude.enabled else 'OFF'}")
                        else:
                            print(f"\n>> Claude isn't set up (no API key in {CLAUDE_KEY_FILE}). See HOW TO USE.txt")
                    elif k == "i":
                        print_info(ai, director, claude)
                    elif k == "p":
                        state["paused"] = not state["paused"]
                        print(f"\n>> {'Paused' if state['paused'] else 'Resumed'}")
                    elif k == "q":
                        raise KeyboardInterrupt

                if state["paused"]:
                    bulb.set_white()
                    time.sleep(0.3)
                    continue

                if ai and not ai_announced:
                    if ai.status == "ready":
                        print(f"\n[AI] Ready: picture AI {ai.speed['vision_ms']:.0f} ms, sound AI "
                              f"{ai.speed['audio_ms']:.0f} ms ({ai.device}). The Director is now AI-powered.")
                        ai_announced = True
                    elif ai.status == "missing":
                        print("\n[AI] Not installed - using the simple built-in Director. "
                              "Double-click 'Install AI.bat' to add the AI brain.")
                        ai_announced = True
                    elif ai.status == "error":
                        print(f"\n[AI] Couldn't start ({ai.error}). Using the simple built-in Director.")
                        ai_announced = True

                if claude and claude.dead and not claude_dead_told:
                    print(f"\n[Claude] Turned off: {claude.dead}.")
                    claude_dead_told = True

                # ---------- look ----------
                want_img = bool((ai and ai.wants_frame(t0)) or (claude and claude.wants(t0)))
                style_key = engine.key
                shot = analyze_screen(np.asarray(sct.grab(monitor)), state["edge"], state["subs"],
                                      STYLES[style_key]["sat"], want_image=want_img)
                if "image" in shot:
                    last_image = shot["image"]
                small = shot["small"]
                motion = 0.0
                if prev_small is not None and prev_small.shape == small.shape:
                    motion = float(np.abs(small - prev_small).mean() / 255)
                prev_small = small
                motion_avg = motion_avg * 0.7 + motion * 0.3
                is_cut = motion > 0.22
                action = min(1.0, motion_avg / 0.10)

                black_since = (black_since or t0) if shot["is_black"] else None
                blocked = bool(black_since and t0 - black_since > BLACK_SECONDS)
                screen_ok = not blocked
                new_source = "sound only (picture blocked)" if blocked else "picture + sound" if audio else "picture"
                if new_source != source:
                    source = new_source
                    print(f"\nSource: {source}")

                # ---------- listen ----------
                level, bass = audio.read() if audio else (0.0, 0.0)
                beat = beats.update(t0, bass)
                scary = engine.key in ("horror", "suspense")
                ev, bass_ratio, loud_ratio = events.update(t0, level, bass, None if blocked else shot["stats"], scary)
                if ev and state["flashes"]:
                    ev = style_event(ev, engine.key)
                    if ev:
                        engine.flash = ev
                        last_event = ev.name
                        if ev.name == "SCARE":
                            engine.blackout_until = t0 + ev.duration + 0.9

                # ---------- think ----------
                if ai and want_img and "image" in shot and screen_ok:
                    ai.offer_frame(shot["image"], t0)
                evidence = []
                ai_ready = bool(ai and ai.status == "ready")
                vis = ai.vision if ai_ready else None
                hear = ai.hearing if ai_ready else None
                if vis and screen_ok and t0 - vis["time"] < 4.0:
                    evidence.append((vis["moods"], 1.0))
                if hear and not hear.get("silent") and t0 - hear["time"] < 6.0:
                    evidence.append((hear["moods"], 1.6 if blocked else 1.0))
                if not blocked or not ai_ready:
                    evidence.append((heuristic_moods(None if blocked else shot["stats"], motion_avg, level, bass_ratio),
                                     0.25 if ai_ready else 1.0))
                cinfo = None
                if claude:
                    w = claude.weight(t0)
                    if w > 0:
                        r = claude.result
                        if r["mood"] in MI:
                            v = np.full(len(MOODS), (1 - r["confidence"]) / len(MOODS), np.float32)
                            v[MI[r["mood"]]] += r["confidence"]
                            evidence.append((v, 2.0 * w))
                        if state["mode"] == "auto":
                            cinfo = dict(r, weight=w * (0.5 + 0.5 * r["confidence"]))
                not_video = bool(vis and screen_ok and vis["not_video"] > 0.6 and level < 0.02)
                if claude and claude.result and claude.weight(t0) > 0.5 and claude.result["mood"] == "idle":
                    not_video = True
                sound_cut = False
                if hear and not hear.get("silent") and hear["time"] != last_hear_time:
                    if last_hear_moods is not None:
                        sim = float(np.dot(hear["moods"], last_hear_moods) /
                                    (np.linalg.norm(hear["moods"]) * np.linalg.norm(last_hear_moods) + 1e-9))
                        sound_cut = sim < 0.6
                    last_hear_time, last_hear_moods = hear["time"], hear["moods"]
                changed = director.update(t0, dt, evidence, is_cut or sound_cut or blocked != was_blocked, not_video)
                was_blocked = blocked

                laugh_hit = False
                if hear and not hear.get("silent") and hear["laughter"] > 0.3 and loud_ratio > 1.5 \
                        and t0 - last_laugh > 1.2:
                    laugh_hit, last_laugh = True, t0

                key = director.active if state["mode"] == "auto" else state["mode"]
                if changed and state["mode"] == "auto" and SHOW_AI_THINKING:
                    print("\n" + explain(key, director.confidence(), ai if ai_ready else None, claude, blocked))
                if claude and claude.wants(t0, urgent=changed):
                    claude.submit(last_image if screen_ok else None,
                                  claude_brief(ai if ai_ready else None, director, level, motion_avg,
                                               shot["brightness"], blocked))

                # ---------- light ----------
                tension = 0.0
                if key in ("suspense", "horror"):
                    tension = min(1.0, director.confidence() * (0.6 + 0.8 * max(0.0, loud_ratio - 0.8)))
                setting = None
                if vis and screen_ok and t0 - vis["time"] < 4.0:
                    setting = vis["setting"]
                out_c, out_d = engine.step(t0, dt, key, shot, screen_ok, action, is_cut, level, bass_ratio,
                                           beat, tension, setting, cinfo, laugh_hit)
                bulb.set_color(*out_c, out_d)

                if t0 - last_print > 1.0:
                    last_print = t0
                    label = "AUTO" if state["mode"] == "auto" else "LOCK"
                    seen = short(vis["top"][0][0], 20) if (vis and screen_ok) else "-"
                    heard = short(hear["top"][0][0], 20) if (hear and not hear.get("silent")) else "-"
                    conf = director.confidence()
                    print(f"  {label} {STYLES[key]['name']:8} {conf:4.0%} | saw: {seen:20} | heard: {heard:20}"
                          f" | {engine.effect_name:9} {last_event:9} | {int(out_d):3d}% ", end="\r")
                    last_event = "-"
                time.sleep(max(0.0, step - (time.time() - t0)))
        except KeyboardInterrupt:
            print("\nStopping, bulb back to normal.")
        finally:
            bulb.set_white()
            if audio:
                audio.close()
            if claude and claude.calls:
                print(f"[Claude] This session: {claude.cost_text()}.")


if __name__ == "__main__":
    main()
