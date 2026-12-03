import os
import wave
import math
import numpy as np


VALID_BGM_STYLES = {'none', 'upbeat', 'chill', 'epic'}


def normalize_bgm_style(val):
    v = (val or 'none').strip().lower()
    return v if v in VALID_BGM_STYLES else 'none'


def _midi_to_hz(midi_note):
    return 440.0 * (2.0 ** ((midi_note - 69.0) / 12.0))


def _synthesize_bgm_wav(out_path, style='upbeat', duration_sec=10.0, sr=22050):
    """Synthesize a clean, royalty-free musical backing track (chords + bass + drums) as 16-bit PCM WAV."""
    duration_sec = max(2.5, min(120.0, float(duration_sec)))
    n_samples = int(round(duration_sec * sr))
    t = np.linspace(0.0, duration_sec, n_samples, endpoint=False, dtype=np.float32)
    mix = np.zeros(n_samples, dtype=np.float32)

    if style == 'upbeat':
        bpm = 124.0
        # Uplifting Pop/Fitness progression: C - G - Am - F
        chords = [
            [60, 64, 67, 72],
            [55, 59, 62, 67],
            [57, 60, 64, 69],
            [53, 57, 60, 65],
        ]
        bass_notes = [36, 43, 45, 41]
        pad_gain, bass_gain, kick_gain, hat_gain = 0.22, 0.26, 0.34, 0.08
    elif style == 'chill':
        bpm = 90.0
        # Warm Lo-Fi progression: Fmaj7 - Em7 - Dm7 - Cmaj7
        chords = [
            [53, 57, 60, 64],
            [52, 55, 59, 62],
            [50, 53, 57, 60],
            [48, 52, 55, 59],
        ]
        bass_notes = [41, 40, 38, 36]
        pad_gain, bass_gain, kick_gain, hat_gain = 0.26, 0.22, 0.22, 0.045
    else:  # epic
        bpm = 108.0
        # Motivational Cinematic progression: Am - F - C - G
        chords = [
            [57, 60, 64, 69],
            [53, 57, 60, 65],
            [60, 64, 67, 72],
            [55, 59, 62, 67],
        ]
        bass_notes = [33, 41, 36, 43]
        pad_gain, bass_gain, kick_gain, hat_gain = 0.25, 0.28, 0.30, 0.06

    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4.0
    total_bars = int(math.ceil(duration_sec / bar_sec))

    # 1. Warm harmonic chord pad + gentle pluck per bar
    for bar_idx in range(total_bars):
        start_s = bar_idx * bar_sec
        end_s = min(duration_sec, (bar_idx + 1) * bar_sec)
        i0 = int(round(start_s * sr))
        i1 = min(n_samples, int(round(end_s * sr)))
        if i1 <= i0:
            continue
        seg_t = t[i0:i1] - start_s
        seg_len = end_s - start_s
        # Soft attack / release envelope
        env = np.minimum(1.0, seg_t / 0.08) * np.minimum(1.0, np.maximum(0.0, (seg_len - seg_t) / 0.12))
        chord = chords[bar_idx % len(chords)]
        pad = np.zeros(i1 - i0, dtype=np.float32)
        for note in chord:
            hz = _midi_to_hz(note)
            pad += 0.65 * np.sin(2.0 * np.pi * hz * seg_t) + 0.25 * np.sin(4.0 * np.pi * hz * seg_t)
        pad = (pad / max(1, len(chord))) * env * pad_gain
        mix[i0:i1] += pad

        # Sub-bass pulse
        b_hz = _midi_to_hz(bass_notes[bar_idx % len(bass_notes)])
        b_pulse = np.exp(-3.2 * (seg_t % beat_sec))
        mix[i0:i1] += np.sin(2.0 * np.pi * b_hz * seg_t) * b_pulse * env * bass_gain

    # 2. Punchy kick on every beat & crisp hi-hat on off-beats
    rng = np.random.default_rng(42)
    total_beats = int(math.ceil(duration_sec / beat_sec))
    kick_len = int(0.14 * sr)
    k_t = np.linspace(0.0, 0.14, kick_len, endpoint=False, dtype=np.float32)
    k_freq = 120.0 * np.exp(-26.0 * k_t) + 42.0
    k_phase = 2.0 * np.pi * np.cumsum(k_freq) / sr
    kick_wave = np.sin(k_phase) * np.exp(-18.0 * k_t) * kick_gain

    hat_len = int(0.045 * sr)
    h_t = np.linspace(0.0, 0.045, hat_len, endpoint=False, dtype=np.float32)
    hat_noise = rng.standard_normal(hat_len).astype(np.float32)
    # High-pass simple difference for crisp hat shimmer
    hat_hp = np.diff(hat_noise, prepend=0.0)
    hat_wave = hat_hp * np.exp(-55.0 * h_t) * hat_gain

    for b in range(total_beats):
        pos = int(round(b * beat_sec * sr))
        if pos < n_samples:
            end_k = min(n_samples, pos + kick_len)
            mix[pos:end_k] += kick_wave[:end_k - pos]
        off_pos = int(round((b + 0.5) * beat_sec * sr))
        if off_pos < n_samples:
            end_h = min(n_samples, off_pos + hat_len)
            mix[off_pos:end_h] += hat_wave[:end_h - off_pos]

    # 3. Gentle fade-in (0.3s) & smooth fade-out (1.2s)
    fade_in_n = min(n_samples // 4, int(0.3 * sr))
    fade_out_n = min(n_samples // 3, int(1.2 * sr))
    if fade_in_n > 1:
        mix[:fade_in_n] *= np.linspace(0.0, 1.0, fade_in_n, dtype=np.float32)
    if fade_out_n > 1:
        mix[-fade_out_n:] *= np.linspace(1.0, 0.0, fade_out_n, dtype=np.float32)

    # Soft limiter & convert to int16 PCM
    peak = float(np.max(np.abs(mix))) if n_samples else 1.0
    if peak > 0.92:
        mix = mix * (0.92 / peak)
    pcm = np.clip(mix * 32767.0, -32768.0, 32767.0).astype(np.int16)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with wave.open(out_path, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_path


def get_or_create_bgm_wav(cache_dir, style, duration_sec):
    """Return path to synthesized royalty-free BGM WAV matching the requested style and clip duration."""
    style = normalize_bgm_style(style)
    if style == 'none':
        return None
    dur_bucket = max(4, int(math.ceil(duration_sec)) + 1)
    fname = f"bgm_{style}_{dur_bucket}s.wav"
    out_path = os.path.join(cache_dir, fname)
    if os.path.exists(out_path) and os.path.getsize(out_path) > 1000:
        return out_path
    return _synthesize_bgm_wav(out_path, style=style, duration_sec=float(dur_bucket))
