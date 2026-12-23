#!/usr/bin/env python3
"""NEXORA video renderer: idea package JSON -> real vertical MP4.
Zero cost: Coverr non-premium stock clips (coverr.co/license), edge-tts
Egyptian Arabic voice, locally generated original music, FFmpeg montage
with burned Arabic RTL subtitles. Runs locally and on GitHub Actions.
Usage: render-video.py package.json output.mp4 [workdir]
Package: {"title": "...", "idea": "...", "voiceMode": "auto|male|female|own",
"scenes": [{"text": "..."}]}. For voiceMode=own the user's voice note path
comes from env NEXORA_USER_VOICE and is split across scenes by text length.
"""
import asyncio, base64, hashlib, json, math, os, ssl, subprocess, sys, urllib.parse, urllib.request, wave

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
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from egyptian import egyptianize
        text = egyptianize(text)
    except Exception:
        pass
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    kwargs = {"proxy": proxy} if proxy else {}
    # Human-like Egyptian prosody: questions lift, hooks slow slightly.
    if text.strip().endswith(("؟", "?")): kwargs.update(rate="+2%", pitch="+4Hz")
    elif text.strip().endswith("!"): kwargs.update(rate="+4%", pitch="+3Hz")
    else: kwargs.update(rate="-2%", pitch="+1Hz")
    await edge_tts.Communicate(text, voice, **kwargs).save(out)

def split_user_voice(texts, work, user_audio):
    """User's own voice note -> per-scene wavs split by scene text length."""
    if not user_audio or not os.path.exists(user_audio) or os.path.getsize(user_audio) < 2000:
        raise RuntimeError("voiceMode=own but user voice audio is missing")
    clean = f"{work}/user-voice-clean.wav"
    trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,"
            "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse")
    run(["ffmpeg", "-v", "error", "-y", "-i", user_audio, "-af",
         f"{trim},highpass=f=70,acompressor=threshold=-18dB:ratio=3:attack=5:release=180",
         "-ar", "48000", "-c:a", "pcm_s16le", clean])
    total = dur(clean)
    weights = [max(1, len(t.split())) for t in texts]
    wsum = sum(weights)
    durs, start = [], 0.0
    for i, w in enumerate(weights):
        seg = total * w / wsum if i < len(weights) - 1 else total - start
        dst = f"{work}/voice-scene{i}.wav"
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{seg:.3f}",
             "-i", clean, "-ar", "48000", "-c:a", "pcm_s16le", dst])
        durs.append(dur(dst)); start += seg
    print("user voice durations", [round(d, 2) for d in durs])
    return durs

def make_voice(texts, work, voice_mode="auto", user_audio=None, voice_name=None):
    if voice_mode == "own":
        return split_user_voice(texts, work, user_audio)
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
        if voice_mode == "tts" and voice_name:
            voices = (voice_name, "ar-EG-ShakirNeural", "ar-EG-SalmaNeural")
        elif voice_mode == "female":
            voices = ("ar-EG-SalmaNeural", "ar-EG-ShakirNeural")
        else:
            voices = ("ar-EG-ShakirNeural", "ar-EG-SalmaNeural")
        for voice in voices:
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

def make_subs(title, texts, starts, voice_durs, work, total=0):
    head = ("[Script Info]\nTitle: NEXORA\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n"
            "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Noto Sans Arabic,54,&H00FFFFFF,&H0000E5FF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,3,14,0,2,40,40,170,1\n"
            "Style: Title,Noto Sans Arabic,86,&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,3,16,0,8,36,36,96,1\n"
            "Style: End,Noto Sans Arabic,64,&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,3,16,0,5,36,36,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = [head,
             f"Dialogue: 1,{fmt_ass(0.12)},{fmt_ass(2.9)},Title,,0,0,0,,{{\\fad(200,350)\\fscx112\\fscy112\\t(0,350,\\fscx100\\fscy100)}}{title}\n"]
    for i, text in enumerate(texts):
        words = text.split()
        # Phrase chunks of 4-6 words, timed by word share: reads like pro captions.
        chunks, cur = [], []
        for w in words:
            cur.append(w)
            if len(cur) >= 5 or w.endswith(("،", ".", "؟", "!", ":")):
                chunks.append(cur); cur = []
        if cur:
            if chunks and len(cur) <= 2: chunks[-1] += cur
            else: chunks.append(cur)
        start = starts[i] + 0.3
        span = voice_durs[i] + 0.2
        total_words = max(1, len(words)); done = 0
        for chunk in chunks:
            a = start + span * done / total_words
            done += len(chunk)
            b = start + span * done / total_words - 0.03
            lines.append(f"Dialogue: 0,{fmt_ass(a)},{fmt_ass(b)},Default,,0,0,0,,"
                         f"{{\\fad(90,90)\\fscx106\\fscy106\\t(0,140,\\fscx100\\fscy100)}}{' '.join(chunk)}\n")
    if total > 4:
        lines.append(f"Dialogue: 1,{fmt_ass(total-2.2)},{fmt_ass(total-0.15)},End,,0,0,0,,"
                     f"{{\\fad(300,300)}}NEXORA\\Nتابعنا للمزيد\n")
    path = f"{work}/subtitles.ass"
    open(path, "w", encoding="utf-8").write("".join(lines))
    return path

