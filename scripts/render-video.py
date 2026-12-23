#!/usr/bin/env python3
"""NEXORA video renderer: idea package JSON -> real vertical MP4.
Zero cost: Coverr non-premium stock clips (coverr.co/license), edge-tts
Egyptian Arabic voice, locally generated original music, FFmpeg montage
with burned Arabic RTL subtitles. Runs locally and on GitHub Actions.
Usage: render-video.py package.json output.mp4 [workdir]
Package: {"title": "...", "idea": "...", "scenes": [{"text": "..."}]}
"""
import asyncio, hashlib, json, math, os, ssl, subprocess, sys, urllib.request, wave

CLIPS = [  # verified Coverr stock-library (non-premium) slugs, 1080p CDN
    ("friends-enjoying-golden-hour-7968", 2.0, 0.62),
    ("friends-walking-along-a-seashore-2985", 2.0, 0.50),
    ("friends-talking-in-the-field-2822", 2.0, 0.50),
    ("friends-drinking-coffee-and-laughing-1631", 3.0, 0.50),
    ("three-friends-walking-5128", 2.0, 0.35),
    ("girl-and-boy-studying-and-laughing-688", 2.0, 0.50),
    ("colleagues-discussing-work-351", 0.8, 0.55),
    ("young-man-typing-on-a-laptop-1550", 2.0, 0.50),
    ("a-man-typing-on-his-phone-while-sitting-on-the-curb-56", 3.0, 0.50),
]
XFADE = 0.4
ATEMPO = 1.12

def run(cmd):
    print("+", " ".join(str(c) for c in cmd[:8]), "...", flush=True)
    subprocess.run(cmd, check=True)

def dur(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
        "format=duration", "-of", "csv=p=0", path], text=True)
    return float(out.strip())

def download_clip(slug, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 100000:
        return
    url = f"https://cdn.coverr.co/videos/coverr-{slug}/1080p.mp4?download=true"
    print("download", url, flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 NEXORA-Renderer"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)

async def tts_one(text, out, voice):
    import edge_tts
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    kwargs = {"proxy": proxy} if proxy else {}
    await edge_tts.Communicate(text, voice, **kwargs).save(out)

def make_voice(texts, work):
    # Optional egress CA (local sandbox); harmless elsewhere.
    ca = "/run/hatch/egress-tls/ca-bundle.pem"
    if os.path.exists(ca):
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
            ctx.load_verify_locations(cafile=ca)
            import edge_tts.network as net, edge_tts.communicate as comm
            net.SSL_CTX = ctx; comm.SSL_CTX = ctx
        except Exception as e:
            print("ca patch skipped", e)
    durs = []
    for i, text in enumerate(texts):
        if os.path.exists(f"{work}/voice-scene{i}.wav"):
            durs.append(dur(f"{work}/voice-scene{i}.wav")); continue
        raw = f"{work}/voice-{i}.mp3"
        last = None
        for voice in ("ar-EG-ShakirNeural", "ar-EG-SalmaNeural", "ar-EG-SalmaNeural"):
            try:
                asyncio.run(tts_one(text, raw, voice))
                if os.path.getsize(raw) > 2000:
                    print(f"voice scene {i+1}: {voice}")
                    break
            except Exception as e:
                last = e; print(f"tts {voice} failed: {e}")
        else:
            raise RuntimeError(f"TTS failed for scene {i+1}: {last}")
        dst = f"{work}/voice-scene{i}.wav"
        trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,"
                "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse")
        run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af", f"{trim},atempo={ATEMPO}",
             "-ar", "48000", "-c:a", "pcm_s16le", dst])
        durs.append(dur(dst))
    print("voice durations", [round(d, 2) for d in durs])
    return durs

def write_wav(path, samples, sr=48000):
    import struct
    frames = b"".join(struct.pack("<hh", int(max(-1, min(1, x)) * 32767),
                                   int(max(-1, min(1, x)) * 32767)) for x in samples)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(frames)

def make_music(total, work):
    """Original generated music: Am-F-C-G warm pad + soft pluck. No samples."""
    sr = 48000
    n = int(total * sr)
    chords = [[110.00, 220.00, 261.63, 329.63], [87.31, 174.61, 220.00, 261.63],
               [130.81, 196.00, 261.63, 329.63], [98.00, 196.00, 246.94, 293.66]]
    bar = 4.0
    x = [0.0] * n
    for ci in range(int(total / bar) + 1):
        freqs = chords[ci % 4]
        s = ci * bar
        for j in range(int(bar * sr)):
            idx = int(s * sr) + j
            if idx >= n: break
            tt = j / sr
            env = min(tt / 0.8, 1) * min((bar - tt) / 0.8, 1)
            pad = sum(math.sin(2 * math.pi * f * tt) + 0.35 * math.sin(4 * math.pi * f * tt)
                      for f in freqs) / len(freqs)
            x[idx] += 0.15 * env * pad
        for k in range(8):
            ps = s + k * 0.5
            if ps >= total: break
            f = freqs[1 + (k % 3)] * 2
            for j in range(int(0.9 * sr)):
                idx = int(ps * sr) + j
                if idx >= n: break
                pt = j / sr
                x[idx] += 0.09 * math.exp(-pt * 4.5) * (math.sin(2 * math.pi * f * pt)
                                                        + 0.3 * math.sin(4 * math.pi * f * pt))
    for i in range(n):
        t = i / sr
        x[i] *= min(t / 1.5, 1) * min((total - t) / 2.5, 1)
    write_wav(f"{work}/music.wav", x)

