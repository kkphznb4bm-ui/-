"""Звук «1 HP» · Серия 4 — СТЕРЕО. Голос по центру, музыка расширена (Haas + лёгкая реверберация),
эффекты разведены по каналам, мягкая компрессия. Без сирен и резких звуков.
Использование: python3 audio.py <папка с репликами|-> <out.wav>"""
import sys, wave, os, numpy as np
SR = 44100; DUR = 30.0
vo_dir, out = sys.argv[1], sys.argv[2]
USE_VO = vo_dir != '-'
N = int(SR * DUR); rng = np.random.default_rng(4)
T = lambda d: np.arange(int(SR * d)) / SR
voice = np.zeros(N); music = np.zeros(N); fxL = np.zeros(N); fxR = np.zeros(N)
def put(buf, sig, t, g=1.0):
    i = int(t * SR); n = min(len(sig), len(buf) - i)
    if n > 0 and i >= 0: buf[i:i + n] += sig[:n] * g
def fx(sig, t, g=1.0, pan=0.0):
    # pan: -1 лево … +1 право (равномощная панорама)
    a = (pan + 1) * np.pi / 4
    put(fxL, sig, t, g * np.cos(a)); put(fxR, sig, t, g * np.sin(a))
def readwav(p):
    w = wave.open(p); a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float) / 32768
    return a[::2] if w.getnchannels() == 2 else a
def lp(x, k=40): return np.convolve(x, np.ones(k) / k, 'same')
def kick(): t = T(.35); return np.sin(2 * np.pi * (50 + 110 * np.exp(-t * 25)) * t) * np.exp(-t * 9)
def hat(): return lp(rng.standard_normal(int(SR * .05)), 2) * np.exp(-T(.05) * 80) * .25
def snare(): d = .2; return (lp(rng.standard_normal(int(SR * d)), 3) * .5 + np.sin(2 * np.pi * 190 * T(d)) * .4) * np.exp(-T(d) * 18)
def ding(f=1320): t = T(.8); return (np.sin(2 * np.pi * f * t) + .4 * np.sin(2 * np.pi * f * 2.01 * t)) * np.exp(-t * 5) * .45
def chime():
    o = np.zeros(int(SR * 1.4))
    for i, f in enumerate([523, 659, 784, 1047]): put(o, ding(f) * .5, i * .09)
    return o
def whoosh(d=.5): n = lp(rng.standard_normal(int(SR * d)), 30); t = T(d); return n * np.sin(np.pi * t / d) ** 2 * 2.2
def soft_shot(): d = .3; return lp(rng.standard_normal(int(SR * d)), 12) * np.exp(-T(d) * 22) * 1.1 + kick()[:int(SR * d)] * .45
def pop(f=800): t = T(.1); return np.sin(2 * np.pi * (f + 700 * t) * t) * np.exp(-t * 35)
def tick(): t = T(.04); return np.sin(2 * np.pi * 2600 * t) * np.exp(-t * 120) * .5
def pen(d): return lp(rng.standard_normal(int(SR * d)), 8) * .25 * (0.6 + .4 * np.sin(2 * np.pi * 7 * T(d)))
def spoon(): t = T(.25); return (np.sin(2 * np.pi * 3100 * t) + np.sin(2 * np.pi * 4700 * t)) * np.exp(-t * 25) * .25
def typing(d):
    o = np.zeros(int(SR * d))
    for i in range(int(d * 8)): put(o, pop(2400 + rng.random() * 900)[:int(SR * .03)] * .35, i / 8 + rng.random() * .03)
    return o
def riser(d): t = T(d); return np.sin(2 * np.pi * (180 * t + 260 * t * t / d)) * (t / d) ** 2 * .25
def pad(d, freqs, g=.05):
    t = T(d); s = sum(np.sin(2 * np.pi * f * t + i) for i, f in enumerate(freqs))
    return s * np.minimum(1, t / .8) * np.minimum(1, (d - t) / .8) * g

