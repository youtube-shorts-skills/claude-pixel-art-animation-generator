#!/usr/bin/env python3
"""Pixel-art explainer renderer: a JSON plan → frames → MP4 (9:16 by default). Pure Python + Pillow + FFmpeg, deterministic.

  python3 pixel.py plan.json salida/ [--cuadro SEG] [--muestra]
    --cuadro SEG  renders only that second to salida/cuadro.png (quick check)
    --muestra     every other frame and half size, for fast drafts
World and camera work at the low «base» resolution (default 180×320) and are scaled ×escala with nearest-neighbour, so every
zoom stays crisp pixel art. Plan format: ../SKILL.md («Plan»)."""
import json, math, os, random, shutil, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

args = sys.argv[1:]
if len(args) < 2: sys.exit(__doc__)
plan = json.load(open(args[0], encoding="utf-8")); out = os.path.abspath(args[1]); os.makedirs(out, exist_ok=True)
cuadro = float(args[args.index("--cuadro") + 1]) if "--cuadro" in args else None
muestra = "--muestra" in args
FPS = int(plan.get("fps", 30)); BW, BH = plan.get("base", [180, 320]); ESC = int(plan.get("escala", 6))
PAL = {k: tuple(int(v.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for k, v in plan["paleta"].items()}
FONT = ImageFont.load_default()   # Pillow's bitmap font: true pixel text at base resolution

def col(c): return PAL.get(c, PAL.get("blanco", (255, 255, 255))) if isinstance(c, str) else tuple(c)
def ease(x): x = max(0.0, min(1.0, x)); return x * x * (3 - 2 * x)

def track(keys, t, campo, defecto):
    """Interpolate a numeric field (or list) across keyframes [{"t":…, campo:…}] with ease-in-out."""
    ks = [k for k in keys if campo in k]
    if not ks: return defecto
    if t <= ks[0]["t"]: return ks[0][campo]
    for a, b in zip(ks, ks[1:]):
        if a["t"] <= t <= b["t"]:
            f = ease((t - a["t"]) / max(1e-6, b["t"] - a["t"])); va, vb = a[campo], b[campo]
            return [x + (y - x) * f for x, y in zip(va, vb)] if isinstance(va, list) else va + (vb - va) * f
    return ks[-1][campo]

def capa(d, c, t):
    if not track(c.get("anim", []), t, "visible", 1) > 0.5: return
    dx, dy = track(c.get("anim", []), t, "mover", [0, 0]); k = track(c.get("anim", []), t, "escala", 1.0)
    if c.get("parpadeo") and int(t * c["parpadeo"] * 2) % 2: return
    color = col(c.get("color", "blanco")); tipo = c["tipo"]
    if tipo in ("rect", "elipse"):
        x, y, w, h = c["xy"]; cx, cy = x + w / 2 + dx, y + h / 2 + dy; w, h = w * k, h * k
        box = [round(cx - w / 2), round(cy - h / 2), round(cx + w / 2) - 1, round(cy + h / 2) - 1]
        (d.rectangle if tipo == "rect" else d.ellipse)(box, fill=color, outline=col(c["borde"]) if c.get("borde") else None)
    elif tipo == "circulo":
        (x, y), r = c["c"], c["r"] * k; d.ellipse([round(x + dx - r), round(y + dy - r), round(x + dx + r), round(y + dy + r)], fill=color)
    elif tipo == "linea":
        pts = [(round(p[0] + dx), round(p[1] + dy)) for p in c["pts"]]
        largo = track(c.get("anim", []), t, "trazo", 1.0)   # 0→1 draws the line progressively
        if largo < 1 and len(pts) == 2:
            pts = [pts[0], (round(pts[0][0] + (pts[1][0] - pts[0][0]) * largo), round(pts[0][1] + (pts[1][1] - pts[0][1]) * largo))]
        d.line(pts, fill=color, width=int(c.get("grosor", 1)))
    elif tipo == "sprite":
        x0, y0 = c["x"] + dx, c["y"] + dy; m = c.get("colores", {}); px = int(c.get("px", 1))
        for j, fila in enumerate(c["filas"]):
            for i, ch in enumerate(fila):
                if ch in m: d.rectangle([round(x0 + i * px), round(y0 + j * px), round(x0 + i * px) + px - 1, round(y0 + j * px) + px - 1], fill=col(m[ch]))
    elif tipo == "particulas":
        x, y, w, h = c["area"]; rnd = random.Random(c.get("semilla", 1)); vx, vy = c.get("vel", [0, -8])
        n = int(track(c.get("anim", []), t, "n", c.get("n", 20)))
        for _ in range(n):
            px, py, fase = rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(0, 10)
            d.point((round(x + (px + vx * (t + fase)) % w), round(y + (py + vy * (t + fase)) % h)), fill=color)
    elif tipo == "ondas":   # animated stripes (water, tissue)
        x, y, w, h = c["xy"]; paso = c.get("paso", 6)
        for j in range(0, h, paso):
            for i in range(w):
                if (i + int(t * c.get("vel", 8)) + j) % paso < 2: d.point((x + i, y + j), fill=color)

ACENTO = {"Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U", "Ñ": "N", "Ü": "U", "¿": "?", "¡": "!"}

def escribir(d, s, x, y, color):
    """Bitmap text with Spanish accents drawn pixel by pixel (the bitmap font lacks them)."""
    s = s.upper(); cx = x; c = col(color)
    for ch in s:
        base = ACENTO.get(ch, ch); w = FONT.getlength(base)
        if ch in "¿¡":   # inverted: draw the glyph on a tile and flip it
            tile = Image.new("L", (int(w) + 1, 12), 0); ImageDraw.Draw(tile).text((0, 0), base, font=FONT, fill=255)
            tile = tile.rotate(180); d.bitmap((round(cx), round(y) + 1), tile, fill=c)
        else:
            d.text((round(cx), round(y)), base, font=FONT, fill=c)
            mx = round(cx + w / 2) - 1
            if ch in "ÁÉÍÓÚ": d.point([(mx + 1, round(y)), (mx, round(y) + 1)], fill=c)
            elif ch == "Ñ": d.point([(mx - 1, round(y) + 1), (mx, round(y)), (mx + 1, round(y) + 1), (mx + 2, round(y))], fill=c)
            elif ch == "Ü": d.point([(mx - 1, round(y)), (mx + 2, round(y))], fill=c)
        cx += w + 1   # 1 px tracking: readable words

def ancho(s): return sum(FONT.getlength(ACENTO.get(ch, ch)) + 1 for ch in s.upper()) - 1

def texto(d, s, x, y, color, fondo=None, centro=False):
    w = ancho(s); x = x - w / 2 if centro else x
    if fondo is not None: d.rectangle([x - 2, y - 2, x + w + 1, y + 11], fill=col(fondo))
    escribir(d, s, x, y, color)

def titulo(base, s, color, fondo, y):
    """Big pixel title: bitmap text drawn small and scaled ×2 (still pixel-perfect)."""
    lineas = s.split("\n"); w = int(max(ancho(l) for l in lineas)) + 4; h = 13 * len(lineas) + 3
    im = Image.new("RGBA", (w, h), col(fondo) + (255,) if fondo else (0, 0, 0, 0)); dd = ImageDraw.Draw(im)
    for i, l in enumerate(lineas): escribir(dd, l, (w - ancho(l)) / 2, 2 + 13 * i, color)
    k = 2 if w * 2 <= BW - 4 else 1   # auto-fit: ×2 when it fits the width, else ×1
    im = im.resize((w * k, h * k), Image.NEAREST); base.alpha_composite(im, ((BW - w * k) // 2, y))

def frame(t_glob):
    t0 = 0.0
    for e in plan["escenas"]:
        if t_glob < t0 + e["dur"] or e is plan["escenas"][-1]: break
        t0 += e["dur"]
    t = t_glob - t0
    mundo = Image.new("RGB", (BW, BH), col(e.get("fondo", plan.get("fondo", "negro")))); d = ImageDraw.Draw(mundo)
    for c in plan.get("comunes", []) + e.get("capas", []): capa(d, c, t)
    z = track(e.get("camara", []), t, "zoom", 1.0); cx, cy = track(e.get("camara", []), t, "centro", [BW / 2, BH / 2])
    if z > 1.001:   # pixel-exact zoom: crop a smaller window of the world and scale it back with nearest-neighbour
        w, h = BW / z, BH / z; x = min(max(cx - w / 2, 0), BW - w); y = min(max(cy - h / 2, 0), BH - h)
        mundo = mundo.crop((round(x), round(y), round(x + w), round(y + h))).resize((BW, BH), Image.NEAREST)
    base = mundo.convert("RGBA"); d = ImageDraw.Draw(base)
    for r in e.get("rotulos", []):
        if r.get("t", 0) <= t <= r.get("hasta", e["dur"]):
            if r.get("flecha"): d.line([tuple(r["pos"]), tuple(r["flecha"])], fill=col(r.get("color", "blanco")))
            texto(d, r["texto"], r["pos"][0], r["pos"][1], r.get("color", "blanco"), r.get("fondo", "negro"))
    if e.get("titulo") and e["titulo"].get("t", 0) <= t <= e["titulo"].get("hasta", e["dur"]):
        titulo(base, e["titulo"]["texto"], e["titulo"].get("color", "amarillo"), e["titulo"].get("fondo", "negro"), e["titulo"].get("y", 30))
    if e.get("contador"):
        texto(d, e["contador"], BW / 2, BH - 52, "blanco", "negro", centro=True)
    esc = ESC // 2 if muestra else ESC
    return base.convert("RGB").resize((BW * esc, BH * esc), Image.NEAREST)

total = sum(e["dur"] for e in plan["escenas"])
if cuadro is not None:
    frame(cuadro).save(os.path.join(out, "cuadro.png")); print("LISTO", os.path.join(out, "cuadro.png")); sys.exit()
dirf = os.path.join(out, "cuadros"); shutil.rmtree(dirf, ignore_errors=True); os.makedirs(dirf)
fps = FPS // 2 if muestra else FPS
for i in range(int(total * fps)): frame(i / fps).save(os.path.join(dirf, f"f_{i:05d}.png"))
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", os.path.join(dirf, "f_%05d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart", os.path.join(out, "video.mp4")], check=True)
print("LISTO", os.path.join(out, "video.mp4"))