def make_whoosh(work):
    """Soft transition whoosh, generated locally (filtered noise sweep)."""
    dst = f"{work}/whoosh.wav"
    if not os.path.exists(dst):
        run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
             "-i", "anoisesrc=d=0.45:c=pink:a=0.5",
             "-af", "bandpass=f=900:width_type=o:w=1.2,afade=t=in:st=0:d=0.18,"
                    "afade=t=out:st=0.2:d=0.25,volume=0.35",
             "-ar", "48000", "-c:a", "pcm_s16le", dst])
    return dst

def fetch_ai_image(prompt, dst, seed):
    """Free AI scene image (Pollinations, no key). Returns True on a real image."""
    q = urllib.parse.quote((prompt or "cinematic scene")[:300] +
                           ", cinematic vertical composition, photorealistic, warm light, no text, no watermark")
    url = (f"https://image.pollinations.ai/prompt/{q}"
           f"?width=720&height=1280&seed={seed}&nologo=true")
    req = urllib.request.Request(url, headers={"User-Agent": "NEXORA-Renderer"})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = r.read()
    if len(data) < 20000 or not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError(f"AI image invalid ({len(data)} bytes)")
    open(dst, "wb").write(data)
    return True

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
    voice_mode = pkg.get("voiceMode") or "auto"
    user_audio = os.environ.get("NEXORA_USER_VOICE") or pkg.get("userVoicePath")
    if voice_mode == "own" and not user_audio and pkg.get("userVoiceUrl"):
        user_audio = f"{work}/user-voice.ogg"
        req = urllib.request.Request(pkg["userVoiceUrl"],
                                     headers={"User-Agent": "NEXORA-Renderer"})
        with urllib.request.urlopen(req, timeout=120) as r, open(user_audio, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        print("user voice downloaded", os.path.getsize(user_audio), "bytes")
    scene_mode = pkg.get("sceneMode") or "real"
    print("voiceMode", voice_mode, "sceneMode", scene_mode)
    voice_durs = make_voice(texts, work, voice_mode, user_audio, pkg.get("voiceName"))
    scene_durs = [d + 0.55 for d in voice_durs]
    starts, acc = [], 0.0
    for i, d in enumerate(scene_durs):
        starts.append(acc - i * XFADE); acc += d
    total = acc - (n - 1) * XFADE
    print("total", round(total, 2), "scenes", n)
    if not os.path.exists(f"{work}/music.wav"):
        make_music(total + 1, work)
    subs = make_subs(title, texts, starts, voice_durs, work, total)

    seed = int(hashlib.sha256((pkg.get("idea") or title).encode()).hexdigest()[:4], 16)
    grade = ("eq=saturation=1.14:contrast=1.06:brightness=0.01,"
             "colorbalance=rs=0.07:gs=0.02:bs=-0.07:rm=0.04:bm=-0.04,"
             "curves=all='0/0 0.25/0.22 0.75/0.78 1/1',"
             "unsharp=5:5:0.6:5:5:0.0,noise=alls=3:allf=t,vignette=PI/4.5")
    inputs, fc = [], []
    for i in range(n):
        ai_img = None
        if scene_mode == "ai":
            sc = scenes[i] if i < len(scenes) else {}
            prompt = sc.get("textEn") or sc.get("visual") or pkg.get("idea") or title
            ai_img = f"{work}/ai-scene{i}.jpg"
            try:
                if sc.get("imageB64") and not os.path.exists(ai_img):
                    open(ai_img, "wb").write(base64.b64decode(sc["imageB64"]))
                    if os.path.getsize(ai_img) < 20000:
                        raise RuntimeError("Workers AI image too small")
                if not os.path.exists(ai_img):
                    fetch_ai_image(prompt, ai_img, seed + i * 17)
                print(f"AI scene {i+1} ready", os.path.getsize(ai_img), "bytes")
            except Exception as e:
                print(f"AI scene {i+1} failed ({e}); falling back to real footage")
                ai_img = None
        if ai_img:
            frames = max(30, int(scene_durs[i] * 30))
            inputs += ["-loop", "1", "-t", f"{scene_durs[i]:.3f}", "-i", ai_img]
            zoom = ("min(1+0.0016*on,1.22)" if i % 2 == 0 else "max(1.22-0.0016*on,1.02)")
            pan_x = "iw/2-(iw/zoom/2)" if i % 2 == 0 else "iw/2-(iw/zoom/2)+sin(on/45)*18"
            fc.append(f"[{i}:v]scale=1440:2560:flags=lanczos,"
                      f"zoompan=z='{zoom}':x='{pan_x}':y='ih/2-(ih/zoom/2)':d={frames}:s=720x1280:fps=30,"
                      f"{grade},setsar=1,format=yuv420p[v{i}]")
            continue
        slug, ss, cx = CLIPS[(seed + i) % len(CLIPS)]
        clip = f"{work}/clip-{slug}.mp4"
        download_clip(slug, clip)
        inputs += ["-stream_loop", "-1", "-ss", str(ss), "-t", f"{scene_durs[i]:.3f}", "-i", clip]
        frames = max(30, int(scene_durs[i] * 30))
        zoom = ("min(1+0.0011*on,1.16)" if i % 2 == 0 else "max(1.16-0.0011*on,1.01)")
        fc.append(f"[{i}:v]crop=ih*9/16:ih:(iw-ih*9/16)*{cx}:0,scale=1080:1920:flags=lanczos,"
                  f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=720x1280:fps=30,"
                  f"{grade},setsar=1,format=yuv420p[v{i}]")
    transitions = ["fade", "smoothleft", "fade", "smoothright", "circleopen"]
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
    whoosh = make_whoosh(work)
    for i in range(n - 1):
        inputs += ["-i", whoosh]
    for i in range(n):
        delay = int((starts[i] + 0.3) * 1000)
        fc.append(f"[{n+i}:a]aresample=48000,adelay={delay}|{delay}[vo{i}]")
    fc.append("".join(f"[vo{i}]" for i in range(n)) +
              f"amix=inputs={n}:normalize=0,highpass=f=70,"
              "equalizer=f=250:t=q:w=1:g=-2,equalizer=f=3200:t=q:w=1:g=2.5,"
              "acompressor=threshold=-18dB:ratio=3:attack=5:release=180[voice]")
    fc.append("[voice]asplit=2[voice_mix][voice_key]")
    fc.append(f"[{2*n}:a]atrim=0:{total:.3f},volume=0.5[music_raw]")
    fc.append("[music_raw][voice_key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[music]")
    whoosh_labels = []
    for i in range(n - 1):
        delay = max(0, int((starts[i + 1] + 0.1) * 1000))
        fc.append(f"[{2*n+1+i}:a]aresample=48000,adelay={delay}|{delay},volume=0.5[wh{i}]")
        whoosh_labels.append(f"[wh{i}]")
    mix_inputs = "[voice_mix][music]" + "".join(whoosh_labels)
    fc.append(mix_inputs + f"amix=inputs={2 + len(whoosh_labels)}:normalize=0,"
              "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(fc),
         "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "6M", "-bufsize", "12M",
         "-profile:v", "high", "-level", "4.1",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
         "-metadata", f"title={title} — NEXORA",
         "-metadata", "comment=Video clips: Coverr stock library (non-premium), coverr.co/license. Music generated locally.",
         out])
    print("DONE", out, round(total, 2), "s", os.path.getsize(out), "bytes")

if __name__ == "__main__":
    main()
