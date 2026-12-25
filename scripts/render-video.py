#!/usr/bin/env python3
"""ZAFI video renderer: idea package JSON -> real vertical MP4.
Zero cost: REAL moving Pexels stock video clips (pexels.com/license) —
never animated stills for sceneMode=real; the clip's own motion plays at
natural speed. With PEXELS_API_KEY set, each scene is searched on Pexels
by its stockQuery/visual; without a key a curated verified Pexels CDN
library is used. edge-tts Egyptian Arabic voice, locally generated
original music, FFmpeg montage with burned Arabic RTL subtitles that
match the spoken words exactly. Runs locally and on GitHub Actions.
Usage: render-video.py package.json output.mp4 [workdir]
Package: {"title": "...", "idea": "...", "voiceMode": "auto|male|female|own",
"scenes": [{"text": "..."}]}. For voiceMode=own the user's voice note path
comes from env NEXORA_USER_VOICE and is split across scenes by text length.
"""
import asyncio, base64, hashlib, json, math, os, ssl, subprocess, sys, urllib.parse, urllib.request, wave

# Curated REAL Pexels video clips (IDs verified on pexels.com search
# 2026-12-25): (pexels_id, topic, start_sec, crop_x). People actually
# move/talk/work in these — no stills, no zoompan freeze.
PEXELS_CLIPS = [
    (5977139, "businessman city laptop", 1.0, 0.50),
    (8519534, "team brainstorming meeting", 1.0, 0.50),
    (4974884, "developer coding computer", 1.0, 0.50),
    (6248593, "creative team office", 1.0, 0.50),
    (4841394, "person typing laptop", 1.0, 0.50),
    (8631874, "office team working", 1.0, 0.50),
    (5977123, "businessman cafe laptop", 1.0, 0.50),
    (4443247, "freelance online work", 1.0, 0.50),
    (11274341, "code on screen", 1.0, 0.50),
    (4928295, "man working laptop", 1.0, 0.50),
    (5827855, "typing laptop closeup", 1.0, 0.50),
    (5473850, "programming screen", 1.0, 0.50),
    # Vegetable market (frames verified 2026-12-25): real sellers,
    # onions/potatoes/greens stalls, people moving and weighing.
    (29695848, "vegetable market seller fresh tomatoes onions potatoes stall", 2.0, 0.50),
    (29695858, "vegetable market seller fresh greens vegetables stall", 2.0, 0.50),
    (30802352, "vegetable market seller fresh vegetables street stall", 2.0, 0.50),
]
# Arabic topic -> English Pexels search query (scene matching).
TOPIC_QUERIES = [
    (("خضار", "سوق", "بياع", "بائع", "طماطم"), "vegetable market seller"),
    (("طبخ", "أكل", "وصفة", "مطبخ"), "cooking kitchen food"),
    (("رياضة", "تمرين", "جيم", "لياقة"), "workout gym fitness"),
    (("دراسة", "مذاكرة", "تعليم", "طالب"), "student studying"),
    (("شغل", "عمل", "بيزنس", "مشروع", "تسويق"), "business team office working"),
    (("برمجة", "كود", "تطبيق", "موقع", "تقنية", "ذكاء"), "developer coding laptop"),
    (("سفر", "رحلة", "مدينة"), "city travel walking"),
    (("صبر", "هدوء", "طبيعة", "بحر"), "sunrise nature calm sea"),
    (("فلوس", "مال", "ربح", "استثمار"), "business success city"),
    (("صحة", "دكتور", "عيادة"), "doctor clinic health"),
    (("موبايل", "هاتف", "تيليجرام", "رسالة"), "person using smartphone"),
    (("قهوة", "صحاب", "أصدقاء"), "friends coffee laughing"),
]
XFADE = 0.4
# Max voice quality (zero cost): ar-EG Edge Neural (Shakir/Salma) at
# natural speed — no atempo speedup (it thinned the voice) — then a
# broadcast chain: highpass, presence EQ, gentle compression, loudnorm.
ATEMPO = 1.0
VOICE_CHAIN = ("highpass=f=70,equalizer=f=180:width_type=o:width=1:g=1.5,"
               "equalizer=f=3200:width_type=o:width=1:g=2,"
               "acompressor=threshold=-18dB:ratio=3:attack=5:release=180,"
               "loudnorm=I=-15:TP=-1.5:LRA=9")

