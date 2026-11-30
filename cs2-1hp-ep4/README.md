# «1 HP против пятерых» · Серия 4 — 2D-мультфильм для TikTok (CS2)

- `ep4_tiktok.mp4` — 1080×1920, **60 к/с**, 30 с, H.264 CRF 16 (~6,3 Мбит/с), **стерео** AAC 256k, громкость −14 LUFS.
- `cartoon.html` — исходник анимации (canvas) с постобработкой `postFX`: цветокор, bloom (свечение), виньетка, плёночное зерно; пылинки, боке, конусы света, контактные тени.
- `tools/audio.py` — стерео-сведение: голос по центру, музыка с Haas-расширением и реверберацией, эффекты с панорамой, мягкая компрессия.
- `vo/*.wav` — реплики (ElevenLabs): n1–n3 — рассказчик (Pavel), p1 — сын (Egor), mom1 — мама (Liubava), mgr — менеджер (Unreality2ime).

## Пересборка
```bash
python3 tools/audio.py vo mix.wav
node tools/render.js frames frames 60
ffmpeg -framerate 60 -i frames/f_%05d.png -i mix.wav -af "loudnorm=I=-14:TP=-1.5:LRA=11" -ar 48000 \
  -c:v libx264 -preset slow -crf 16 -pix_fmt yuv420p -c:a aac -b:a 256k -shortest -movflags +faststart ep4_tiktok.mp4
```