# ---- музыка ----
beat = 60 / 90
def section(t0, t1, chords, drums=True, g=1.0, oct_=1.0):
    b = 0; t = t0
    while t < t1:
        if drums:
            if b % 2 == 0: put(music, kick() * .55, t, g)
            if b % 4 == 2: put(music, snare() * .28, t, g)
            put(music, hat(), t + beat / 2, .45 * g)
        if b % 4 == 0:
            ch = chords[(b // 4) % len(chords)]; d = min(beat * 4, t1 - t)
            put(music, pad(d, [f * oct_ for f in ch], .045), t, g)
        b += 1; t += beat
section(0.0, 4.6, [(220, 277, 330)], drums=False, g=.8, oct_=.5)           # повтор: тягучий пэд
section(4.6, 8.6, [(196, 247, 294)], drums=False, g=.8, oct_=.5)
section(9.95, 18.9, [(262, 330, 392), (220, 277, 330), (175, 220, 262), (196, 247, 294)], drums=True, g=1.0)
section(18.9, 22.3, [(262, 330, 392), (294, 370, 440)], drums=True, g=1.1)  # логотип — чуть ярче
section(22.3, 26.0, [(110, 131, 165)], drums=False, g=1.0, oct_=1.0)       # donk — мрачно
section(26.0, 29.5, [(220, 277, 330), (196, 247, 294)], drums=True, g=.8)

# ---- голос ----
VO = [('n1', .05), ('n2', 4.75), ('p1', 8.75), ('mom1', 10.1), ('mgr', 16.55), ('n3', 22.45)]
duck = np.ones(N)
if USE_VO:
    for name, st in VO:
        a = readwav(os.path.join(vo_dir, name + '.wav'))
        a = a / (np.abs(a).max() + 1e-9)
        put(voice, a, st, .85)
        duck[int(max(0, st - .1) * SR):int((st + len(a) / SR + .15) * SR)] = .38
duck = np.convolve(duck, np.ones(4410) / 4410, 'same')

# ---- эффекты (мягкие, с панорамой) ----
for i in range(5): fx(tick(), .2 + i * .9, .35, -.6 + i * .3)          # тикающий таймкод повтора
fx(whoosh(1.6), 1.5, .25, -.7); fx(whoosh(1.6), 2.4, .25, .7)            # пули пролетают слева и справа
fx(riser(1.0), 3.6, .6, 0)
fx(soft_shot(), 5.0, .55, -.8); fx(soft_shot(), 5.0, .55, .8)           # попадание — одновременно в оба уха
fx(chime(), 5.9, .35, 0)
fx(whoosh(.4), 8.5, .2, 0)
fx(spoon(), 10.4, .5, .4); fx(spoon(), 11.3, .4, .5)
fx(whoosh(.4), 12.85, .2, 0)
for i in range(6): fx(spoon(), 13.4 + i * .5 + rng.random() * .15, .3, [-.6, 0, .6][i % 3])  # ужин — ложки с трёх мест
fx(pen(.5), 17.4, .5, -.3); fx(pen(.5), 17.8, .5, .3)                    # две подписи
fx(chime(), 18.95, .5, 0); fx(riser(.8), 18.3, .5, 0)
for i in range(8): fx(pop(900 + i * 70)[:int(SR * .05)], 19.9 + i * .12, .2, -.8 + i * .22)
fx(typing(2.0), 22.9, .55, .2)
fx(chime(), 26.05, .35, 0)

# ---- сведение в стерео ----
def reverb(x, g=.25):
    y = x.copy()
    for d, a in [(0.031, .5), (0.047, .4), (0.071, .3), (0.113, .2)]:
        k = int(d * SR); y[k:] += x[:-k] * a * g
    return y
mus = reverb(music * duck * .55, .8)
haas = int(.012 * SR)
musR = np.concatenate([np.zeros(haas), mus[:-haas]])
L = voice + mus + fxL
R = voice + musR * .95 + fxR
# мягкая компрессия + лимитер
def comp(x):
    env = np.sqrt(np.convolve(x * x, np.ones(1323) / 1323, 'same')) + 1e-6
    gain = np.minimum(1, (0.25 / env) ** .35)
    return np.tanh(x * gain * 1.25) * .92
L, R = comp(L), comp(R)
fade = np.clip((DUR - np.arange(N) / SR) / 1.2, 0, 1); L *= fade; R *= fade
st = np.empty(2 * N); st[0::2] = L; st[1::2] = R
w = wave.open(out, 'w'); w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((st * 32767).astype(np.int16).tobytes()); w.close()
print('ok', out)