def run(cmd):
    print("+", " ".join(str(c) for c in cmd[:8]), "...", flush=True)
    subprocess.run(cmd, check=True)

def dur(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
        "format=duration", "-of", "csv=p=0", path], text=True)
    return float(out.strip())

def _download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 ZAFI-Renderer"})
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    if os.path.getsize(dest) < 100000:
        raise RuntimeError(f"clip too small ({os.path.getsize(dest)} bytes)")

def pexels_cdn_urls(vid):
    # Pexels public CDN file variants, best-first for vertical crop.
    for fps in (25, 30, 24, 50, 60):
        for size in ("hd_1920_1080", "uhd_2560_1440", "hd_1366_720",
                     "uhd_3840_2160", "hd_1280_720", "hd_1080_1920",
                     "uhd_1440_2560"):
            yield (f"https://videos.pexels.com/video-files/{vid}/"
                   f"{vid}-{size}_{fps}fps.mp4")

def download_pexels(vid, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 100000:
        return dest
    last = None
    for url in pexels_cdn_urls(vid):
        try:
            print("pexels download", url, flush=True)
            _download(url, dest)
            return dest
        except Exception as e:
            last = e
    # Newer Pexels clips have no guessable CDN filename; the official
    # free-download endpoint serves the file directly.
    try:
        print("pexels download endpoint", vid, flush=True)
        _download(f"https://www.pexels.com/download/video/{vid}/", dest)
        return dest
    except Exception as e:
        last = e
    raise RuntimeError(f"pexels {vid} download failed: {last}")

def scene_query(scene, idea, text):
    q = (scene or {}).get("stockQuery") or (scene or {}).get("query")
    if q and all(ord(c) < 128 for c in str(q)):
        return str(q)[:80]
    hay = f"{idea or ''} {text or ''} {(scene or {}).get('visual') or ''}"
    for keys, query in TOPIC_QUERIES:
        if any(k in hay for k in keys):
            return query
    return "person using smartphone working"

def pexels_search_clip(query, dest, seed_i=0):
    """Real Pexels search per scene when a free API key is configured."""
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    url = ("https://api.pexels.com/videos/search?per_page=10&orientation=portrait&query="
           + urllib.parse.quote(query))
    req = urllib.request.Request(url, headers={"Authorization": key,
                                                "User-Agent": "ZAFI-Renderer"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    videos = data.get("videos") or []
    if not videos:
        return None
    video = videos[seed_i % len(videos)]
    files = [f for f in (video.get("video_files") or [])
             if f.get("link") and (f.get("height") or 0) >= 720]
    if not files:
        return None
    files.sort(key=lambda f: abs((f.get("height") or 0) - 1280))
    print(f"pexels search '{query}' -> video {video.get('id')}", flush=True)
    _download(files[0]["link"], dest)
    return dest

async def tts_one(text, out, voice):
    import edge_tts
    # text is already the exact spoken/subtitle string (egyptianized once
    # in main); do not transform again or speech and captions diverge.
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    kwargs = {"proxy": proxy} if proxy else {}
    # Human-like Egyptian prosody at natural pace: questions lift a
    # little, statements stay calm and clear (slower = clearer Arabic).
    if text.strip().endswith(("؟", "?")): kwargs.update(rate="-1%", pitch="+3Hz")
    elif text.strip().endswith("!"): kwargs.update(rate="+1%", pitch="+2Hz")
    else: kwargs.update(rate="-4%", pitch="+0Hz")
    kwargs["volume"] = "+6%"
    await edge_tts.Communicate(text, voice, **kwargs).save(out)

def split_user_voice(texts, work, user_audio):
    """User's own voice note -> per-scene wavs split by scene text length."""
    if not user_audio or not os.path.exists(user_audio) or os.path.getsize(user_audio) < 2000:
        raise RuntimeError("voiceMode=own but user voice audio is missing")
    clean = f"{work}/user-voice-clean.wav"
    trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,"
            "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse")
    run(["ffmpeg", "-v", "error", "-y", "-i", user_audio, "-af",
         f"{trim},{VOICE_CHAIN}",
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
            voices = ("ar-EG-SalmaNeural", "ar-EG-SalmaNeural", "ar-EG-ShakirNeural")
        else:
            # Retry the same voice first: one transient TTS failure must
            # not flip the narrator gender mid-video.
            voices = ("ar-EG-ShakirNeural", "ar-EG-ShakirNeural", "ar-EG-SalmaNeural")
        for voice in voices:
            try:
                asyncio.run(tts_one(text, raw, voice))
                if os.path.getsize(raw) > 2000:
                    print(f"voice scene {i+1}: {voice}")
                    break
            except Exception as e:
                last = e; print(f"tts {voice} failed: {e}")
        else:
            # Voice fallback: generated warm tone bed; subtitles carry words.
            print(f"TTS failed scene {i+1} ({last}); using generated audio bed")
            secs = max(2.0, min(6.0, len(text.split()) * 0.45))
            dst = f"{work}/voice-scene{i}.wav"
            run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
                 "-i", f"sine=frequency=220:duration={secs:.2f}",
                 "-af", "volume=0.08,afade=t=in:st=0:d=0.2,afade=t=out:st=" + f"{secs-0.3:.2f}:d=0.3",
                 "-ar", "48000", "-c:a", "pcm_s16le", dst])
            durs.append(dur(dst)); continue
        dst = f"{work}/voice-scene{i}.wav"
        trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,"
                "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse")
        run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af",
             f"{trim},atempo={ATEMPO},{VOICE_CHAIN}",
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
    head = ("[Script Info]\nTitle: ZAFI\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n"
            "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Noto Sans Arabic,54,&H00FFFFFF,&H0000E5FF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,3,14,0,2,40,40,170,1\n"
            "Style: Title,Noto Sans Arabic,86,&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,3,16,0,8,36,36,96,1\n"
            "Style: End,Noto Sans Arabic,64,&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,3,16,0,5,36,36,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    # No duplicate title card when the title is the first spoken line
    # (it overlapped the subtitle and looked broken).
    norm = lambda s: "".join(ch for ch in str(s) if ch.isalnum())
    show_title = bool(title) and norm(title) not in norm(texts[0] if texts else "")
    lines = [head]
    if show_title:
        lines.append(f"Dialogue: 1,{fmt_ass(0.12)},{fmt_ass(2.9)},Title,,0,0,0,,{{\\fad(200,350)\\fscx112\\fscy112\\t(0,350,\\fscx100\\fscy100)}}{title}\n")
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
    if total > 6:
        # End card only in the final beat, never over the last subtitle.
        last_sub_end = (starts[-1] + 0.3 + voice_durs[-1] + 0.2) if starts else 0
        end_start = max(total - 1.3, last_sub_end + 0.05)
        if end_start < total - 0.4:
            lines.append(f"Dialogue: 1,{fmt_ass(end_start)},{fmt_ass(total-0.1)},End,,0,0,0,,"
                         f"{{\\fad(250,250)}}ZAFI | زافي\\Nتابعنا للمزيد\n")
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
    req = urllib.request.Request(url, headers={"User-Agent": "ZAFI-Renderer"})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = r.read()
    if len(data) < 20000 or not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError(f"AI image invalid ({len(data)} bytes)")
    open(dst, "wb").write(data)
    return True

def quality_gate(out, total, starts):
    """Refuse to deliver a broken MP4: exact 720x1280, duration close to
    plan, audible voice (not silence), and non-black scene frames."""
    probe = subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=p=0", out],
        text=True).strip()
    if probe != "720,1280":
        raise SystemExit(f"quality gate: bad dimensions {probe}")
    d = dur(out)
    if abs(d - total) > 0.8:
        raise SystemExit(f"quality gate: duration {d:.2f} vs planned {total:.2f}")
    vol = subprocess.run(
        ["ffmpeg", "-i", out, "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True).stderr
    mean = [ln for ln in vol.splitlines() if "mean_volume" in ln]
    if mean:
        db = float(mean[0].split("mean_volume:")[1].split("dB")[0])
        print("quality gate mean_volume", db, "dB")
        if db < -35:
            raise SystemExit("quality gate: audio too quiet/silent")
    for i, s in enumerate(starts):
        t = max(0.2, min(total - 0.3, s + 0.8))
        stats = subprocess.run(
            ["ffmpeg", "-v", "info", "-ss", f"{t:.2f}", "-i", out,
             "-frames:v", "1", "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG",
             "-f", "null", "-"], capture_output=True, text=True).stderr
        yavg = [ln for ln in stats.splitlines() if "YAVG=" in ln]
        if yavg:
            y = float(yavg[-1].split("YAVG=")[1])
            print(f"quality gate scene {i+1} frame YAVG {y:.1f}")
            if y < 12:
                raise SystemExit(f"quality gate: scene {i+1} frame is black")
    print("quality gate PASS", out)

def main():
    pkg_path, out = sys.argv[1], sys.argv[2]
    work = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nexora-render"
    os.makedirs(work, exist_ok=True)
    pkg = json.load(open(pkg_path, encoding="utf-8"))
    title = (pkg.get("title") or pkg.get("idea") or "ZAFI | زافي").strip()[:60]
    scenes = [s for s in (pkg.get("scenes") or [])
              if str(s.get("text") or s.get("script") or "").strip()][:10]
    raw_texts = [str(s.get("text") or s.get("script") or "").strip() for s in scenes]
    if len(raw_texts) < 3:
        raise SystemExit("package needs at least 3 scene texts")
    # Spoken words == burned subtitles, exactly: egyptianize ONCE here and
    # feed the same strings to TTS and to the subtitle writer.
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from egyptian import egyptianize
        texts = [egyptianize(t) for t in raw_texts]
    except Exception:
        texts = raw_texts
    print("spoken/subtitle texts:", texts)
    n = len(texts)
    voice_mode = pkg.get("voiceMode") or "auto"
    user_audio = os.environ.get("NEXORA_USER_VOICE") or pkg.get("userVoicePath")
    if voice_mode == "own" and not user_audio and pkg.get("userVoiceUrl"):
        user_audio = f"{work}/user-voice.ogg"
        req = urllib.request.Request(pkg["userVoiceUrl"],
                                     headers={"User-Agent": "ZAFI-Renderer"})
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
    used_vids = set()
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
        # REAL Pexels moving footage. Search by scene topic when an API
        # key exists; otherwise curated Pexels library, topic-matched.
        sc = scenes[i] if i < len(scenes) else {}
        query = scene_query(sc, pkg.get("idea") or title, texts[i])
        clip = f"{work}/pexels-scene{i}.mp4"
        ss, cx = 1.0, 0.5
        got = None
        try:
            got = pexels_search_clip(query, clip, seed + i)
        except Exception as e:
            print(f"pexels search failed ({e}); curated library")
        if not got:
            matched = [c for c in PEXELS_CLIPS
                       if any(w in c[1] for w in query.split() if len(w) > 3)]
            # Quality gate: a specific topic must never fall back to
            # random unrelated footage (the vegetable video showed
            # coding screens). Fail honestly instead of sending garbage;
            # only the generic default query may use the whole library.
            if not matched and query != "person using smartphone working":
                raise SystemExit(
                    f"quality gate: no curated Pexels clip matches '{query}'; "
                    "refusing random scenes (link PEXELS_API_KEY or use AI scenes)")
            pool = matched or PEXELS_CLIPS
            last = None
            for k in range(len(pool) * 2):
                cand = pool[(seed + i + k) % len(pool)]
                if cand[0] in used_vids and k < len(pool):
                    continue
                vid, topic, ss, cx = cand
                clip = f"{work}/pexels-{vid}.mp4"
                try:
                    download_pexels(vid, clip)
                    used_vids.add(vid)
                    print(f"scene {i+1}: Pexels {vid} ({topic}) query='{query}'")
                    got = clip
                    break
                except Exception as e:
                    last = e
            if not got:
                raise SystemExit(f"no real Pexels clip available: {last}")
        inputs += ["-stream_loop", "-1", "-ss", str(ss), "-t", f"{scene_durs[i]:.3f}", "-i", clip]
        # NO zoompan on real footage: zoompan repeats every input frame
        # and freezes the motion into an animated still (the old bug).
        # Play the clip at natural speed, center-crop to 9:16.
        fc.append(f"[{i}:v]fps=30,crop='min(iw,ih*9/16)':'min(ih,iw*16/9)':"
                  f"'(iw-min(iw,ih*9/16))*{cx}':'(ih-min(ih,iw*16/9))/2',"
                  f"scale=720:1280:flags=lanczos,{grade},setsar=1,format=yuv420p[v{i}]")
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
         "-metadata", f"title={title} — ZAFI",
         "-metadata", "comment=Real video clips: Pexels (pexels.com/license). Music generated locally.",
         out])
    quality_gate(out, total, starts)
    print("DONE", out, round(total, 2), "s", os.path.getsize(out), "bytes")

if __name__ == "__main__":
    main()