def fmt_ass(s):
    cs = int(round(s * 100)); h, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"

def make_subs(title, texts, starts, voice_durs, work):
    head = ("[Script Info]\nTitle: NEXORA\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n"
            "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Noto Sans Arabic,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,3,1.5,2,36,36,150,1\n"
            "Style: Title,Noto Sans Arabic,80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,4,2,8,30,30,84,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = [head, f"Dialogue: 1,{fmt_ass(0.15)},{fmt_ass(2.8)},Title,,0,0,0,,{{\\fad(250,400)}}{title}\n"]
    for i, text in enumerate(texts):
        # split long scene text into two cues by words
        words = text.split()
        if len(words) > 9:
            half = len(words) // 2
            parts = [" ".join(words[:half]), " ".join(words[half:])]
        else:
            parts = [text]
        start = starts[i] + 0.3
        span = voice_durs[i] + 0.2
        for j, part in enumerate(parts):
            a = start + span * j / len(parts)
            b = start + span * (j + 1) / len(parts) - 0.04
            lines.append(f"Dialogue: 0,{fmt_ass(a)},{fmt_ass(b)},Default,,0,0,0,,{{\\fad(120,120)}}{part}\n")
    path = f"{work}/subtitles.ass"
    open(path, "w", encoding="utf-8").write("".join(lines))
    return path

def main():
    pkg_path, out = sys.argv[1], sys.argv[2]
    work = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nexora-render"
    os.makedirs(work, exist_ok=True)
    pkg = json.load(open(pkg_path, encoding="utf-8"))
    title = (pkg.get("title") or pkg.get("idea") or "NEXORA").strip()[:60]
    scenes = pkg.get("scenes") or []
    texts = [str(s.get("text") or s.get("script") or "").strip() for s in scenes]
    texts = [t for t in texts if t][:10]
    if len(texts) < 3:
        raise SystemExit("package needs at least 3 scene texts")
    n = len(texts)
    voice_durs = make_voice(texts, work)
    scene_durs = [d + 0.55 for d in voice_durs]
    starts, acc = [], 0.0
    for i, d in enumerate(scene_durs):
        starts.append(acc - i * XFADE); acc += d
    total = acc - (n - 1) * XFADE
    print("total", round(total, 2), "scenes", n)
    if not os.path.exists(f"{work}/music.wav"):
        make_music(total + 1, work)
    subs = make_subs(title, texts, starts, voice_durs, work)

    seed = int(hashlib.sha256((pkg.get("idea") or title).encode()).hexdigest()[:4], 16)
    inputs, fc = [], []
    for i in range(n):
        slug, ss, cx = CLIPS[(seed + i) % len(CLIPS)]
        clip = f"{work}/clip-{slug}.mp4"
        download_clip(slug, clip)
        # loop short clips if needed
        inputs += ["-stream_loop", "-1", "-ss", str(ss), "-t", f"{scene_durs[i]:.3f}", "-i", clip]
        fc.append(f"[{i}:v]crop=ih*9/16:ih:(iw-ih*9/16)*{cx}:0,scale=720:1280:flags=lanczos,"
                  f"fps=30,eq=saturation=1.12:contrast=1.05:brightness=0.01,"
                  f"colorbalance=rs=0.06:gs=0.02:bs=-0.06,vignette=PI/5,setsar=1,format=yuv420p[v{i}]")
    transitions = ["fade", "slideleft", "fade", "slideright"]
    prev, offset = "v0", 0.0
    for i in range(1, n):
        offset += scene_durs[i - 1] - XFADE
        label = "vx" if i == n - 1 else f"x{i}"
        fc.append(f"[{prev}][v{i}]xfade=transition={transitions[(i-1) % 4]}:duration={XFADE}:"
                  f"offset={offset:.3f}[{label}]")
        prev = label
    fc.append(f"[vx]ass=filename={subs},fade=t=in:st=0:d=0.4,"
              f"fade=t=out:st={total-0.6:.3f}:d=0.6,format=yuv420p[vout]")
    for i in range(n):
        inputs += ["-i", f"{work}/voice-scene{i}.wav"]
    inputs += ["-i", f"{work}/music.wav"]
    for i in range(n):
        delay = int((starts[i] + 0.3) * 1000)
        fc.append(f"[{n+i}:a]aresample=48000,adelay={delay}|{delay}[vo{i}]")
    fc.append("".join(f"[vo{i}]" for i in range(n)) +
              f"amix=inputs={n}:normalize=0,highpass=f=70,"
              "acompressor=threshold=-18dB:ratio=3:attack=5:release=180[voice]")
    fc.append("[voice]asplit=2[voice_mix][voice_key]")
    fc.append(f"[{2*n}:a]atrim=0:{total:.3f},volume=0.5[music_raw]")
    fc.append("[music_raw][voice_key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[music]")
    fc.append("[voice_mix][music]amix=inputs=2:normalize=0,"
              "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(fc),
         "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
         "-metadata", f"title={title} — NEXORA",
         "-metadata", "comment=Video clips: Coverr stock library (non-premium), coverr.co/license. Music generated locally.",
         out])
    print("DONE", out, round(total, 2), "s", os.path.getsize(out), "bytes")

if __name__ == "__main__":
    main()
