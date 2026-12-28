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
import asyncio, base64, hashlib, json, math, os, re, ssl, subprocess, sys, unicodedata, urllib.parse, urllib.request, wave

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
    (29695848, "man vegetable market seller fresh onions potatoes stall", 2.0, 0.50),
    (29695858, "man vegetable market seller fresh greens vegetables stall", 2.0, 0.50),
    (30802352, "man vegetable market seller fresh vegetables street stall", 2.0, 0.50),
    # Frame-verified 2026-12-28 from descriptive Pexels slugs.
    (4146100, "cooking food pan stove kitchen chef", 1.0, 0.50),
    (37239363, "slicing onion home kitchen cooking food", 1.0, 0.50),
    (4945133, "man working out gym exercise fitness", 1.0, 0.50),
    (6114481, "man shoulder squats barbell gym workout", 0.5, 0.50),
    (9489847, "girl student studying writing table book", 1.0, 0.50),
    (6928975, "student studying writing notes notebook desk", 0.2, 0.50),
    (6130537, "nurse doctor checking patient clinic hospital", 1.0, 0.50),
    (11335978, "sunset sea ocean waves nature calm", 1.0, 0.50),
    (32599724, "tranquil sunset waves shoreline sea nature", 1.0, 0.50),
    (38330892, "historic cityscape town aerial houses travel", 1.0, 0.50),
]
# Arabic topic -> English Pexels search query (scene matching).
TOPIC_QUERIES = [
    (("خضار", "قوطة", "قوطه", "سوق", "بياع", "بياعة", "بائع", "بائعة", "طماطم", "فاكهة", "فواكه"), "woman selling vegetables market stall tomatoes"),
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
XFADE = 0.55
# Max voice quality (zero cost): ar-EG Edge Neural (Shakir/Salma) at
# natural speed — no atempo speedup (it thinned the voice) — then a
# broadcast chain: highpass, presence EQ, gentle compression, loudnorm.
ATEMPO = 1.0
VOICE_CHAIN = ("highpass=f=70,equalizer=f=180:width_type=o:width=1:g=1.5,"
               "equalizer=f=3200:width_type=o:width=1:g=2,"
               "acompressor=threshold=-18dB:ratio=3:attack=5:release=180,"
               "loudnorm=I=-15:TP=-1.5:LRA=9")


class BrollNoMatch(RuntimeError):
    """No verified footage matches the idea; refuse random filler."""

# Fallback semantic plans for packages created before scene.broll existed.
# The Worker now sends the full plan per scene; this mirror keeps old
# packages (and direct renderer use) matched-or-refuse as well.
TOPIC_PLANS = [
    (("خضار","قوطة","قوطه","طماطم","بياع","بياعة","بائع","بائعة","فاكهة","فواكه"),
     ["woman selling vegetables market stall tomatoes",
      "vegetable market seller fresh produce stall",
      "fresh tomatoes vegetables street market vendor"],
     [["vegetable","vegetables","tomato","tomatoes","produce","fruit","fruits"],
      ["market","stall","seller","selling","vendor","shop"]],
     ["woman","fresh","street","customer"],
     ["laptop","computer","coding","office","gym","keyboard"]),
    (("طبخ","مطبخ","وصفة","أكل","شيف"),
     ["person cooking food kitchen pan","chef preparing food kitchen"],
     [["cooking","cook","chef","food","meal"],["kitchen","pan","stove","restaurant"]],
     ["fresh","hands"],["laptop","office","gym"]),
    (("رياضة","تمرين","جيم","لياقة","جري"),
     ["person workout gym exercise","woman fitness training gym"],
     [["workout","exercise","fitness","training","running"],["gym","weights","dumbbell","sport","barbell","squats"]],
     ["woman","man"],["office","laptop","market"]),
    (("دراسة","مذاكرة","تعليم","طالب","مدرسة","جامعة","كتاب"),
     ["student studying books desk","teacher classroom students learning"],
     [["student","studying","teacher","learning","school"],["book","books","desk","classroom","library","table","notebook","writing"]],
     ["writing","reading"],["gym","market"]),
    (("برمجة","كود","تطبيق","موقع","تقنية","ذكاء","كمبيوتر","لابتوب"),
     ["developer coding laptop computer screen","programmer typing code monitor"],
     [["developer","coding","programmer","code","programming"],["laptop","computer","screen","keyboard"]],
     ["office"],["vegetable","market","gym"]),
    (("شغل","عمل","بيزنس","مشروع","تسويق","شركة","اجتماع"),
     ["business team meeting office working","entrepreneur working office laptop"],
     [["business","team","office","meeting","entrepreneur"],["working","meeting","laptop","discussion"]],
     ["city"],["vegetable","gym"]),
    (("سفر","رحلة","مدينة","شارع","سياحة","طيارة","مطار"),
     ["person walking city street travel","airplane airport travel journey"],
     [["city","cityscape","town","travel","street","airport","airplane"],["walking","journey","people","traffic","aerial","historic","houses"]],
     ["sunset"],["coding","gym"]),
    (("طبيعة","بحر","شاطئ","هدوء","صبر","شروق","غروب"),
     ["sunrise sea waves nature calm","ocean beach sunset waves"],
     [["sea","ocean","beach","nature","sunrise","sunset"],["waves","water","calm","sky","sea","ocean","shoreline","sunset"]],
     ["peaceful"],["office","laptop","market"]),
    (("فلوس","مال","ربح","استثمار","دخل","أسهم"),
     ["business success money investment city","person counting money finance"],
     [["money","finance","investment","business","success"],["city","counting","office","chart"]],
     ["growth"],["vegetable","gym"]),
    (("صحة","دكتور","طبيب","عيادة","مستشفى","أسنان"),
     ["doctor patient clinic examination","dentist clinic patient treatment"],
     [["doctor","dentist","clinic","hospital","medical"],["patient","examination","treatment","care"]],
     ["health"],["market","coding"]),
    (("موبايل","هاتف","تيليجرام","واتساب","رسالة"),
     ["person using smartphone messaging","hands typing smartphone chat"],
     [["smartphone","phone","mobile"],["using","typing","messaging","hands"]],
     ["person"],["vegetable","gym"]),
    (("قهوة","كافيه","مطعم","صحاب","أصدقاء"),
     ["people eating restaurant table food","cafe coffee friends table"],
     [["restaurant","cafe","coffee","food","dining"],["table","people","eating","drinking"]],
     ["friends","waiter"],["coding","gym"]),
]
GENERIC_STOCK_WORDS = {"person","people","woman","man","talking","explaining",
    "speaking","camera","bright","room","natural","light","warm","animated",
    "scene","using","working","video","footage","close","closeup","shot","cinematic"}

def _norm_text(value):
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = (text.replace("إ","ا").replace("أ","ا").replace("آ","ا")
            .replace("ى","ي").replace("ؤ","و").replace("ئ","ي").replace("ة","ه"))
    return re.sub(r"[^a-z0-9\u0600-\u06FF]+", " ", text).strip()

def broll_plan_for(scene, idea, text):
    scene = scene or {}
    plan = scene.get("broll") or {}
    if plan.get("specific") and plan.get("required"):
        return plan
    def with_explicit(plan):
        hay = _norm_text(f"{idea or ''} {text or ''} {scene.get('visual') or ''}")
        required = [list(g) for g in plan.get("required") or []]
        if re.search(r"(واحده بتبيع|(^|\s)(ست|بياعه|بايعه|امراه|woman|female|lady)(\s|$))", hay) and \
                not any("woman" in g for g in required):
            required.append(["woman", "female", "lady"])
        if re.search(r"(قوطه|طماطم|tomato)", hay) and \
                not any("tomato" in g for g in required):
            required.append(["tomato", "tomatoes"])
        return {**plan, "required": required}
    # Explicit visual first, then the idea anchor, then narration text:
    # generic long-form narration must not drift off-topic.
    for hay in (scene.get('visual') or '', idea or '', text or ''):
        for keys, queries, required, preferred, avoid in TOPIC_PLANS:
            if any(k in hay for k in keys):
                return with_explicit({"specific": True, "query": queries[0], "queries": queries,
                        "required": required, "preferred": preferred, "avoid": avoid,
                        "labelAr": queries[0]})
    stock = str(scene.get("stockQuery") or scene.get("query") or "").strip()
    terms = [w for w in _norm_text(stock).split()
             if len(w) > 2 and w not in GENERIC_STOCK_WORDS]
    if stock and all(ord(c) < 128 for c in stock) and len(terms) >= 2:
        return {"specific": True, "query": stock[:100], "queries": [stock[:100]],
                "required": [[t] for t in terms[:3]],
                "preferred": terms[3:6], "avoid": [], "labelAr": stock}
    return {"specific": False, "query": "", "queries": [], "required": [],
            "preferred": [], "avoid": [], "labelAr": ""}

def score_broll_candidate(candidate_text, plan):
    hay = " " + _norm_text(candidate_text).replace("-", " ") + " "
    if not plan or not plan.get("specific"):
        return {"score": 0, "matchedGroups": 0, "accepted": False}
    matched = 0
    for group in plan.get("required") or []:
        if any((" " + _norm_text(term) + " ") in hay or
               (" " + _norm_text(term) + "s ") in hay for term in group):
            matched += 1
    preferred = sum(1 for term in plan.get("preferred") or []
                    if (" " + _norm_text(term)) in hay)
    avoided = sum(1 for term in plan.get("avoid") or []
                  if (" " + _norm_text(term)) in hay)
    return {"score": matched * 10 + preferred * 2 - avoided * 12,
            "matchedGroups": matched, "preferred": preferred, "avoided": avoided,
            "accepted": matched >= len(plan.get("required") or []) and avoided == 0}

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
    if int(vid) >= 20000000:
        try:
            print("pexels download endpoint", vid, flush=True)
            _download(f"https://www.pexels.com/download/video/{vid}/", dest)
            return dest
        except Exception as e:
            last = e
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
    # Back-compat helper: semantic plan query, never a generic override.
    return broll_plan_for(scene, idea, text).get("query") or ""

def pexels_search_clip(plan, dest, seed_i=0, used_vids=None, scene_dur=6.0):
    """Search Pexels B-roll and accept only semantically verified clips.

    Every query variant is searched, candidates are scored from their
    descriptive Pexels URL slug plus duration/resolution/orientation,
    and unrelated results are rejected instead of used as filler.
    Returns (dest, video_id, start_offset) or None when no key is set.
    Raises BrollNoMatch when a key exists but nothing matches.
    """
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    if not plan or not plan.get("specific"):
        raise BrollNoMatch("quality gate: no specific B-roll concept to search")
    used_vids = used_vids or set()
    candidates = {}
    for query in (plan.get("queries") or [plan.get("query")])[:3]:
        if not query:
            continue
        url = ("https://api.pexels.com/videos/search?per_page=20&query="
               + urllib.parse.quote(query))
        req = urllib.request.Request(url, headers={"Authorization": key,
                                                    "User-Agent": "ZAFI-Renderer"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
        for rank, video in enumerate(data.get("videos") or []):
            vid = video.get("id")
            if not vid or vid in candidates:
                continue
            slug = urllib.parse.urlparse(video.get("url") or "").path
            verdict = score_broll_candidate(slug, plan)
            if not verdict["accepted"]:
                continue
            files = [f for f in (video.get("video_files") or [])
                     if f.get("link") and (f.get("height") or 0) >= 720]
            if not files:
                continue
            files.sort(key=lambda f: abs((f.get("height") or 0) - 1280))
            width, height = video.get("width") or 0, video.get("height") or 0
            duration = float(video.get("duration") or 0)
            score = verdict["score"] - rank * 0.15
            if height > width:
                score += 3  # portrait fits 9:16 without a hard crop
            if duration >= scene_dur:
                score += 2
            elif duration >= 4:
                score += 0.5
            if vid in used_vids:
                score -= 25  # variety first; reuse only if nothing else
            candidates[vid] = (score, video, files[0], slug)
    if not candidates:
        raise BrollNoMatch(
            f"quality gate: no Pexels B-roll matches '{plan.get('query')}'; "
            "refusing random scenes")
    ranked = sorted(candidates.values(), key=lambda x: x[0], reverse=True)
    # Rotate only among equally strong verified matches, for variety in
    # long videos; never rotate into an unrelated result.
    top_score = ranked[0][0]
    top = [c for c in ranked if c[0] >= top_score - 2]
    score, video, file_info, slug = top[seed_i % len(top)]
    duration = float(video.get("duration") or 0)
    max_start = max(0.0, duration - scene_dur - 0.5)
    start = round(max_start * ((seed_i * 37) % 100) / 100, 2) if max_start else 0.0
    print(f"pexels B-roll '{plan.get('query')}' -> video {video.get('id')} "
          f"score={score:.1f} slug={slug} start={start}", flush=True)
    _download(file_info["link"], dest)
    return dest, video.get("id"), start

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
    """Original generated music: Am-F-C-G warm pad + soft pluck. No samples.

    The 16-second chord cycle is rendered once and tiled, so a practical
    180-second video does not spend minutes synthesizing identical bars.
    """
    sr = 48000
    chords = [[110.00, 220.00, 261.63, 329.63], [87.31, 174.61, 220.00, 261.63],
               [130.81, 196.00, 261.63, 329.63], [98.00, 196.00, 246.94, 293.66]]
    bar = 4.0
    cycle = [0.0] * int(bar * len(chords) * sr)
    for ci, freqs in enumerate(chords):
        base = int(ci * bar * sr)
        for j in range(int(bar * sr)):
            tt = j / sr
            env = min(tt / 0.8, 1) * min((bar - tt) / 0.8, 1)
            pad = sum(math.sin(2 * math.pi * f * tt) + 0.35 * math.sin(4 * math.pi * f * tt)
                      for f in freqs) / len(freqs)
            cycle[base + j] += 0.15 * env * pad
        for k in range(8):
            ps = ci * bar + k * 0.5
            f = freqs[1 + (k % 3)] * 2
            start = int(ps * sr)
            for j in range(int(0.9 * sr)):
                if start + j >= len(cycle):
                    break
                pt = j / sr
                cycle[start + j] += 0.09 * math.exp(-pt * 4.5) * (
                    math.sin(2 * math.pi * f * pt) + 0.3 * math.sin(4 * math.pi * f * pt))
    n = int(total * sr)
    x = [cycle[i % len(cycle)] * min(i / sr / 1.5, 1) *
         min(max(total - i / sr, 0) / 2.5, 1) for i in range(n)]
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
    sampled = starts if len(starts) <= 12 else [starts[round(i * (len(starts) - 1) / 11)] for i in range(12)]
    for i, s in enumerate(sampled):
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
              if str(s.get("text") or s.get("script") or "").strip()][:40]
    raw_texts = [str(s.get("text") or s.get("script") or "").strip() for s in scenes]
    if len(raw_texts) < 1:
        raise SystemExit("package needs at least 1 scene text")
    # Spoken words == burned subtitles, exactly: egyptianize ONCE here and
    # feed the same strings to TTS and to the subtitle writer.
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from egyptian import egyptianize
        texts = [egyptianize(t) for t in raw_texts]
    except Exception:
        texts = raw_texts
    print("spoken/subtitle texts:", texts)
    # Balance long scenes: a 30-second spoken block over one B-roll clip
    # feels frozen. Split at word boundaries into ~6-second scenes with
    # the same B-roll plan; exact wording/order are preserved.
    if (pkg.get("voiceMode") or "auto") != "own":
        expanded_scenes, expanded_texts = [], []
        for sc, tx in zip(scenes, texts):
            words = tx.split()
            if len(words) <= 18:
                expanded_scenes.append(sc); expanded_texts.append(tx); continue
            chunks = math.ceil(len(words) / 14)
            per = math.ceil(len(words) / chunks)
            for j in range(0, len(words), per):
                expanded_scenes.append(sc)
                expanded_texts.append(" ".join(words[j:j + per]))
        scenes, texts = expanded_scenes[:40], expanded_texts[:40]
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
    scene_durs = [max(2.8, d + 0.65) for d in voice_durs]
    starts, acc = [], 0.0
    for i, d in enumerate(scene_durs):
        starts.append(acc - i * XFADE); acc += d
    total = acc - (n - 1) * XFADE
    print("total", round(total, 2), "scenes", n)
    if not os.path.exists(f"{work}/music.wav") or dur(f"{work}/music.wav") < total:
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
        # REAL Pexels moving footage, semantically matched or refused.
        # Search B-roll by the scene/idea plan when an API key exists;
        # otherwise use only curated clips that pass the same scoring.
        sc = scenes[i] if i < len(scenes) else {}
        plan = broll_plan_for(sc, pkg.get("idea") or title, texts[i])
        if not plan.get("specific"):
            raise BrollNoMatch(
                "quality gate: no specific B-roll concept matches the idea; "
                "refusing random scenes")
        clip = f"{work}/pexels-scene{i}.mp4"
        ss, cx = 1.0, 0.5
        got = None
        try:
            found = pexels_search_clip(plan, clip, seed + i, used_vids,
                                       scene_durs[i])
            if found:
                clip, vid, ss = found
                used_vids.add(vid)
                got = clip
        except BrollNoMatch:
            raise
        except Exception as e:
            print(f"pexels search failed ({e}); curated matched library")
        if not got:
            ranked = []
            for cand in PEXELS_CLIPS:
                verdict = score_broll_candidate(cand[1], plan)
                if verdict["accepted"]:
                    ranked.append((verdict["score"] - (25 if cand[0] in used_vids else 0), cand))
            if not ranked:
                raise BrollNoMatch(
                    f"quality gate: no curated Pexels clip matches '{plan.get('query')}'; "
                    "refusing random scenes (link PEXELS_API_KEY or use AI scenes)")
            ranked.sort(key=lambda x: x[0], reverse=True)
            top_score = ranked[0][0]
            top = [c for score, c in ranked if score >= top_score - 2]
            last = None
            for k in range(len(top)):
                vid, topic, base_ss, cx = top[(seed + i + k) % len(top)]
                clip = f"{work}/pexels-{vid}.mp4"
                try:
                    download_pexels(vid, clip)
                    # Vary the start/crop when a matched clip repeats in a
                    # long video, so reuse never looks like a frozen loop.
                    ss = base_ss + ((seed + i * 3) % 5) * 1.7
                    cx = [0.42, 0.5, 0.58][(seed + i) % 3]
                    used_vids.add(vid)
                    print(f"scene {i+1}: matched Pexels {vid} ({topic}) "
                          f"query='{plan.get('query')}' start={ss:.1f}")
                    got = clip
                    break
                except Exception as e:
                    last = e
            if not got:
                raise RuntimeError(f"no matched Pexels clip available: {last}")
        inputs += ["-stream_loop", "-1", "-ss", str(ss), "-t", f"{scene_durs[i]:.3f}", "-i", clip]
        # NO zoompan on real footage: zoompan repeats every input frame
        # and freezes the motion into an animated still (the old bug).
        # Play the clip at natural speed, center-crop to 9:16.
        fc.append(f"[{i}:v]fps=30,crop='min(iw,ih*9/16)':'min(ih,iw*16/9)':"
                  f"'(iw-min(iw,ih*9/16))*{cx}':'(ih-min(ih,iw*16/9))/2',"
                  f"scale=720:1280:flags=lanczos,{grade},setsar=1,format=yuv420p[v{i}]")
    transitions = ["fade", "smoothleft", "fade", "smoothright"]
    prev, offset = "v0", 0.0
    for i in range(1, n):
        offset += scene_durs[i - 1] - XFADE
        label = "vx" if i == n - 1 else f"x{i}"
        fc.append(f"[{prev}][v{i}]xfade=transition={transitions[(i-1) % 4]}:duration={XFADE}:"
                  f"offset={offset:.3f}[{label}]")
        prev = label
    fc.append(f"[{prev if n == 1 else 'vx'}]ass=filename={subs},fade=t=in:st=0:d=0.4,"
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
    fc.append(f"[{2*n}:a]atrim=0:{total:.3f},volume=0.34[music_raw]")
    fc.append("[music_raw][voice_key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[music]")
    whoosh_labels = []
    for i in range(n - 1):
        delay = max(0, int((starts[i + 1] + 0.1) * 1000))
        fc.append(f"[{2*n+1+i}:a]aresample=48000,adelay={delay}|{delay},volume=0.16[wh{i}]")
        whoosh_labels.append(f"[wh{i}]")
    mix_inputs = "[voice_mix][music]" + "".join(whoosh_labels)
    fc.append(mix_inputs + f"amix=inputs={2 + len(whoosh_labels)}:normalize=0,"
              "loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.25,"
              f"afade=t=out:st={max(0, total-0.7):.3f}:d=0.7,aresample=48000[aout]")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    # Telegram bots reject very large videos: balance bitrate by duration
    # so a practical 180-second render stays deliverable (~45MB target)
    # instead of rendering beautifully and then failing to send.
    maxrate_mbps = max(1.2, min(6.0, 45 * 8 / max(total, 1)))
    crf = "20" if total <= 60 else "22" if total <= 120 else "23"
    print(f"encoding balance: total={total:.1f}s crf={crf} maxrate={maxrate_mbps:.2f}Mbps")
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(fc),
         "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", crf,
         "-maxrate", f"{maxrate_mbps:.2f}M", "-bufsize", f"{maxrate_mbps * 2:.2f}M",
         "-profile:v", "high", "-level", "4.1",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
         "-metadata", f"title={title} — ZAFI",
         "-metadata", "comment=Real video clips: Pexels (pexels.com/license). Music generated locally.",
         out])
    quality_gate(out, total, starts)
    print("DONE", out, round(total, 2), "s", os.path.getsize(out), "bytes")

if __name__ == "__main__":
    try:
        main()
    except BrollNoMatch as e:
        print("BROLL_NO_MATCH:", e, flush=True)
        work = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nexora-render"
        os.makedirs(work, exist_ok=True)
        open(f"{work}/broll-no-match.txt", "w", encoding="utf-8").write(str(e))
        raise SystemExit(3)
