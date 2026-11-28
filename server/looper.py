"""Trouve tout seul de bons points de boucle : un passage vers la fin qui ressemble à un passage plus tôt.

Quand le jeu arrive à la fin de boucle, il saute au début de boucle : si les deux endroits se ressemblent
(même mesure, même harmonie), on n'entend pas la jonction. Sinon on boucle toute la chanson.
"""
import subprocess
from pathlib import Path

import numpy as np

import tools

RATE = 8000          # analyse grossière
HOP = 400            # 50 ms
CONTEXT = 8.0        # secondes comparées après chaque point
MIN_LOOP = 0.45      # la boucle doit couvrir au moins 45 % de la chanson
MIN_SCORE = 0.86     # en dessous : pas de jonction assez propre, on boucle toute la chanson


def _pcm(wav: Path, rate: int) -> np.ndarray:
    r = subprocess.run([tools.ffmpeg(), "-hide_banner", "-i", str(wav), "-ac", "1", "-ar", str(rate),
                        "-f", "f32le", "-"], capture_output=True, creationflags=tools.NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("Lecture audio impossible pour la boucle.")
    return np.frombuffer(r.stdout, dtype=np.float32)


def _features(x: np.ndarray) -> np.ndarray:
    """Une empreinte par tranche de 50 ms : spectre en 48 bandes (échelle log), normalisé."""
    n = 2048
    frames = (len(x) - n) // HOP
    if frames <= 0:
        return np.zeros((0, 48), dtype=np.float32)
    idx = np.arange(n)[None, :] + HOP * np.arange(frames)[:, None]
    spec = np.abs(np.fft.rfft(x[idx] * np.hanning(n), axis=1))
    edges = np.unique(np.geomspace(4, spec.shape[1] - 1, 49).astype(int))
    bands = np.add.reduceat(spec, edges[:-1], axis=1)
    feat = np.log1p(bands * 10)
    feat -= feat.mean(axis=1, keepdims=True)
    feat /= np.linalg.norm(feat, axis=1, keepdims=True) + 1e-9
    return feat.astype(np.float32)


def find_loop(wav: Path) -> dict:
    """Renvoie {"start", "end", "score", "auto"} en secondes."""
    x = _pcm(wav, RATE)
    duration = len(x) / RATE
    whole = {"start": 0.0, "end": duration, "score": 0.0, "auto": False}
    f = _features(x)
    n = len(f)
    ctx = int(CONTEXT * RATE / HOP)
    if n < ctx * 4:
        return whole

    # sim[a, b] = ressemblance moyenne des CONTEXT secondes qui suivent a et b
    sim = f @ f.T
    m = n - ctx
    acc = np.zeros((m, m), dtype=np.float32)
    for k in range(ctx):
        acc += sim[k:k + m, k:k + m]
    acc /= ctx

    a_idx, b_idx = np.meshgrid(np.arange(m), np.arange(m), indexing="ij")
    valid = (b_idx - a_idx) >= MIN_LOOP * n
    valid &= b_idx >= 0.55 * n            # fin de boucle dans la 2e moitié
    # Petit bonus pour les boucles longues (moins répétitives)
    score = np.where(valid, acc + 0.04 * (b_idx - a_idx) / n, -1)
    a, b = np.unravel_index(np.argmax(score), score.shape)
    best = float(acc[a, b])
    if best < MIN_SCORE:
        return {**whole, "score": best}

    # Réglage fin à l'échantillon près (48 kHz) : aligne les ondes autour de la jonction.
    fine_rate = 48000
    y = _pcm(wav, fine_rate)
    sa, sb = int(a * HOP / RATE * fine_rate), int(b * HOP / RATE * fine_rate)
    win, search = int(0.08 * fine_rate), int(0.03 * fine_rate)
    ref = y[sb:sb + win]
    best_d, best_c = 0, -1.0
    if len(ref) == win:
        for d in range(-search, search + 1, 4):
            s = sa + d
            if s < 0 or s + win > len(y):
                continue
            seg = y[s:s + win]
            c = float(np.dot(seg, ref) / (np.linalg.norm(seg) * np.linalg.norm(ref) + 1e-9))
            if c > best_c:
                best_c, best_d = c, d
        base = sa + best_d
        for d in range(-4, 5):  # affinage
            s = base + d
            if 0 <= s and s + win <= len(y):
                seg = y[s:s + win]
                c = float(np.dot(seg, ref) / (np.linalg.norm(seg) * np.linalg.norm(ref) + 1e-9))
                if c > best_c:
                    best_c, best_d = c, best_d + d
    start = (sa + best_d) / fine_rate
    end = sb / fine_rate
    return {"start": round(start, 4), "end": round(end, 4), "score": round(best, 3), "auto": True}
