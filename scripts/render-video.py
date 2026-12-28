#!/usr/bin/env python3
"""AZVIRA video renderer: idea package JSON -> vertical MP4.
Zero cost. Default sceneMode=animated (Khaled, 2026-12-28): every video
is original professional-style 2D animation drawn locally — expressive
characters whose mouths follow the actual voice waveform (lip-sync),
gestures, parallax backdrops per topic, camera drift, karaoke Arabic
subtitles timed word by word. sceneMode=real keeps the matched Pexels
stock path (pexels.com/license) and sceneMode=ai the AI-image path.
edge-tts Egyptian Arabic neural voice with human prosody, locally
generated original music, FFmpeg montage. Runs locally and on Actions.
Usage: render-video.py package.json output.mp4 [workdir]
Package: {"title": "...", "idea": "...", "voiceMode": "auto|male|female|own",
"scenes": [{"text": "..."}]}. For voiceMode=own the user's voice note path
comes from env NEXORA_USER_VOICE and is split across scenes by text length.
Fallback chain per scene: matched Pexels search/library -> documented
licensed search (Pixabay/Wikimedia/Openverse, optional env keys) ->
original local animated graphic scene. The honest per-scene source is
written to <work>/source.json and printed as SOURCE_KIND=... for the
workflow to forward as source_kind/source_summary.
"""
import asyncio, base64, hashlib, json, math, os, re, ssl, subprocess, sys, time, unicodedata, urllib.parse, urllib.request, wave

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
# v4: measured against the Muse reference (integrated -21 LUFS,
# LRA 1.6, one 0.41s breath): tighter loudness range and a quieter
# target so Azvira sits at the same calm level, not broadcast-loud.
VOICE_CHAIN = ("afftdn=nf=-28,highpass=f=60,equalizer=f=160:width_type=o:width=1:g=2.2,"
               "equalizer=f=420:width_type=o:width=1.4:g=-0.8,"
               "equalizer=f=3000:width_type=o:width=1:g=1.2,"
               "equalizer=f=6500:width_type=o:width=1:g=0.6,"
               "equalizer=f=8200:width_type=o:width=1.2:g=-2.0,"
               "deesser=i=0.3:m=0.5:f=0.5,speechnorm=e=3:r=0.0001:l=1,"
               "acompressor=threshold=-20dB:ratio=2.0:attack=10:release=280,"
               "loudnorm=I=-18:TP=-1.8:LRA=5,volume=0.72,alimiter=limit=0.89")
_LOCALE_VOICES = {
    "ar-EG": ["ar-EG-ShakirNeural", "ar-EG-SalmaNeural"],
    "ar-SA": ["ar-SA-HamedNeural", "ar-SA-ZariyahNeural"],
    "ar-AE": ["ar-AE-HamdanNeural", "ar-AE-FatimaNeural"],
    "ar-KW": ["ar-KW-FahedNeural", "ar-KW-NouraNeural"],
    "ar-QA": ["ar-QA-MoazNeural", "ar-QA-AmalNeural"],
    "ar-BH": ["ar-BH-AliNeural", "ar-BH-LailaNeural"],
    "ar-OM": ["ar-OM-AbdullahNeural", "ar-OM-AyshaNeural"],
    "ar-JO": ["ar-JO-TaimNeural", "ar-JO-SanaNeural"],
    "ar-LB": ["ar-LB-RamiNeural", "ar-LB-LaylaNeural"],
    "ar-SY": ["ar-SY-LaithNeural", "ar-SY-AmanyNeural"],
    "ar-IQ": ["ar-IQ-BasselNeural", "ar-IQ-RanaNeural"],
    "ar-LY": ["ar-LY-OmarNeural", "ar-LY-ImanNeural"],
    "ar-DZ": ["ar-DZ-IsmaelNeural", "ar-DZ-AminaNeural"],
    "ar-MA": ["ar-MA-JamalNeural", "ar-MA-MounaNeural"],
    "ar-TN": ["ar-TN-HediNeural", "ar-TN-ReemNeural"],
    "ar-YE": ["ar-YE-SalehNeural", "ar-YE-MaryamNeural"],
}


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
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 AZVIRA-Renderer"})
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
                                                    "User-Agent": "AZVIRA-Renderer"})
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

# ---------------------------------------------------------------------------
# Fallback chain (additive, 2026-12-28): matched Pexels search/library first
# exactly as before; only when nothing matches do we widen to documented
# licensed sources (Pixabay / Wikimedia Commons / Openverse), and only when
# those also have no semantically verified match do we generate an original
# local animated graphic scene instead of refusing with BrollNoMatch.
# Every scene records where it came from; the honest aggregate is written
# to <work>/source.json (and <output>.source.json) and printed as
# SOURCE_KIND=/SOURCE_SUMMARY_JSON= lines for the render workflow, which
# forwards source_kind/source_summary to the Worker caption.
# Kill switches (restore the old refuse-on-no-match behavior):
#   ZAFI_LICENSED_SEARCH=0   skip Pixabay/Wikimedia/Openverse
#   ZAFI_GENERATED_FALLBACK=0  skip the generated scene (BrollNoMatch again)
# Optional keys (never required, never logged):
#   PIXABAY_API_KEY, OPENVERSE_ACCESS_TOKEN
# ---------------------------------------------------------------------------

def _env_off(name):
    return str(os.environ.get(name) or "").strip().lower() in ("0", "off", "no", "false")

def aggregate_source_kind(records):
    kinds = {r.get("kind") for r in records if r.get("kind")}
    if len(kinds) == 1:
        return kinds.pop()
    if not kinds:
        return "real-pexels"
    return "mixed"

def write_source_sidecar(work, out, records):
    kind = aggregate_source_kind(records)
    seen, sources = set(), []
    for r in records:
        key = (r.get("provider"), r.get("attribution"))
        if key in seen:
            continue
        seen.add(key)
        sources.append({"kind": r.get("kind"), "provider": r.get("provider"),
                        "attribution": r.get("attribution"),
                        "license": r.get("license"), "url": r.get("url")})
    summary = {"source_kind": kind, "sources": sources,
               "scenes": records,
               "counts": {k: sum(1 for r in records if r.get("kind") == k)
                          for k in sorted({r.get("kind") for r in records})}}
    payload = {"source_kind": kind, "source_summary": summary}
    for path in (f"{work}/source.json", f"{out}.source.json"):
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            open(path, "w", encoding="utf-8").write(
                json.dumps(payload, ensure_ascii=False, indent=1))
        except Exception as e:
            print("source sidecar write failed", path, e)
    print(f"SOURCE_KIND={kind}", flush=True)
    print("SOURCE_SUMMARY_JSON=" + json.dumps(summary, ensure_ascii=False),
          flush=True)
    return kind, summary

def _download_any(url, dest, min_bytes=20000, timeout=120, max_bytes=90000000):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 AZVIRA-Renderer"})
    total = 0
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise RuntimeError(f"download exceeds {max_bytes} bytes cap")
            f.write(chunk)
    if os.path.getsize(dest) < min_bytes:
        raise RuntimeError(f"download too small ({os.path.getsize(dest)} bytes)")
    return dest

def _probe_video(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-show_entries",
         "format=duration", "-of", "json", path], text=True)
    data = json.loads(out)
    stream = (data.get("streams") or [{}])[0]
    return (int(stream.get("width") or 0), int(stream.get("height") or 0),
            float((data.get("format") or {}).get("duration") or 0))

def _strip_html(value):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(value or ""))).strip()

def _licensed_queries(plan):
    queries = [q for q in (plan.get("queries") or [plan.get("query")]) if q][:3]
    # One broader keyword query from the required groups, for catalogs
    # whose search ANDs every word (Wikimedia Commons especially).
    keywords = []
    for group in plan.get("required") or []:
        if group:
            keywords.append(str(group[0]))
    broad = " ".join(keywords[:3]).strip()
    if broad and broad not in queries:
        queries.append(broad)
    return queries[:4]

def _pixabay_candidates(plan, scene_dur):
    """Pixabay Videos API (Pixabay Content License). Key optional."""
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        print("licensed: Pixabay skipped (no PIXABAY_API_KEY)")
        return []
    found = []
    for query in _licensed_queries(plan)[:3]:
        url = ("https://pixabay.com/api/videos/?per_page=20&safesearch=true&q="
               + urllib.parse.quote(query) + "&key=" + urllib.parse.quote(key))
        req = urllib.request.Request(url, headers={"User-Agent": "AZVIRA-Renderer"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        for hit in data.get("hits") or []:
            verdict = score_broll_candidate(hit.get("tags") or "", plan)
            if not verdict["accepted"]:
                continue
            variants = [v for v in (hit.get("videos") or {}).values()
                        if v.get("url") and (v.get("height") or 0) >= 360]
            if not variants:
                continue
            variants.sort(key=lambda v: abs((v.get("height") or 0) - 1080))
            v = variants[0]
            score = verdict["score"] + (2 if (hit.get("duration") or 0) >= scene_dur else 0)
            if (v.get("height") or 0) > (v.get("width") or 0):
                score += 3
            found.append({"score": score, "provider": "pixabay",
                          "key": f"pixabay:{hit.get('id')}", "url": v["url"],
                          "page": hit.get("pageURL"), "is_image": False,
                          "license": "Pixabay Content License",
                          "attribution": f"Pixabay — {hit.get('user') or 'Pixabay'} "
                                         "(Pixabay Content License)"})
    return found

# Only licenses we can document and reuse with attribution; NC/ND/GFDL-only
# material is rejected even when it matches semantically.
_WIKIMEDIA_LICENSE_OK = re.compile(
    r"^(cc0|public domain|cc by(?!-nc|-nd)( \d\.\d)?|cc by-sa( \d\.\d)?)$", re.I)

def _wikimedia_candidates(plan, scene_dur):
    """Wikimedia Commons video search (no key). License checked per file."""
    found = []
    for query in _licensed_queries(plan):
        params = {"action": "query", "format": "json", "generator": "search",
                  "gsrnamespace": "6", "gsrlimit": "20",
                  "gsrsearch": "filetype:video " + query,
                  "prop": "videoinfo|categories", "cllimit": "20",
                  "viprop": "url|mime|size|extmetadata|derivatives"}
        url = ("https://commons.wikimedia.org/w/api.php?"
               + urllib.parse.urlencode(params))
        data = {}
        for attempt in range(2):
            req = urllib.request.Request(url, headers={
                "User-Agent": "AZVIRA-Renderer/1.0 (licensed B-roll fallback)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            # Commons search intermittently answers HTTP 200 with a
            # cirrussearch-too-busy error and no pages; retry once.
            if not data.get("error"):
                break
            print(f"licensed wikimedia search busy ({data['error'].get('code')}); "
                  f"retry {attempt + 1}/2")
            time.sleep(3)
        pages = ((data.get("query") or {}).get("pages") or {}).values()
        for page in pages:
            info = (page.get("videoinfo") or page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}
            license_name = _strip_html((meta.get("LicenseShortName") or {}).get("value"))
            if not _WIKIMEDIA_LICENSE_OK.match(license_name or ""):
                continue
            title = str(page.get("title") or "").replace("File:", "")
            cats = " ".join(str(c.get("title") or "").replace("Category:", "")
                            for c in page.get("categories") or [])
            # Title+categories only: Commons descriptions are long
            # boilerplate that mentions unrelated words (a talking-head
            # clip whose description mentions phones is not phone B-roll).
            verdict = score_broll_candidate(f"{title} {cats}", plan)
            if not verdict["accepted"]:
                continue
            # Prefer a transcoded MP4/WebM derivative near 720p; fall back
            # to the original file (ffmpeg decodes webm/ogv).
            options = []
            for d in info.get("derivatives") or []:
                if d.get("src") and (d.get("height") or 0) >= 360 and \
                        str(d.get("type") or "").startswith("video/"):
                    # AV1 derivatives decode slowly on the free runner.
                    av1_penalty = 120 if "av1" in str(d.get("type") or "") else 0
                    options.append((abs((d.get("height") or 0) - 720) + av1_penalty,
                                    d["src"],
                                    d.get("width") or 0, d.get("height") or 0))
            if info.get("url") and min(info.get("width") or 0,
                                       info.get("height") or 0) >= 240:
                options.append((abs((info.get("height") or 0) - 720) + 50,
                                info["url"], info.get("width") or 0,
                                info.get("height") or 0))
            if not options:
                continue
            options.sort()
            _, file_url, width, height = options[0]
            artist = _strip_html((meta.get("Artist") or {}).get("value"))[:60]
            score = verdict["score"] + (3 if height > width else 0)
            found.append({"score": score, "provider": "wikimedia",
                          "key": f"wikimedia:{page.get('pageid')}",
                          "url": file_url,
                          "page": info.get("descriptionurl"),
                          "is_image": False, "license": license_name,
                          "attribution": "Wikimedia Commons — "
                                         + (f"{artist} — " if artist else "")
                                         + f"{license_name} — {title[:70]}"})
    return found

def _openverse_candidates(plan, scene_dur):
    """Openverse images (CC0/PDM/CC BY/CC BY-SA only). Token optional;
    anonymous use is rate-limited, so failures simply skip the provider."""
    found = []
    headers = {"User-Agent": "AZVIRA-Renderer/1.0 (licensed B-roll fallback)"}
    token = os.environ.get("OPENVERSE_ACCESS_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    for query in _licensed_queries(plan)[:2]:
        url = ("https://api.openverse.org/v1/images/?page_size=20"
               "&license_type=all&filter_dead=false&q="
               + urllib.parse.quote(query))
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        for hit in data.get("results") or []:
            license_name = str(hit.get("license") or "").lower()
            if license_name not in ("cc0", "pdm", "by", "by-sa"):
                continue
            if (hit.get("width") or 0) < 720 or (hit.get("height") or 0) < 480:
                continue
            tags = " ".join(str(t.get("name") or "") for t in hit.get("tags") or [])
            verdict = score_broll_candidate(f"{hit.get('title') or ''} {tags}", plan)
            if not verdict["accepted"]:
                continue
            version = hit.get("license_version") or ""
            label = ("CC0" if license_name == "cc0" else
                     "Public Domain Mark" if license_name == "pdm" else
                     f"CC {license_name.upper()} {version}".strip())
            found.append({"score": verdict["score"] - 4,  # still < real video
                          "provider": "openverse",
                          "key": f"openverse:{hit.get('id')}",
                          "url": hit.get("url"),
                          "page": hit.get("foreign_landing_url"),
                          "is_image": True, "license": label,
                          "attribution": "Openverse — "
                                         + (f"{hit.get('creator')} — "
                                            if hit.get("creator") else "")
                                         + f"{label} — {str(hit.get('title') or '')[:70]}"})
    return found

def _still_to_clip(image_path, dest, duration):
    """Licensed still -> slow-pan clip, honestly labeled in the summary."""
    frames = max(30, int(duration * 30))
    run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", image_path,
         "-vf", "scale=1440:2560:force_original_aspect_ratio=increase,"
                "crop=1440:2560,"
                f"zoompan=z='min(1+0.0012*on,1.18)':x='iw/2-(iw/zoom/2)':"
                f"y='ih/2-(ih/zoom/2)':d={frames}:s=720x1280:fps=30,"
                "format=yuv420p",
         "-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", "medium",
         "-crf", "20", dest])
    return dest

def licensed_search_clip(plan, dest, work, scene_i, used_keys, scene_dur):
    """Broader licensed search. Returns (clip_path, record) or None.

    Same semantic gate as Pexels: only candidates whose documented
    metadata matches every required group (and no avoided term) are
    used — refusing random scenes applies here too. Provider failures
    (rate limits, network, missing optional keys) skip that provider.
    """
    if _env_off("ZAFI_LICENSED_SEARCH"):
        print("licensed search disabled by ZAFI_LICENSED_SEARCH")
        return None
    if not plan or not plan.get("specific"):
        print("licensed search skipped: no specific concept to verify")
        return None
    candidates = []
    for name, fn in (("pixabay", _pixabay_candidates),
                     ("wikimedia", _wikimedia_candidates),
                     ("openverse", _openverse_candidates)):
        try:
            got = fn(plan, scene_dur)
            print(f"licensed {name}: {len(got)} verified match(es) "
                  f"for '{plan.get('query')}'")
            candidates += got
        except Exception as e:
            print(f"licensed {name} unavailable ({type(e).__name__}: {e}); skipping")
    candidates = [c for c in candidates if c["key"] not in used_keys] or candidates
    candidates.sort(key=lambda c: c["score"], reverse=True)
    for cand in candidates[:4]:
        try:
            if cand["is_image"]:
                raw = f"{work}/licensed-scene{scene_i}.img"
                _download_any(cand["url"], raw, min_bytes=20000)
                head = open(raw, "rb").read(12)
                if not (head[:3] == b"\xff\xd8\xff" or
                        head[:8] == b"\x89PNG\r\n\x1a\n" or
                        head[4:8] == b"ftyp" or head[:4] == b"RIFF"):
                    raise RuntimeError("licensed image has unknown format")
                _still_to_clip(raw, dest, scene_dur)
                detail = "صورة مرخصة متحركة ببطء، مش فيديو أصلي"
            else:
                _download_any(cand["url"], dest, min_bytes=100000)
                width, height, seconds = _probe_video(dest)
                if width < 240 or height < 240 or seconds < 2:
                    raise RuntimeError(f"licensed clip unusable {width}x{height} {seconds:.1f}s")
                detail = f"فيديو مرخص {width}x{height}"
            used_keys.add(cand["key"])
            print(f"scene {scene_i+1}: licensed {cand['provider']} "
                  f"score={cand['score']:.1f} license={cand['license']} "
                  f"page={cand.get('page')}")
            return dest, {"scene": scene_i + 1, "kind": "licensed-web",
                          "provider": cand["provider"], "detail": detail,
                          "attribution": cand["attribution"],
                          "license": cand["license"], "url": cand.get("page")}
        except Exception as e:
            print(f"licensed candidate {cand['key']} failed ({e}); next")
    return None

# ---------------------------------------------------------------------------
# Original local animated graphic scene (last fallback, zero cost).
# Frames are drawn from scratch with the Python standard library only
# (no image assets, no downloads, no extra dependency on the runner)
# and encoded/moved through ffmpeg, which also burns the Arabic sign
# text with drawtext. It is honestly reported as generated-local:
# a drawn character that waves/points/talks, never passed off as a
# real person or real footage.
# ---------------------------------------------------------------------------

_ALPHA_TABLES = {}

class _Canvas:
    """Tiny span-fill rasterizer on a 720x1280 logical stage,
    supersampled x4/3 so ffmpeg's downscale anti-aliases the shapes."""

    def __init__(self, top, bottom, scale=4/3):
        self.s = scale
        self.w, self.h = int(720 * scale), int(1280 * scale)
        base = bytearray(self.w * self.h * 3)
        for y in range(self.h):
            f = y / max(1, self.h - 1)
            row = bytes(int(top[i] + (bottom[i] - top[i]) * f) for i in range(3))
            base[y * self.w * 3:(y + 1) * self.w * 3] = row * self.w
        self.base = bytes(base)
        self.buf = bytearray(self.base)

    def frame(self):
        self.buf = bytearray(self.base)
        return self

    def _span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        x0, x1 = max(0, int(x0)), min(self.w, int(x1))
        if x1 <= x0:
            return
        off = (y * self.w + x0) * 3
        if len(color) == 4:  # alpha blend (shadows, glows, glass)
            a = color[3] / 255.0
            seg = self.buf[off:off + (x1 - x0) * 3]
            blended = bytearray(len(seg))
            tables = _ALPHA_TABLES.get(color)
            if tables is None:
                tables = [bytes(int(color[ch] * a + v * (1 - a))
                                for v in range(256)) for ch in range(3)]
                _ALPHA_TABLES[color] = tables
            for ch in range(3):  # C-speed per-channel translate tables
                blended[ch::3] = seg[ch::3].translate(tables[ch])
            self.buf[off:off + (x1 - x0) * 3] = blended
        else:
            self.buf[off:off + (x1 - x0) * 3] = bytes(color) * (x1 - x0)

    def rounded_rect(self, x, y, w, h, r, color):
        r = min(r, w / 2, h / 2)
        self.rect(x + r, y, w - 2 * r, h, color)
        self.rect(x, y + r, w, h - 2 * r, color)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.ellipse(cx, cy, r, r, color)

    def shadow(self, cx, cy, rx, ry, alpha=70):
        for k in range(3):
            f = 1 + k * 0.16
            self.ellipse(cx, cy, rx * f, ry * f, (24, 40, 44, alpha // (k + 1)))

    def rect(self, x, y, w, h, color):
        for yy in range(int(y * self.s), int((y + h) * self.s)):
            self._span(yy, x * self.s, (x + w) * self.s, color)

    def ellipse(self, cx, cy, rx, ry, color):
        for yy in range(int((cy - ry) * self.s), int((cy + ry) * self.s) + 1):
            dy = (yy / self.s - cy) / max(1.0, ry)
            if abs(dy) >= 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            self._span(yy, (cx - dx) * self.s, (cx + dx) * self.s, color)

    def polygon(self, points, color):
        ys = [p[1] for p in points]
        for yy in range(int(min(ys) * self.s), int(max(ys) * self.s) + 1):
            y = yy / self.s
            xs = []
            for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for a, b in zip(xs[::2], xs[1::2]):
                self._span(yy, a * self.s, b * self.s, color)

    def line(self, x1, y1, x2, y2, width, color):
        length = max(1.0, math.hypot(x2 - x1, y2 - y1))
        steps = int(length / 4) + 1
        for i in range(steps + 1):
            f = i / steps
            self.ellipse(x1 + (x2 - x1) * f, y1 + (y2 - y1) * f,
                         width / 2, width / 2, color)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color):
        steps = 24
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
            if prev:
                self.line(prev[0], prev[1], p[0], p[1], width, color)
            prev = p

# --- Speech-driven acting -------------------------------------------------
# The character's mouth, brows, head nods and gestures follow the real
# RMS envelope of the rendered voice track, so lip-sync matches the
# actual words (including the user's own voice notes), not a metronome.
_SPEECH = []          # per-frame 0..1 amplitude for the current scene
_SPEECH_DELAY = 0.3   # voice starts 0.3s into each scene (see main mix)

def _voice_envelope(work, scene_i, duration, fps=30):
    path = f"{work}/voice-scene{scene_i}.wav"
    frames = max(1, int(duration * fps))
    try:
        with wave.open(path, "rb") as w:
            sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
            raw = w.readframes(n)
        import struct as _st
        samples = _st.unpack("<%dh" % (len(raw) // 2), raw)
        if ch > 1:
            samples = samples[::ch]
        win = max(1, sr // fps)
        rms = []
        for f in range(frames):
            seg = samples[f * win:(f + 1) * win]
            rms.append(math.sqrt(sum(s * s for s in seg) / len(seg)) / 32768
                       if seg else 0.0)
        peak = sorted(rms)[int(len(rms) * 0.92)] if rms else 0
        if peak <= 0.01:
            return []
        env = [min(1.0, (r / peak) ** 0.72) for r in rms]
        # Smooth attack/release so the jaw moves like a jaw, not a meter.
        out, cur = [], 0.0
        for v in env:
            cur += (v - cur) * (0.55 if v > cur else 0.30)
            out.append(cur)
        return out
    except Exception:
        return []

def _speech_amp(t):
    if not _SPEECH:
        return None
    idx = int((t - _SPEECH_DELAY) * 30)
    if idx < 0:
        return 0.0
    return _SPEECH[min(idx, len(_SPEECH) - 1)]

def _ease_out_back(x):
    x = min(1.0, max(0.0, x))
    return 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2

def _entrance(t, delay=0.0, span=0.55):
    """0->1 pop-in with a slight overshoot, for props and characters."""
    return _ease_out_back((t - delay) / span)

def _draw_sky(c, t, ground_y=1080, ground=(86, 160, 90)):
    # Sun with slowly rotating rays, drifting clouds, distant birds.
    sx, sy = 612, 168
    for k in range(8):
        a = t * 0.25 + k * math.pi / 4
        c.line(sx + 62 * math.cos(a), sy + 62 * math.sin(a),
               sx + 88 * math.cos(a), sy + 88 * math.sin(a), 9, (255, 205, 66))
    c.ellipse(sx, sy, 56, 56, (255, 214, 84))
    c.ellipse(sx, sy, 46, 46, (255, 226, 120))
    for i, (base_x, cy, s) in enumerate(((90, 150, 1.0), (330, 105, 0.75),
                                         (520, 250, 0.6))):
        cx = ((base_x + t * (14 + i * 5)) % 860) - 70
        for dx, dy, rx, ry in ((0, 0, 62, 30), (-44, 8, 42, 22), (46, 8, 46, 24)):
            c.ellipse(cx + dx * s, cy + dy * s, rx * s, ry * s, (255, 255, 255))
    for i in range(3):
        bx = ((140 + i * 170 + t * 42) % 820) - 50
        by = 300 + i * 36 + 8 * math.sin(t * 2 + i)
        flap = 10 + 7 * math.sin(t * 7 + i * 2)
        c.arc(bx - 16, by, 17, flap, math.pi * 1.08, math.pi * 1.92, 5, (70, 90, 120))
        c.arc(bx + 16, by, 17, flap, math.pi * 1.08, math.pi * 1.92, 5, (70, 90, 120))
    c.rect(0, ground_y, 720, 1280 - ground_y, ground)
    c.ellipse(120, ground_y + 26, 260, 42, tuple(min(255, v + 18) for v in ground))
    c.ellipse(610, ground_y + 40, 280, 48, tuple(min(255, v + 12) for v in ground))


def _draw_hand(c, hx, hy, t, skin=(242, 194, 155), side=-1, scale=1.0,
               pointing=False, wave=0.0, pose='open'):
    """Anatomically correct hand: palm + FOUR fingers + thumb = 5 digits,
    each with knuckle shading and a nail, lengths like a real hand
    (middle longest, pinky shortest, thumb angled out from the palm)."""
    sc = scale
    shade = tuple(max(0, v - 26) for v in skin)
    light = tuple(min(255, v + 14) for v in skin)
    # Palm with soft shading (darker edge, lighter centre).
    c.ellipse(hx, hy, 27 * sc, 30 * sc, shade)
    c.ellipse(hx - side * 3 * sc, hy - 2 * sc, 23 * sc, 26 * sc, skin)
    c.ellipse(hx - side * 6 * sc, hy - 6 * sc, 14 * sc, 17 * sc, light)
    # Four fingers fanning from the top of the palm.
    lengths = (34, 42, 38, 27)          # index, middle, ring, pinky
    for k, ln in enumerate(lengths):
        fx = hx + side * (-16 + k * 11) * sc
        sway = (3 * math.sin(t * 2.1 + k * 0.7) * wave)
        tip_x = fx + side * (-6 + k * 4) * sc + sway
        tip_y = hy - (24 + ln) * sc
        if pose == 'relaxed':           # fingers hang naturally, close together
            tip_x = fx + side * (-3 + k * 2) * sc + sway * 0.4
            tip_y = hy + (18 + ln * 0.72) * sc
        elif pose == 'count' and k >= 2:  # two fingers up, rest folded
            tip_x, tip_y = fx + side * 4 * sc, hy - 30 * sc
        elif pose == 'thumb' and k > 0:
            tip_x, tip_y = fx + side * 5 * sc, hy - 28 * sc
        if pointing and k == 0:         # index extended toward target
            tip_x, tip_y = fx + side * 34 * sc, hy - 44 * sc
        elif pointing:                  # other fingers curled, still visible
            tip_x, tip_y = fx + side * 6 * sc, hy - 34 * sc
        c.line(fx, hy - 20 * sc, tip_x, tip_y, 10 * sc, skin)
        c.ellipse((fx + tip_x) / 2, (hy - 20 * sc + tip_y) / 2,
                  5.5 * sc, 5.5 * sc, shade)          # knuckle
        c.ellipse(tip_x, tip_y, 5 * sc, 6 * sc, skin)  # fingertip
        c.ellipse(tip_x, tip_y - 2 * sc, 3 * sc, 3.6 * sc,
                  (250, 226, 214))                     # nail
    # Thumb: angled out from the side of the palm, shorter and thicker.
    tx, ty = hx + side * 24 * sc, hy + 2 * sc
    tip_x = hx + side * 46 * sc
    tip_y = hy - (16 if pointing else 26) * sc
    if pose == 'relaxed':
        tip_x, tip_y = hx + side * 34 * sc, hy + 28 * sc
    elif pose == 'thumb':
        tip_x, tip_y = hx + side * 18 * sc, hy - 52 * sc
    c.line(tx, ty, tip_x, tip_y, 12 * sc, skin)
    c.ellipse(tip_x, tip_y, 6 * sc, 7 * sc, skin)
    c.ellipse(tip_x, tip_y - 2 * sc, 3.4 * sc, 4 * sc, (250, 226, 214))

def _draw_face(c, cx, cy, t, skin=(242, 194, 155), talking=True, scale=1.0):
    s = scale
    amp = _speech_amp(t) if talking else 0.0
    if amp is None:  # no voice track measured: gentle synthetic talk
        amp = 0.35 + 0.4 * abs(math.sin(t * 6.2)) if talking else 0.0
    blink = (t % 3.1) > 2.94 or (t % 5.7) > 5.58
    gaze_x = 4.5 * math.sin(t * 0.9)          # eyes wander naturally
    gaze_y = 2.0 * math.sin(t * 1.7 + 1)
    brow_lift = (5 * amp + 2 * math.sin(t * 2.3)) * s
    for side in (-1, 1):
        ex = cx + side * 40 * s
        if blink:
            c.arc(ex, cy - 12 * s, 13 * s, 8 * s, math.pi * 0.15,
                  math.pi * 0.85, 6 * s, (52, 36, 28))
        else:
            c.ellipse(ex, cy - 10 * s, 13.5 * s, 16.5 * s, (255, 255, 255))
            c.ellipse(ex + gaze_x * s, cy - 8 * s + gaze_y * s,
                      8.6 * s, 11 * s, (110, 72, 40))   # iris
            c.ellipse(ex + gaze_x * s, cy - 8 * s + gaze_y * s,
                      4.6 * s, 6.4 * s, (30, 20, 16))   # pupil
            c.ellipse(ex + gaze_x * s + 3 * s, cy - 13 * s + gaze_y * s,
                      2.6 * s, 3.4 * s, (255, 255, 255))
            c.arc(ex, cy - 12 * s, 14 * s, 15 * s, math.pi * 1.15,
                  math.pi * 1.85, 4.5 * s, (52, 36, 28))  # lash line
        for lk in range(3):  # eyelashes
            la = math.pi * (1.25 + lk * 0.25)
            c.line(ex + 13 * s * math.cos(la), cy - 12 * s + 14 * s * math.sin(la),
                   ex + 18 * s * math.cos(la), cy - 12 * s + 19 * s * math.sin(la),
                   3 * s, (52, 36, 28))
        c.arc(ex, cy - 30 * s - brow_lift, 17 * s, 10 * s,
              math.pi * 1.12, math.pi * 1.88, 6.5 * s, (74, 48, 34))
        c.ellipse(cx + side * 66 * s, cy + 30 * s, 18 * s, 10.5 * s,
                  (244, 154, 140, 120))
    c.line(cx, cy + 2 * s, cx - 5 * s, cy + 24 * s, 5 * s, (214, 158, 118))
    for side in (-1, 1):  # nostrils
        c.ellipse(cx + side * 6 * s, cy + 26 * s, 3.2 * s, 2.4 * s, (170, 116, 84))
    c.arc(cx, cy + 22 * s, 10 * s, 7 * s, math.pi * 0.15,
          math.pi * 0.85, 4 * s, (214, 158, 118))       # nose base
    for side in (-1, 1):  # soft jaw/cheek shading for depth
        c.ellipse(cx + side * 74 * s, cy + 58 * s, 20 * s, 34 * s,
                  (222, 168, 128, 90))
    # Lip-sync: jaw opens with the real voice amplitude; mouth narrows
    # on loud vowels and relaxes to a smile in the pauses.
    open_h = (2.5 + 15 * amp) if talking else 3
    mouth_w = (27 - 7 * amp) * s
    my = cy + 52 * s
    c.ellipse(cx, my, mouth_w, open_h * s, (128, 46, 54))
    if open_h > 6:  # upper teeth + tongue when the mouth really opens
        c.ellipse(cx, my - open_h * 0.55 * s, mouth_w * 0.82,
                  open_h * 0.34 * s, (255, 252, 246))
        c.ellipse(cx, my + open_h * 0.42 * s, mouth_w * 0.58,
                  open_h * 0.4 * s, (226, 120, 130))
    # Real lip shape: fuller lower lip, defined upper lip line.
    c.ellipse(cx, my + open_h * 0.85 * s, mouth_w * 0.92, 6.5 * s,
              (196, 96, 104))
    c.arc(cx, my - open_h * 0.7 * s, mouth_w, 9 * s,
          math.pi * 1.12, math.pi * 1.88, 4.5 * s, (172, 78, 86))
    c.ellipse(cx - mouth_w * 0.3, my + open_h * 0.8 * s, mouth_w * 0.34,
              2.6 * s, (232, 150, 152))  # lower-lip light
    smile = 1 - min(1.0, amp * 1.6)
    c.arc(cx, cy + (38 + 4 * smile) * s, (30 + 5 * smile) * s, 20 * s,
          math.pi * 0.18, math.pi * 0.82, 5 * s, (146, 58, 62))

# --- Ten selectable characters (Khaled 2026-12-28) ----------------------
# Completely new cast. Hands rest naturally most of the time and only
# gesture briefly on speech beats, cycling explain/open/count/point/
# thumb/rest so the same waving pose never loops.
CHARACTERS = {
    "layla":   dict(name="Layla", gender="f", skin=(242,194,155), hair=(58,38,30), style="long", outfit=(16,132,140), accent=(255,190,66)),
    "omar":    dict(name="Omar", gender="m", skin=(232,178,138), hair=(34,28,26), style="short", outfit=(44,92,168), accent=(255,255,255)),
    "nour":    dict(name="Nour", gender="f", skin=(246,204,168), hair=(214,120,150), style="hijab", outfit=(150,62,120), accent=(255,226,190)),
    "karim":   dict(name="Karim", gender="m", skin=(226,168,124), hair=(40,32,28), style="beard", outfit=(38,52,92), accent=(190,220,255), glasses=True),
    "salma":   dict(name="Salma", gender="f", skin=(214,150,108), hair=(46,30,24), style="curly", outfit=(232,104,84), accent=(255,240,210)),
    "youssef": dict(name="Youssef", gender="m", skin=(238,186,146), hair=(30,26,24), style="cap", outfit=(54,150,96), accent=(255,214,84)),
    "mariam":  dict(name="Mariam", gender="f", skin=(242,198,160), hair=(70,46,34), style="bun", outfit=(246,248,250), accent=(38,160,170), doctor=True),
    "adam":    dict(name="Adam", gender="m", skin=(220,162,118), hair=(26,24,26), style="slick", outfit=(72,78,92), accent=(214,64,64)),
    "hana":    dict(name="Hana", gender="f", skin=(246,206,172), hair=(116,72,168), style="bob", outfit=(96,64,150), accent=(255,190,220)),
    "tarek":   dict(name="Tarek", gender="m", skin=(230,176,136), hair=(168,168,172), style="grey", outfit=(112,84,58), accent=(240,226,200), glasses=True),
}
_CHARACTER_ID = "layla"

def _char():
    return CHARACTERS.get(_CHARACTER_ID) or CHARACTERS["layla"]

def _gesture(t, amp):
    """Pose name + 0..1 envelope. Rest dominates; a short gesture lands
    on a speech beat every ~3s, never the same pose twice in a row."""
    cycle = ("rest", "explain", "rest", "open", "count", "rest",
             "point", "explain", "thumb", "open")
    slot = int(t // 3.0)
    pose = cycle[slot % len(cycle)]
    phase = (t % 3.0) / 3.0
    env = math.sin(min(1.0, phase * 1.15) * math.pi) ** 1.4
    if amp is not None and amp < 0.08:
        env *= 0.25          # pauses: hands settle back down
    return pose, env

def _arm(c, cx, shoulder_y, bob, side, pose, env, ch, scale=1.0):
    s = scale
    sx, sy = cx + side * 86 * s, shoulder_y + bob
    # Resting hand: down by the side, slightly forward.
    rest = (cx + side * 168 * s, shoulder_y + 252 * s + bob)
    targets = {
        "rest": rest,
        "explain": (cx + side * 196 * s, shoulder_y + 96 * s + bob),
        "open": (cx + side * 214 * s, shoulder_y + 150 * s + bob),
        "count": (cx + side * 178 * s, shoulder_y + 70 * s + bob),
        "point": (cx + side * 226 * s, shoulder_y + 60 * s + bob),
        "thumb": (cx + side * 188 * s, shoulder_y + 120 * s + bob),
    }
    tx, ty = targets.get(pose, rest)
    hx = rest[0] + (tx - rest[0]) * env
    hy = rest[1] + (ty - rest[1]) * env
    ex = (sx + hx) / 2 + side * 34 * s
    ey = (sy + hy) / 2 + 44 * s * (1 - env * 0.5)
    c.line(sx, sy, ex, ey, 46 * s, ch["outfit"])
    c.line(ex, ey, hx, hy, 33 * s, ch["skin"])
    hand_pose = "relaxed" if env < 0.35 else (
        "count" if pose == "count" else
        "thumb" if pose == "thumb" else "open")
    _draw_hand(c, hx, hy, 0, skin=ch["skin"], side=side, scale=0.94 * s,
               pointing=(pose == "point" and env > 0.5), pose=hand_pose)
    return hx, hy

def _draw_character(c, t, with_phone=False, cx=None, head_y=None, scale=1.0):
    ch = _char()
    s = scale
    amp = _speech_amp(t) or 0.0
    bob = (5 * math.sin(t * 1.6) + 3 * amp * math.sin(t * 5.4)) * s
    cx = (285 if with_phone else 360) if cx is None else cx
    head_y = (470 + bob) if head_y is None else head_y + bob
    shoulder_y = head_y + 188 * s
    c.shadow(cx, head_y + 668 * s, 165 * s, 22 * s, 42)
    pose, env = _gesture(t + list(CHARACTERS).index(_CHARACTER_ID) * 0.7, amp)
    # Body: dress for women, jacket/shirt for men.
    if ch["gender"] == "f":
        c.polygon([(cx - 122*s, head_y + 650*s), (cx - 84*s, shoulder_y),
                   (cx + 84*s, shoulder_y), (cx + 122*s, head_y + 650*s)],
                  ch["outfit"])
        c.rect(cx - 98*s, head_y + 410*s, 196*s, 24*s, ch["accent"])
    else:
        c.polygon([(cx - 108*s, head_y + 650*s), (cx - 92*s, shoulder_y),
                   (cx + 92*s, shoulder_y), (cx + 108*s, head_y + 650*s)],
                  ch["outfit"])
        c.polygon([(cx - 34*s, shoulder_y), (cx + 34*s, shoulder_y),
                   (cx, head_y + 430*s)], ch["accent"])
        c.rect(cx - 100*s, head_y + 560*s, 200*s, 90*s,
               tuple(max(0, v - 28) for v in ch["outfit"]))
    if ch.get("doctor"):
        c.arc(cx, shoulder_y + 60*s, 62*s, 92*s, math.pi*0.08, math.pi*0.92,
              9*s, (52,62,78))
        c.ellipse(cx + 58*s, shoulder_y + 150*s, 20*s, 20*s, (180,196,208))
        c.rect(cx - 14*s, shoulder_y + 180*s, 28*s, 84*s, (226,64,84))
        c.rect(cx - 42*s, shoulder_y + 208*s, 84*s, 28*s, (226,64,84))
    # Arms: one gestures, the other rests (alternates by cycle slot).
    active = -1 if int(t // 3.0) % 2 == 0 else 1
    for side in (-1, 1):
        if with_phone and side == 1:
            continue
        if side == active and pose != "rest":
            _arm(c, cx, shoulder_y, bob, side, pose, env, ch, s)
        elif pose == "open":
            _arm(c, cx, shoulder_y, bob, side, pose, env * 0.85, ch, s)
        else:
            _arm(c, cx, shoulder_y, bob, side, "rest", 0.0, ch, s)
    c.ellipse(cx, shoulder_y + 6*s, 92*s, 34*s, ch["outfit"])  # collar
    # Neck + head + hair by style.
    c.rect(cx - 25*s, head_y + 76*s, 50*s, 124*s,
           tuple(max(0, v - 14) for v in ch["skin"]))
    style = ch["style"]
    if style in ("long", "curly", "bob", "hijab"):
        c.ellipse(cx, head_y - 4*s, 124*s, 140*s, ch["hair"])
        drop = {"long": 210, "curly": 150, "bob": 96, "hijab": 190}[style]
        c.ellipse(cx - 106*s, head_y + drop*0.45*s, 36*s, drop*0.62*s, ch["hair"])
        c.ellipse(cx + 106*s, head_y + drop*0.45*s, 36*s, drop*0.62*s, ch["hair"])
        if style == "curly":
            for k in range(14):
                a = math.pi * (0.05 + k * 0.145)
                c.ellipse(cx + 112*s*math.cos(a + math.pi),
                          head_y - 104*s*math.sin(a) + 34*s, 30*s, 30*s, ch["hair"])
    c.ellipse(cx, head_y + 8*s, 98*s, 112*s, ch["skin"])
    if style == "hijab":
        c.polygon([(cx - 100*s, head_y - 18*s), (cx - 54*s, head_y - 104*s),
                   (cx + 56*s, head_y - 106*s), (cx + 100*s, head_y - 26*s),
                   (cx + 72*s, head_y + 2*s), (cx, head_y - 50*s),
                   (cx - 72*s, head_y + 2*s)], ch["hair"])
        c.ellipse(cx + 88*s, head_y - 82*s, 26*s, 22*s, ch["accent"])
    elif style == "cap":
        c.ellipse(cx, head_y - 72*s, 104*s, 62*s, (36,110,76))
        c.ellipse(cx + 92*s, head_y - 52*s, 76*s, 20*s, (28,92,62))
        c.ellipse(cx, head_y - 128*s, 20*s, 14*s, ch["accent"])
    elif style in ("short", "slick", "grey", "beard", "bun"):
        c.polygon([(cx - 98*s, head_y - 30*s), (cx - 62*s, head_y - 102*s),
                   (cx + 34*s, head_y - 116*s), (cx + 98*s, head_y - 58*s),
                   (cx + 84*s, head_y - 4*s), (cx + 24*s, head_y - 58*s),
                   (cx - 48*s, head_y - 54*s), (cx - 86*s, head_y + 4*s)],
                  ch["hair"])
        if style == "bun":
            c.ellipse(cx, head_y - 122*s, 48*s, 40*s, ch["hair"])
        if style == "beard":
            c.ellipse(cx, head_y + 82*s, 78*s, 58*s, ch["hair"])
            c.ellipse(cx, head_y + 54*s, 62*s, 44*s, ch["skin"])
    else:
        c.polygon([(cx - 100*s, head_y - 34*s), (cx - 60*s, head_y - 104*s),
                   (cx + 30*s, head_y - 118*s), (cx + 100*s, head_y - 60*s),
                   (cx + 84*s, head_y - 6*s), (cx + 28*s, head_y - 62*s),
                   (cx - 46*s, head_y - 58*s), (cx - 88*s, head_y + 6*s)],
                  ch["hair"])
    if ch.get("glasses"):
        for side in (-1, 1):
            c.arc(cx + side*40*s, head_y - 4*s, 30*s, 26*s, 0, math.pi*2,
                  6*s, (40,44,54))
        c.line(cx - 12*s, head_y - 8*s, cx + 12*s, head_y - 8*s, 6*s, (40,44,54))
    _draw_face(c, cx, head_y + 6*s, t, skin=ch["skin"], scale=s)
    if with_phone:
        _draw_phone(c, t)
        # Holding arm: relaxed grip at the phone edge, no pointing loop.
        _arm(c, cx, shoulder_y, bob, 1, "explain", 0.55, ch, s)

def _draw_presenter(c, t, with_phone=True):
    return _draw_character(c, t, with_phone=with_phone)

def _draw_presenter_old(c, t, with_phone=True):
    amp = _speech_amp(t) or 0.0
    bob = 7 * math.sin(t * 2.1) + 5 * amp * math.sin(t * 7.0)
    c.shadow(330 if with_phone else 360, 1138, 165, 22, 42)
    cx, head_y = (285 if with_phone else 360), 470 + bob
    # Floating sparkles.
    for i in range(9):
        a = t * 0.7 + i * 2.4
        px = 360 + 300 * math.cos(a + i)
        py = 560 + 330 * math.sin(a * 1.3 + i * 1.7)
        r = 5 + 4 * abs(math.sin(t * 2.6 + i))
        c.polygon([(px, py - r * 2.2), (px + r, py), (px, py + r * 2.2),
                   (px - r, py)], (255, 214, 84))
    # Dress / body.
    c.polygon([(cx - 118, 1120), (cx - 82, 650 + bob), (cx + 82, 650 + bob),
               (cx + 118, 1120)], (18, 148, 152))
    c.polygon([(cx - 82, 650 + bob), (cx + 82, 650 + bob), (cx + 96, 900),
               (cx - 96, 900)], (22, 168, 170))
    c.rect(cx - 96, 880, 192, 26, (255, 190, 66))
    c.ellipse(cx, 664 + bob, 36, 18, (255, 190, 66))
    # Waving left arm (viewer left), pointing right arm toward the phone.
    shoulder_l = (cx - 84, 690 + bob)
    elbow_l = (cx - 168, 620 + bob + 8 * math.sin(t * 3.4))
    hand_l = (cx - 196 + 26 * math.sin(t * 5.2), 505 + bob)
    c.line(*shoulder_l, *elbow_l, 46, (18, 148, 152))
    c.line(*elbow_l, *hand_l, 34, (242, 194, 155))
    _draw_hand(c, hand_l[0], hand_l[1], t, side=-1, wave=1.0)
    if with_phone:
        shoulder_r = (cx + 84, 690 + bob)
        elbow_r = (cx + 150, 790 + bob)
        hand_r = (cx + 196, 700 + bob + 6 * math.sin(t * 2.1))
        c.line(*shoulder_r, *elbow_r, 46, (18, 148, 152))
        c.line(*elbow_r, *hand_r, 34, (242, 194, 155))
        _draw_hand(c, hand_r[0], hand_r[1], t, side=1, pointing=True)
    else:
        c.line(cx + 84, 690 + bob, cx + 158, 830 + bob, 46, (18, 148, 152))
        c.line(cx + 158, 830 + bob, cx + 178, 930 + bob, 34, (242, 194, 155))
        _draw_hand(c, cx + 180, 946 + bob, t, side=1, scale=0.92)
    # Neck, hair, head.
    c.rect(cx - 26, head_y + 78, 52, 112, (232, 178, 138))
    c.ellipse(cx, head_y - 6, 122, 138, (74, 48, 34))
    c.ellipse(cx - 104, head_y + 92, 34, 104, (74, 48, 34))
    c.ellipse(cx + 104, head_y + 92, 34, 104, (74, 48, 34))
    c.ellipse(cx, head_y - 118, 52, 42, (74, 48, 34))  # bun
    c.ellipse(cx, head_y + 8, 98, 112, (242, 194, 155))
    c.polygon([(cx - 100, head_y - 34), (cx - 60, head_y - 104),
               (cx + 30, head_y - 118), (cx + 100, head_y - 60),
               (cx + 84, head_y - 6), (cx + 28, head_y - 62),
               (cx - 46, head_y - 58), (cx - 88, head_y + 6)], (74, 48, 34))
    for side in (-1, 1):
        c.ellipse(cx + side * 102, head_y + 46, 10, 16, (255, 190, 66))
    for k in range(9):  # hair strands catching the light
        hx = cx - 88 + k * 22
        sway = 5 * math.sin(t * 2.2 + k)
        c.arc(hx + sway, head_y - 96 + (k % 3) * 14, 26, 44,
              math.pi * 1.05, math.pi * 1.75, 4, (122, 86, 58))
    c.arc(cx, head_y - 4, 104, 118, math.pi * 1.55, math.pi * 1.95, 7,
          (255, 226, 170, 150))  # rim light
    for k in range(4):  # dress folds
        fx = cx - 66 + k * 44
        c.line(fx, 700 + bob, fx + (k - 1.5) * 16, 1080, 7, (14, 122, 128))
    _draw_face(c, cx, head_y + 6, t)
    if with_phone:
        _draw_phone(c, t)
        # Pointing hand redrawn over the phone edge so the gesture reads.
        hand_r = (cx + 196, 700 + bob + 6 * math.sin(t * 2.1))
        _draw_hand(c, hand_r[0], hand_r[1], t, side=1, pointing=True)

def _draw_phone(c, t):
    bob = 10 * math.sin(t * 1.7)
    x, y, w, h = 492, 392 + bob, 196, 404
    c.rect(x - 8, y - 8, w + 16, h + 16, (30, 38, 52))
    c.rect(x, y, w, h, (246, 250, 252))
    c.rect(x, y, w, 86, (18, 148, 152))
    c.ellipse(x + w / 2, y + 43, 60, 31, (255, 190, 66))
    # Chat bubbles popping in one after another, then holding.
    bubbles = [(0.25, True, 118), (1.05, False, 132), (1.85, True, 96)]
    for start, mine, bw in bubbles:
        f = min(1.0, max(0.0, (t - start) / 0.35))
        if f <= 0:
            continue
        grow = 0.6 + 0.4 * f
        bx = x + w - 18 - bw * grow if mine else x + 18
        by = y + 118 + bubbles.index((start, mine, bw)) * 86
        color = (190, 242, 226) if mine else (226, 236, 244)
        c.rect(bx, by, bw * grow, 58 * grow, color)
        for k in range(3):
            c.rect(bx + 14, by + 13 + k * 15, (bw - 34 - k * 22) * grow, 7,
                   (120, 150, 160))
    # Typing dots + send button pulse.
    for k in range(3):
        r = 7 + 3 * abs(math.sin(t * 4 - k * 0.9))
        c.ellipse(x + 42 + k * 30, y + h - 42, r, r, (18, 148, 152))
    pulse = 26 + 4 * math.sin(t * 3.2)
    c.ellipse(x + w - 44, y + h - 42, pulse, pulse, (255, 150, 60))
    c.polygon([(x + w - 56, y + h - 54), (x + w - 30, y + h - 42),
               (x + w - 56, y + h - 30)], (255, 255, 255))

def _draw_market(c, t):
    # Stall awning with stripes and scalloped edge.
    for k in range(8):
        x0 = 30 + k * 82.5
        color = (214, 64, 64) if k % 2 == 0 else (252, 244, 226)
        c.polygon([(x0, 300), (x0 + 82.5, 300), (x0 + 96, 196), (x0 + 14, 196)],
                  color)
        c.ellipse(x0 + 41, 302, 42, 24, color)
    c.rect(56, 300, 16, 560, (120, 82, 52))
    c.rect(648, 300, 16, 560, (120, 82, 52))
    # Hanging price sign (Arabic text burned by ffmpeg drawtext).
    sway = 4 * math.sin(t * 1.6)
    c.line(252, 318, 252 + sway, 372, 6, (120, 82, 52))
    c.line(468, 318, 468 + sway, 372, 6, (120, 82, 52))
    c.rect(196 + sway, 372, 328, 104, (255, 248, 222))
    c.rect(196 + sway, 372, 328, 12, (214, 64, 64))
    c.rect(196 + sway, 464, 328, 12, (214, 64, 64))
    bob = 6 * math.sin(t * 2.0)
    cx, head_y = 300, 618 + bob
    _draw_character(c, t, cx=cx, head_y=head_y, scale=0.86)
    # One relaxed hand presents the tomatoes, briefly, not a loop.
    pose, env = _gesture(t, _speech_amp(t) or 0.0)
    if env > 0.45:
        hx, hy = cx + 196, 612 + bob
        c.ellipse(hx, hy - 22, 40, 36, (226, 48, 42))
        c.ellipse(hx - 13, hy - 36, 12, 9, (255, 130, 110))
        c.polygon([(hx - 16, hy - 54), (hx + 16, hy - 54), (hx, hy - 38)],
                  (52, 150, 70))
    # Counter with crates of tomatoes, greens and onions.
    c.rect(36, 902, 648, 34, (146, 100, 62))
    c.rect(52, 936, 616, 150, (120, 82, 52))
    for k in range(6):
        c.rect(52 + k * 104, 936, 10, 150, (102, 68, 42))
    crates = [(58, (226, 48, 42)), (268, (64, 170, 84)), (478, (238, 196, 120))]
    for ci, (x0, produce) in enumerate(crates):
        for row in range(2):
            for k in range(4):
                px = x0 + 34 + k * 46 + (row % 2) * 20
                py = 884 - row * 40 + 3 * math.sin(t * 2.2 + k + ci)
                c.ellipse(px, py, 27, 24, produce)
                if ci == 0:
                    c.polygon([(px - 10, py - 24), (px + 10, py - 24),
                               (px, py - 12)], (52, 150, 70))
                    c.ellipse(px - 9, py - 9, 8, 6, (255, 140, 120))
                elif ci == 1:
                    c.ellipse(px - 12, py - 16, 16, 10, (96, 200, 110))
                    c.ellipse(px + 12, py - 18, 16, 10, (44, 140, 66))
        c.rect(x0, 892, 196, 20, (166, 116, 72))
        c.rect(x0, 892, 196, 8, (190, 140, 92))

def _draw_generic(c, t):
    _draw_presenter(c, t, with_phone=False)
    # Speech bubble with animated dots.
    pop = 0.92 + 0.08 * math.sin(t * 2.4)
    bx, by, bw, bh = 430, 300, 238 * pop, 132 * pop
    c.rect(bx, by, bw, bh, (255, 255, 255))
    c.polygon([(bx + 30, by + bh), (bx + 86, by + bh), (bx + 44, by + bh + 52)],
              (255, 255, 255))
    for k in range(3):
        r = 13 + 5 * abs(math.sin(t * 4.2 - k * 0.9))
        c.ellipse(bx + 58 + k * 62, by + bh / 2, r, r, (18, 148, 152))

def _draw_backdrop(c, t, kind):
    """Topic stage behind the character: parallax props, soft shadows,
    animated details (steam, waves, chart, code) so every idea gets its
    own living set instead of one generic sky."""
    drift = 10 * math.sin(t * 0.45)  # parallax sway
    if kind == "sea":
        c.rect(0, 760, 720, 520, (38, 132, 186))
        for row in range(6):
            y = 800 + row * 78
            for k in range(5):
                x = ((k * 170 + t * (26 + row * 7)) % 820) - 50
                c.arc(x, y, 52, 15, math.pi * 1.05, math.pi * 1.95, 7,
                      (190, 232, 248, 170))
        bx, by = 520 + drift, 700 + 12 * math.sin(t * 1.6)
        c.polygon([(bx - 95, by), (bx + 95, by), (bx + 60, by + 46),
                   (bx - 60, by + 46)], (214, 84, 64))
        c.line(bx, by, bx, by - 150, 9, (120, 82, 52))
        c.polygon([(bx + 6, by - 148), (bx + 6, by - 14),
                   (bx + 92 + 8 * math.sin(t * 3), by - 14)], (255, 250, 238))
        return
    if kind == "city":
        for i, (x, w, h, col) in enumerate(
                ((8, 118, 560, (148, 168, 196)), (132, 96, 700, (120, 146, 184)),
                 (492, 104, 640, (136, 158, 190)), (602, 112, 520, (156, 174, 200)))):
            top = 1080 - h
            c.rect(x + drift * (0.4 + i * 0.15), top, w, h, col)
            for r in range(7):
                for k in range(3):
                    lit = (r * 3 + k + i) % 3 == 0
                    c.rect(x + 14 + k * (w - 28) / 3 + drift * (0.4 + i * 0.15),
                           top + 26 + r * (h - 60) / 7, 18, 26,
                           (255, 224, 130) if lit else (214, 230, 244))
        c.rect(0, 1080, 720, 200, (92, 102, 118))
        for k in range(6):
            c.rect(((k * 150 - t * 130) % 780) - 30, 1168, 74, 12, (255, 240, 190))
        return
    # Indoor stages share a warm wall + floor.
    c.rect(0, 0, 720, 1010, (250, 240, 226))
    c.rect(0, 1010, 720, 270, (222, 190, 152))
    for k in range(7):
        c.line(0, 1046 + k * 38, 720, 1046 + k * 38, 3, (204, 172, 132))
    c.ellipse(360, 1146, 300, 52, (238, 214, 182))  # rug
    c.ellipse(360, 1146, 238, 38, (246, 226, 198))
    if kind == "tech":
        x, y = 392 + drift, 300
        c.shadow(x + 140, y + 252, 150, 18, 50)
        c.rounded_rect(x, y, 280, 196, 16, (34, 44, 62))
        c.rounded_rect(x + 14, y + 14, 252, 168, 10, (22, 32, 48))
        for r in range(6):
            wline = 60 + ((r * 53) % 130)
            col = [(96, 220, 190), (255, 196, 96), (140, 190, 255)][r % 3]
            c.rounded_rect(x + 30 + (r % 2) * 26, y + 34 + r * 24,
                           wline * min(1, max(0, t * 0.8 - r * 0.22)), 11, 5, col)
        if int(t * 2) % 2 == 0:
            c.rect(x + 34, y + 34 + 6 * 24, 12, 16, (240, 248, 255))
        c.polygon([(x - 26, y + 226), (x + 306, y + 226), (x + 280, y + 196),
                   (x, y + 196)], (70, 84, 106))
        for i in range(5):  # floating UI chips
            a = t * 0.8 + i * 1.7
            px, py = 120 + i * 128, 210 + 34 * math.sin(a)
            c.rounded_rect(px - 34, py - 22, 68, 44, 14, (255, 255, 255, 225))
            c.ellipse(px, py, 13, 13, [(18, 148, 152), (255, 150, 60),
                                        (150, 62, 120)][i % 3])
    elif kind == "study":
        for i, (x, col) in enumerate(((56, (214, 84, 64)), (96, (18, 148, 152)),
                                      (136, (255, 190, 66)))):
            c.rounded_rect(x + drift, 560 - i * 8, 34, 210, 6, col)
            c.rect(x + drift, 596 - i * 8, 34, 12, (255, 248, 230))
        c.rounded_rect(500 + drift, 430, 164, 210, 12, (255, 252, 244))
        c.line(582 + drift, 430, 582 + drift, 640, 6, (220, 206, 182))
        for r in range(6):
            c.rect(522 + drift, 462 + r * 28, 44, 8, (170, 186, 200))
            c.rect(600 + drift, 462 + r * 28, 44, 8, (170, 186, 200))
        lx, ly = 596, 250
        c.line(lx, ly + 130, lx - 40, ly, 12, (70, 84, 106))
        c.polygon([(lx - 86, ly + 8), (lx - 6, ly - 44), (lx + 34, ly + 30)],
                  (255, 190, 66))
        c.ellipse(lx - 30, ly + 26, 66, 30, (255, 226, 140, 110))
    elif kind == "gym":
        for i, x in enumerate((84, 636)):
            bounce = 8 * abs(math.sin(t * 3.4 + i * 1.6))
            c.shadow(x, 1010, 74, 16, 56)
            c.line(x - 58, 946 - bounce, x + 58, 946 - bounce, 17, (52, 62, 78))
            for side in (-1, 1):
                c.ellipse(x + side * 58, 946 - bounce, 30, 52, (34, 44, 62))
                c.ellipse(x + side * 58, 946 - bounce, 19, 38, (70, 84, 106))
        c.arc(360, 330, 210, 120, math.pi * 1.08, math.pi * 1.92, 16,
              (18, 148, 152))
        for k in range(9):  # rising energy ticks
            a = math.pi * (1.12 + k * 0.095)
            r = 196 + 16 * math.sin(t * 4 + k)
            c.ellipse(360 + r * math.cos(a), 330 + r * 0.57 * math.sin(a),
                      9, 9, (255, 150, 60))
    elif kind == "cooking":
        x, y = 470 + drift, 640
        c.shadow(x + 110, y + 210, 130, 20, 56)
        c.rounded_rect(x, y + 60, 220, 140, 26, (84, 96, 112))
        c.ellipse(x + 110, y + 62, 112, 30, (52, 62, 78))
        c.ellipse(x + 110, y + 58, 96, 24, (238, 150, 70))
        for k in range(7):
            c.ellipse(x + 44 + k * 22, y + 52 + 6 * math.sin(t * 3 + k),
                      13, 10, [(226, 48, 42), (64, 170, 84), (255, 214, 84)][k % 3])
        for k in range(3):  # steam curls
            sx = x + 62 + k * 48
            for j in range(4):
                c.ellipse(sx + 14 * math.sin(t * 2.4 + j + k),
                          y + 18 - j * 44 - (t * 26 + k * 30) % 44,
                          15 - j * 2, 20 - j * 3, (255, 255, 255, 105))
        c.line(x - 8, y + 104, x - 58, y + 88, 16, (52, 62, 78))
        c.line(x + 228, y + 104, x + 278, y + 88, 16, (52, 62, 78))
    elif kind == "health":
        c.rounded_rect(486 + drift, 250, 168, 168, 28, (255, 255, 255))
        c.rect(548 + drift, 282, 44, 104, (226, 64, 84))
        c.rect(518 + drift, 312, 104, 44, (226, 64, 84))
        pts = [(70 + k * 34, 470 - (54 if k % 4 == 2 else 0)
                - 10 * math.sin(t * 5 + k)) for k in range(6)]
        for a, b in zip(pts, pts[1:]):
            c.line(a[0], a[1], b[0], b[1], 9, (18, 148, 152))
        c.ellipse(pts[-1][0], pts[-1][1], 12, 12, (226, 64, 84))
    elif kind == "money":
        base_y = 880
        for i, h in enumerate((120, 190, 160, 270, 360)):
            grow = _entrance(t, 0.25 + i * 0.28, 0.6)
            c.rounded_rect(452 + i * 50, base_y - h * grow, 38, h * grow, 8,
                           (18, 168, 140) if i < 4 else (255, 170, 60))
        pts = [(470 + i * 50, base_y - h - 26) for i, h in
               enumerate((120, 190, 160, 270, 360))]
        for a, b in zip(pts, pts[1:]):
            c.line(a[0], a[1], b[0], b[1], 8, (214, 84, 64))
        for i in range(6):  # floating coins
            a = t * 1.1 + i * 1.9
            px, py = 110 + i * 104, 300 + 46 * math.sin(a)
            squash = abs(math.cos(t * 2.6 + i))
            c.ellipse(px, py, 30 * max(0.18, squash), 30, (255, 196, 66))
            c.ellipse(px, py, 21 * max(0.18, squash), 21, (255, 220, 110))
    elif kind == "idea":
        bx, by = 540 + drift, 360 + 14 * math.sin(t * 1.8)
        glow = 92 + 16 * math.sin(t * 3.2)
        c.ellipse(bx, by, glow, glow, (255, 224, 130, 74))
        c.ellipse(bx, by, 64, 72, (255, 214, 84))
        c.ellipse(bx - 20, by - 26, 20, 28, (255, 242, 190))
        c.line(bx - 22, by + 8, bx, by - 34, 8, (190, 130, 40))
        c.line(bx + 22, by + 8, bx, by - 34, 8, (190, 130, 40))
        c.rounded_rect(bx - 30, by + 66, 60, 44, 10, (120, 132, 148))
        for k in range(8):
            a = t * 0.5 + k * math.pi / 4
            c.line(bx + 92 * math.cos(a), by + 92 * math.sin(a),
                   bx + 116 * math.cos(a), by + 116 * math.sin(a),
                   8, (255, 190, 66))
    else:  # character / presenter indoor-outdoor hybrid: framed art + plant
        c.rounded_rect(64 + drift, 250, 150, 190, 14, (255, 252, 244))
        c.ellipse(139 + drift, 322, 34, 34, (255, 190, 66))
        c.polygon([(84 + drift, 420), (150 + drift, 336), (196 + drift, 420)],
                  (96, 176, 140))
        px = 614
        c.polygon([(px - 44, 1010), (px + 44, 1010), (px + 32, 920),
                   (px - 32, 920)], (196, 104, 72))
        for k in range(6):
            a = -math.pi / 2 + (k - 2.5) * 0.42 + 0.06 * math.sin(t * 2 + k)
            c.line(px, 924, px + 118 * math.cos(a), 924 + 118 * math.sin(a),
                   15, (64, 160, 92))
            c.ellipse(px + 122 * math.cos(a), 924 + 122 * math.sin(a),
                      24, 15, (84, 186, 108))

def generated_scene_kind(idea, text, scene=None):
    scene = scene or {}
    # Scene text/visual first: the overall idea must not paint every
    # scene with the same set (a market idea made presenter scenes market).
    hay = _norm_text(f"{text or ''} {scene.get('visual') or ''}")
    idea_hay = _norm_text(idea or "")
    rules = [
        ("market", r"(خضار|قوطه|طماطم|سوق|بياعه|بايعه|فاكهه|vegetable|market|tomato)"),
        ("cooking", r"(طبخ|وصفه|مطبخ|اكل|شيف|cooking|kitchen|recipe|chef)"),
        ("gym", r"(جيم|تمرين|رياضه|عضلات|لياقه|gym|workout|fitness)"),
        ("study", r"(مذاكره|دراسه|تعليم|طالب|امتحان|كتاب|study|school|exam)"),
        ("health", r"(دكتور|عياده|صحه|مريض|اسنان|doctor|clinic|health)"),
        ("sea", r"(بحر|شاطئ|سفر|رحله|مركب|sea|beach|travel|boat)"),
        ("city", r"(مدينه|شارع|عربيه|سياره|city|street|car)"),
        ("money", r"(فلوس|مال|ربح|استثمار|مشروع|بيزنس|محل|مبيعات|money|business|profit)"),
        ("tech", r"(برمجه|كود|ذكاء|كمبيوتر|لابتوب|موقع|coding|software|laptop|ai)"),
        ("idea", r"(فكره|ابداع|نجاح|هدف|حلم|idea|success|goal)"),
        ("presenter", r"(موبايل|هاتف|أزفيرا|تيليجرام|واتساب|تطبيق|smartphone|phone|zafi|presenter|مقدمه|شخصيه)"),
    ]
    for kind, pattern in rules:
        if re.search(pattern, hay):
            return kind
    for kind, pattern in rules:
        if re.search(pattern, idea_hay):
            return kind
    return "character"

_GENERATED_LABELS = {
    # kind -> (sign text, x, y, fontsize) in 720x1280, or None.
    "presenter": ("أزفيرا", 590, 435, 42),
    "market": ("كيلو القوطة بـ10", 360, 424, 46),
    "character": None,
}

# --- AZVIRA night-escalator cartoon style (Khaled 2026-12-29) ----------
# Reference look he asked for: vertical night station, tall arched
# windows over a lit city, two diagonal escalators, small round-faced
# people with simple tired expressions riding past each other, muted
# navy/teal/sage with warm gold lamps. Original drawing code only; the
# ten selectable characters keep their colours/hair and the main one
# still lip-syncs to the real voice envelope.
NIGHT_STYLE_ID = 'azvira-night-escalator'
_NIGHT_OUTLINE = (22, 24, 38)
_NIGHT_FACE = (247, 241, 233)
_NIGHT_RIDERS = [
    # outfit, hair, style, prop
    ((146, 84, 52), (40, 32, 28), "cap", "box"),
    ((74, 96, 120), (168, 168, 172), "grey", "cane"),
    ((96, 74, 110), (34, 28, 26), "bun", "mirror"),
    ((64, 110, 96), (58, 38, 30), "long", "ball"),
    ((120, 58, 58), (26, 24, 26), "short", "trophy"),
    ((84, 84, 96), (46, 30, 24), "curly", "bag"),
]
_NIGHT_KIND_PROP = {"market": "box", "money": "bag", "study": "book",
                    "tech": "phone", "presenter": "phone",
                    "health": "book", "idea": "trophy", "gym": "ball",
                    "cooking": "box", "sea": "bag", "city": "phone",
                    "character": None}

def _night_arch(c, x, y, w, h, t, seed):
    sage, sage_d = (116, 138, 128), (82, 104, 98)
    # Frame: rectangle + semicircular top, then the glass inset.
    c.rect(x, y + w / 2, w, h - w / 2, sage)
    c.ellipse(x + w / 2, y + w / 2, w / 2, w / 2, sage)
    ix, iy, iw, ih = x + 14, y + 14, w - 28, h - 28
    c.rect(ix, iy + iw / 2, iw, ih - iw / 2, (40, 42, 92))
    c.ellipse(ix + iw / 2, iy + iw / 2, iw / 2, iw / 2, (40, 42, 92))
    # Night gradient bands inside the glass (clipped by re-drawing the
    # frame edges afterwards is overkill; bands stay inside the inset).
    for k in range(6):
        yy = iy + ih * k / 6
        col = (40 + k * 4, 42 + k * 5, 92 - k * 6)
        c.rect(ix + 4, yy + iw / 2 - 30, iw - 8, ih / 6, col)
    c.ellipse(ix + iw / 2, iy + iw / 2, iw / 2 - 4, iw / 2 - 4, (44, 46, 96))
    # Stars + moon, deterministic per window.
    for k in range(14):
        sx = ix + 12 + ((seed * 37 + k * 53) % max(20, int(iw - 24)))
        sy = iy + 26 + ((seed * 61 + k * 41) % 240)
        tw = 0.6 + 0.4 * math.sin(t * 1.7 + k * 1.3 + seed)
        c.ellipse(sx, sy, 2.2 * tw, 2.2 * tw, (232, 230, 210))
    if seed % 3 == 1:
        c.ellipse(ix + iw - 42, iy + 96, 21, 21, (240, 232, 200))
        c.ellipse(ix + iw - 34, iy + 90, 18, 18, (44, 46, 96))
    # City silhouette with lit windows along the bottom of the glass.
    base = iy + ih - 6
    bx = ix + 6
    k = 0
    while bx < ix + iw - 18:
        bw = 26 + ((seed * 29 + k * 17) % 30)
        bh = 90 + ((seed * 43 + k * 31) % 150)
        c.rect(bx, base - bh, bw, bh, (24, 28, 58))
        for wy in range(int(base - bh + 14), int(base - 16), 22):
            for wx in range(int(bx + 6), int(bx + bw - 6), 13):
                if (wx * 7 + wy * 13 + seed) % 5 == 0:
                    c.rect(wx, wy, 5, 7, (244, 198, 110))
        bx += bw + 7
        k += 1
    # Mullions + sill + a little plant, like the reference.
    c.line(ix + iw / 2, iy + 8, ix + iw / 2, iy + ih, 7, sage_d)
    for f in (0.34, 0.58, 0.8):
        c.line(ix, iy + ih * f, ix + iw, iy + ih * f, 6, sage_d)
    c.rect(x - 8, y + h, w + 16, 14, sage_d)
    px = x + w - 34
    c.polygon([(px - 15, y + h), (px + 15, y + h), (px + 10, y + h - 24),
               (px - 10, y + h - 24)], (150, 96, 70))
    for k in range(5):
        a = -math.pi / 2 + (k - 2) * 0.45
        c.line(px, y + h - 22, px + 26 * math.cos(a), y + h - 22 + 26 * math.sin(a),
               6, (70, 140, 92))

def _night_lamp(c, x, y, t, seed):
    glow = 0.75 + 0.25 * math.sin(t * 2.2 + seed * 2.0)
    c.ellipse(x, y, 44 * glow, 44 * glow, (244, 198, 110, 26))
    c.ellipse(x, y, 26 * glow, 26 * glow, (244, 198, 110, 40))
    c.rounded_rect(x - 13, y - 24, 26, 48, 8, (196, 158, 96))
    c.rounded_rect(x - 9, y - 19, 18, 38, 6, (252, 224, 160))
    c.rect(x - 16, y - 30, 32, 7, (120, 96, 64))
    c.rect(x - 16, y + 24, 32, 7, (120, 96, 64))

def _night_band(c, top_y, dy, thickness, color):
    c.polygon([(-60, top_y(-60) + dy), (780, top_y(780) + dy),
               (780, top_y(780) + dy + thickness),
               (-60, top_y(-60) + dy + thickness)], color)

def _night_escalator(c, t, cy, direction, scene_i):
    """One diagonal escalator band; steps travel with `direction`."""
    slope = -0.5
    def top_y(x):
        return cy + slope * (x - 360)
    # Side panel (teal tiles) then the step band on top of it.
    c.polygon([(-60, top_y(-60) + 34), (780, top_y(780) + 34),
               (780, top_y(780) + 150), (-60, top_y(-60) + 150)],
              (66, 92, 96))
    for gx in range(-40, 800, 56):
        c.rect(gx, top_y(gx) + 40, 3, 106, (52, 74, 80))
    for dy in (78, 114):
        _night_band(c, top_y, dy, 3, (52, 74, 80))
    _night_band(c, top_y, 148, 5, (196, 158, 96))
    c.polygon([(-60, top_y(-60)), (780, top_y(780)),
               (780, top_y(780) + 40), (-60, top_y(-60) + 40)],
              (104, 118, 122))
    # Moving step grooves.
    off = (t * 46 * direction) % 52
    for gx in range(-80, 820, 52):
        x = gx + off
        c.line(x, top_y(x) + 4, x + 30, top_y(x + 30) + 4, 5, (70, 84, 90))
        c.line(x, top_y(x) + 38, x, top_y(x) + 6, 4, (70, 84, 90))
    # Handrails: dark rail + warm gold edge light with travelling dots.
    for dy, wd, col in ((-70, 13, (30, 34, 48)), (-55, 5, (150, 160, 158)),
                        (-20, 9, (30, 34, 48))):
        _night_band(c, top_y, dy, wd, col)
    for k in range(9):
        x = ((k * 104 + t * 46 * direction) % 900) - 90
        c.ellipse(x, top_y(x) - 34, 5, 5, (244, 198, 110))
    return top_y

def _night_prop(c, prop, hx, hy, s, t):
    if prop == "ball":
        c.ellipse(hx, hy, 26 * s, 26 * s, (216, 118, 62))
        c.arc(hx, hy, 26 * s, 26 * s, 0, math.pi * 2, 4 * s, _NIGHT_OUTLINE)
        c.line(hx - 26 * s, hy, hx + 26 * s, hy, 3 * s, _NIGHT_OUTLINE)
        c.arc(hx, hy, 13 * s, 26 * s, 0, math.pi * 2, 3 * s, _NIGHT_OUTLINE)
    elif prop == "box":
        c.rounded_rect(hx - 30 * s, hy - 22 * s, 60 * s, 44 * s, 5 * s,
                       (196, 152, 96))
        c.line(hx - 30 * s, hy - 6 * s, hx + 30 * s, hy - 6 * s, 4 * s,
               (150, 110, 66))
        c.line(hx, hy - 22 * s, hx, hy + 22 * s, 4 * s, (150, 110, 66))
    elif prop == "cane":
        c.line(hx, hy - 6 * s, hx + 8 * s, hy + 92 * s, 6 * s, (120, 84, 52))
        c.arc(hx - 6 * s, hy - 8 * s, 12 * s, 10 * s, math.pi, math.pi * 2,
              6 * s, (120, 84, 52))
    elif prop == "mirror":
        c.ellipse(hx, hy - 16 * s, 20 * s, 26 * s, (196, 214, 224))
        c.arc(hx, hy - 16 * s, 20 * s, 26 * s, 0, math.pi * 2, 5 * s,
              (170, 132, 80))
        c.line(hx, hy + 10 * s, hx, hy + 34 * s, 7 * s, (170, 132, 80))
    elif prop == "trophy":
        c.polygon([(hx - 22 * s, hy - 34 * s), (hx + 22 * s, hy - 34 * s),
                   (hx + 13 * s, hy + 2 * s), (hx - 13 * s, hy + 2 * s)],
                  (232, 186, 84))
        c.arc(hx - 26 * s, hy - 22 * s, 11 * s, 13 * s, math.pi * 0.5,
              math.pi * 1.6, 5 * s, (232, 186, 84))
        c.arc(hx + 26 * s, hy - 22 * s, 11 * s, 13 * s, -math.pi * 0.6,
              math.pi * 0.5, 5 * s, (232, 186, 84))
        c.rect(hx - 5 * s, hy + 2 * s, 10 * s, 16 * s, (196, 152, 64))
        c.rect(hx - 17 * s, hy + 18 * s, 34 * s, 9 * s, (150, 110, 52))
    elif prop == "bag":
        c.rounded_rect(hx - 24 * s, hy - 8 * s, 48 * s, 40 * s, 7 * s,
                       (96, 74, 58))
        c.arc(hx, hy - 8 * s, 16 * s, 15 * s, math.pi, math.pi * 2, 6 * s,
              (70, 52, 40))
        c.rect(hx - 24 * s, hy + 6 * s, 48 * s, 6 * s, (232, 186, 84))
    elif prop == "book":
        c.polygon([(hx - 28 * s, hy - 20 * s), (hx, hy - 12 * s),
                   (hx, hy + 24 * s), (hx - 28 * s, hy + 16 * s)],
                  (240, 234, 218))
        c.polygon([(hx + 28 * s, hy - 20 * s), (hx, hy - 12 * s),
                   (hx, hy + 24 * s), (hx + 28 * s, hy + 16 * s)],
                  (226, 218, 198))
        c.line(hx, hy - 12 * s, hx, hy + 24 * s, 4 * s, (150, 140, 120))
    elif prop == "phone":
        c.rounded_rect(hx - 15 * s, hy - 30 * s, 30 * s, 56 * s, 7 * s,
                       (28, 32, 46))
        c.rounded_rect(hx - 11 * s, hy - 25 * s, 22 * s, 42 * s, 5 * s,
                       (120, 200, 210))
        c.ellipse(hx, hy + 21 * s, 3.5 * s, 3.5 * s, (200, 210, 220))

def _night_person(c, x, feet_y, s, outfit, hair, style, prop, t,
                  main=False, tired=True, glasses=False, accent=None):
    """Small round-faced rider. Main character faces the viewer and
    lip-syncs; passers-by keep the reference's weary closed-eye look."""
    amp = (_speech_amp(t) or 0.0) if main else 0.0
    bob = (2.6 * math.sin(t * 1.8) + (3.0 * amp * math.sin(t * 6.0) if main else 0)) * s
    hip_y = feet_y - 86 * s + bob
    shoulder_y = feet_y - 158 * s + bob
    head_cy = feet_y - 208 * s + bob
    head_r = 46 * s
    c.ellipse(x, feet_y + 8 * s, 52 * s, 10 * s, (16, 20, 34, 80))
    # Legs + shoes (dark trousers, simple lines like the reference).
    for side in (-1, 1):
        c.line(x + side * 17 * s, hip_y, x + side * 21 * s, feet_y - 8 * s,
               21 * s, (44, 46, 62))
        c.ellipse(x + side * 24 * s, feet_y - 4 * s, 17 * s, 8 * s,
                   _NIGHT_OUTLINE)
    # Body with a dark outline pass underneath.
    for grow, col in ((5 * s, _NIGHT_OUTLINE), (0, outfit)):
        c.polygon([(x - 40 * s - grow, hip_y + 14 * s),
                   (x - 34 * s - grow, shoulder_y),
                   (x + 34 * s + grow, shoulder_y),
                   (x + 40 * s + grow, hip_y + 14 * s)], col)
    if accent:
        c.polygon([(x - 13 * s, shoulder_y + 4 * s),
                   (x + 13 * s, shoulder_y + 4 * s),
                   (x, shoulder_y + 52 * s)], accent)
    # Arms: main gestures on speech beats; riders hold their prop / rail.
    pose, env = _gesture(t, amp) if main else ("rest", 0.0)
    hands = {}
    for side in (-1, 1):
        sx, sy = x + side * 34 * s, shoulder_y + 14 * s
        if main and side == 1 and pose != "rest":
            hx = x + (74 + 16 * env) * s
            hy = shoulder_y + (58 - 44 * env) * s
        elif prop and side == 1:
            hx, hy = x + 52 * s, hip_y - 26 * s
        else:
            hx, hy = x + side * 54 * s, hip_y - 8 * s
        hands[side] = (hx, hy)
        c.line(sx, sy, hx, hy, 19 * s, outfit)
        c.ellipse(hx, hy, 11 * s, 11 * s, _NIGHT_FACE)
        if main:  # five little fingers on the gesturing hand
            for fk in range(5):
                a = -1.2 + fk * 0.55
                c.line(hx, hy, hx + 15 * s * math.cos(a),
                       hy + 15 * s * math.sin(a), 4.5 * s, _NIGHT_FACE)
    if prop:
        _night_prop(c, prop, hands[1][0] + 8 * s, hands[1][1] - 4 * s, s, t)
    # Hair behind the face for long/hijab/curly styles.
    if style in ("long", "hijab", "curly", "bob"):
        c.ellipse(x, head_cy - 4 * s, head_r + 9 * s, head_r + 13 * s, hair)
        drop = {"long": 96, "hijab": 88, "curly": 62, "bob": 48}[style]
        c.ellipse(x - (head_r + 2 * s), head_cy + drop * 0.42 * s,
                  15 * s, drop * 0.55 * s, hair)
        c.ellipse(x + (head_r + 2 * s), head_cy + drop * 0.42 * s,
                  15 * s, drop * 0.55 * s, hair)
        if style == "curly":
            for k in range(9):
                a = math.pi * (0.08 + k * 0.11)
                c.ellipse(x - (head_r + 4 * s) * math.cos(a),
                          head_cy - (head_r + 2 * s) * math.sin(a) + 10 * s,
                          13 * s, 13 * s, hair)
    # Face: pale round, dark outline, rosy cheeks.
    c.ellipse(x, head_cy, head_r + 4 * s, head_r + 6 * s, _NIGHT_OUTLINE)
    c.ellipse(x, head_cy, head_r, head_r + 2 * s, _NIGHT_FACE)
    for side in (-1, 1):
        c.ellipse(x + side * 29 * s, head_cy + 17 * s, 9 * s, 6 * s,
                  (238, 168, 150, 150))
    # Hair cap / hijab wrap / cap / bun / beard over the face top.
    if style == "hijab":
        c.polygon([(x - head_r, head_cy - 8 * s), (x - 26 * s, head_cy - head_r - 4 * s),
                   (x + 27 * s, head_cy - head_r - 4 * s), (x + head_r, head_cy - 10 * s),
                   (x + 32 * s, head_cy + 2 * s), (x, head_cy - 24 * s),
                   (x - 32 * s, head_cy + 2 * s)], hair)
    elif style == "cap":
        c.ellipse(x, head_cy - head_r + 14 * s, head_r + 2 * s, 24 * s, hair)
        c.ellipse(x + head_r + 12 * s, head_cy - head_r + 22 * s, 26 * s, 8 * s, hair)
    elif style in ("short", "slick", "grey", "beard", "bun", "long", "bob", "curly"):
        c.polygon([(x - head_r, head_cy - 12 * s), (x - 28 * s, head_cy - head_r - 2 * s),
                   (x + 18 * s, head_cy - head_r - 6 * s), (x + head_r, head_cy - 22 * s),
                   (x + 36 * s, head_cy - 2 * s), (x + 8 * s, head_cy - 24 * s),
                   (x - 22 * s, head_cy - 22 * s), (x - 38 * s, head_cy + 2 * s)], hair)
        if style == "bun":
            c.ellipse(x, head_cy - head_r - 8 * s, 19 * s, 16 * s, hair)
        if style == "beard":
            c.ellipse(x, head_cy + 34 * s, 34 * s, 24 * s, hair)
            c.ellipse(x, head_cy + 22 * s, 27 * s, 18 * s, _NIGHT_FACE)
    if glasses:
        for side in (-1, 1):
            c.arc(x + side * 18 * s, head_cy + 2 * s, 14 * s, 12 * s,
                  0, math.pi * 2, 4 * s, _NIGHT_OUTLINE)
        c.line(x - 5 * s, head_cy, x + 5 * s, head_cy, 4 * s, _NIGHT_OUTLINE)
    # Eyes/brows/mouth: main awake + lip-sync, riders weary.
    blink = main and (t % 3.7) > 3.52
    for side in (-1, 1):
        ex = x + side * 18 * s
        if tired or blink:
            c.arc(ex, head_cy + 2 * s, 8 * s, 6 * s, math.pi * 1.08,
                  math.pi * 1.92, 4.5 * s, _NIGHT_OUTLINE)
        else:
            c.ellipse(ex, head_cy + 2 * s, 4.6 * s, 6.4 * s, _NIGHT_OUTLINE)
        brow_dy = (7 if tired else 0) * s
        c.line(ex - 9 * s, head_cy - 15 * s + brow_dy,
               ex + 9 * s, head_cy - 17 * s, 4.5 * s, _NIGHT_OUTLINE)
    if main:
        open_h = 2.5 + 9 * amp
        c.ellipse(x, head_cy + 26 * s, (6 + 3 * amp) * s, open_h * s,
                  (122, 58, 58))
        if amp > 0.25:
            c.ellipse(x, head_cy + (26 + open_h * 0.4) * s, 5 * s, 3.4 * s,
                      (216, 120, 120))
    elif tired:
        c.arc(x, head_cy + 34 * s, 9 * s, 7 * s, math.pi * 1.15,
              math.pi * 1.85, 4.5 * s, _NIGHT_OUTLINE)
    else:
        c.arc(x, head_cy + 20 * s, 10 * s, 8 * s, math.pi * 0.15,
              math.pi * 0.85, 4.5 * s, _NIGHT_OUTLINE)
    return head_cy

_NIGHT_BG_CACHE = {}

def _night_background(scene_i):
    """Static station (wall, arches, lamps, floor, vignette) baked
    once per scene; per-frame work is escalators + people only."""
    if scene_i in _NIGHT_BG_CACHE:
        return _NIGHT_BG_CACHE[scene_i]
    c = _Canvas((24, 30, 56), (46, 60, 70))
    c.frame()
    c.rect(0, 0, 720, 1280, (46, 60, 70))
    for gx in range(0, 721, 90):
        c.line(gx, 0, gx, 1280, 3, (40, 52, 62))
    drift = 10 * math.sin(scene_i * 1.7)
    for i, ax in enumerate((-96, 150, 396, 642)):
        _night_arch(c, ax + drift * (0.4 + i * 0.15), 66, 196, 640, 0.0,
                    scene_i * 4 + i + 1)
    for i, lx in enumerate((128, 374, 620)):
        _night_lamp(c, lx + drift * 0.6, 330, 0.0, scene_i + i)
    c.polygon([(0, 1130), (720, 1010), (720, 1280), (0, 1280)], (52, 68, 76))
    for gx in range(-60, 800, 72):
        c.line(gx, 1280, gx + 190, 1006, 3, (44, 58, 66))
    for k in range(5):
        a = 26 - k * 5
        c.rect(0, k * 26, 720, 26, (10, 12, 26, a))
        c.rect(0, 1280 - (k + 1) * 26, 720, 26, (10, 12, 26, a))
        c.rect(k * 18, 0, 18, 1280, (10, 12, 26, a))
        c.rect(720 - (k + 1) * 18, 0, 18, 1280, (10, 12, 26, a))
    bg = bytes(c.buf)
    if len(_NIGHT_BG_CACHE) > 4:
        _NIGHT_BG_CACHE.clear()
    _NIGHT_BG_CACHE[scene_i] = bg
    return bg

def _draw_night_scene(c, t, kind, scene_i):
    """Full reference-style frame: arched night station + escalators."""
    c.buf[:] = _night_background(scene_i)
    # Back escalator (riders travelling up/right) + its people.
    back_y = _night_escalator(c, t, 742, 1, scene_i)
    for k in range(3):
        x = ((k * 310 + scene_i * 140 + t * 38) % 980) - 130
        outfit, hair, style, prop = _NIGHT_RIDERS[(scene_i + k) % len(_NIGHT_RIDERS)]
        _night_person(c, x, back_y(x) - 6, 0.82, outfit, hair, style,
                      prop, t + k, tired=True)
    # Front escalator (riders travelling down/left, bigger).
    front_y = _night_escalator(c, t, 1006, -1, scene_i)
    for k in range(2):
        x = 850 - ((k * 430 + scene_i * 210 + t * 30) % 980)
        outfit, hair, style, prop = _NIGHT_RIDERS[(scene_i + k + 3) % len(_NIGHT_RIDERS)]
        _night_person(c, x, front_y(x) - 4, 0.98, outfit, hair, style,
                      prop, t + k * 2, tired=True)
    # The chosen AZVIRA character rides front-centre, awake, talking.
    ch = _char()
    main_x = 330 + 26 * math.sin(t * 0.5 + scene_i)
    _night_person(c, main_x, front_y(main_x) + 58, 1.18, ch["outfit"],
                  ch["hair"], ch["style"], _NIGHT_KIND_PROP.get(kind), t,
                  main=True, tired=False, glasses=bool(ch.get("glasses")),
                  accent=ch.get("accent"))
    # Gold dust + soft vignette, like the reference grade.
    for k in range(26):
        dx = (k * 97 + scene_i * 61 + t * (6 + k % 5)) % 740 - 10
        dy = (k * 149 + scene_i * 83) % 1180 + 40 + 14 * math.sin(t + k)
        c.ellipse(dx, dy, 2.4, 2.4, (244, 210, 140, 90))

# --- AZVIRA night-escalator PRO style (Khaled 2026-12-29, v2) ---------
# He asked for it more professional, a normal character with the same
# small simple hand as his reference clip, and everything else kept.
# Additive layer over the v1 drawing above (nothing deleted): slimmer
# normal proportions, tiny outlined hands with short fingers held
# together (never a white ball, never splayed sticks), cream-framed
# arched windows in perspective, individual 3D escalator steps, thin
# ink outlines, muted navy/purple/teal with warm gold lamps. Voice
# stays Egyptian colloquial by default (ar-EG Shakir/Salma +
# egyptianize wording) unless the user picked another dialect/voice.
_PRO_INK = (24, 26, 40)
_PRO_FACE = (248, 242, 234)
_PRO_CREAM = (205, 194, 168)
_PRO_SAGE = (110, 134, 126)
_PRO_GOLD = (238, 192, 106)
_PRO_HAND_INK = (92, 76, 82)  # soft ink, hands never look gloved

def _pro_hand(c, hx, hy, s, facing=1, grip=False, lift=0.0):
    """Normal small hand like the reference: a little pale palm with
    four short fingers held together and a thumb, thin ink outline.
    grip=True curls the fingers over a rail/prop instead of hanging."""
    # Ink under-pass, then the pale palm.
    c.ellipse(hx, hy, 8.2 * s, 10 * s, _PRO_HAND_INK)
    c.ellipse(hx, hy, 7 * s, 8.8 * s, _PRO_FACE)
    if grip:
        for k in range(4):
            fx = hx + facing * (-6 + k * 4.2) * s
            c.arc(fx, hy + 3 * s, 3.4 * s, 6.5 * s, math.pi * 0.05,
                  math.pi * 0.95, 4.6 * s, _PRO_HAND_INK)
            c.arc(fx, hy + 3 * s, 3.4 * s, 6.5 * s, math.pi * 0.05,
                  math.pi * 0.95, 3.0 * s, _PRO_FACE)
    else:
        for k, ln in enumerate((7, 9, 8, 6)):
            fx = hx + facing * (-4.8 + k * 3.4) * s
            tx = fx + facing * (1.5 + lift * 3) * s
            ty = hy + (7 + ln - lift * 6) * s
            c.line(fx, hy + 5 * s, tx, ty, 4.0 * s, _PRO_HAND_INK)
            c.line(fx, hy + 5 * s, tx, ty, 2.9 * s, _PRO_FACE)
    # Thumb angled in from the side, shorter than the fingers.
    c.line(hx + facing * 7 * s, hy + 1 * s,
           hx + facing * (10 + lift * 4) * s, hy + (7 - lift * 8) * s,
           4.2 * s, _PRO_HAND_INK)
    c.line(hx + facing * 7 * s, hy + 1 * s,
           hx + facing * (10 + lift * 4) * s, hy + (7 - lift * 8) * s,
           3.0 * s, _PRO_FACE)

def _pro_arch(c, x, y, w, h, seed):
    # Cream outer frame, sage trim, deep purple night glass.
    for grow, col in ((10, _PRO_CREAM), (4, _PRO_SAGE), (0, (38, 36, 84))):
        c.rect(x - grow, y + w / 2 - grow, w + 2 * grow,
               h - w / 2 + grow, col)
        c.ellipse(x + w / 2, y + w / 2, w / 2 + grow, w / 2 + grow, col)
    ix, iy, iw, ih = x + 12, y + 12, w - 24, h - 24
    c.rect(ix, iy + iw / 2, iw, ih - iw / 2, (42, 38, 92))
    c.ellipse(ix + iw / 2, iy + iw / 2, iw / 2, iw / 2, (42, 38, 92))
    for k in range(1, 7):  # purple gradient, clipped to the arch
        yy = iy + ih * k / 7
        inset = 0
        if yy < iy + iw / 2:
            inset = iw / 2 - math.sqrt(max(0.0, (iw / 2) ** 2 -
                                           (iy + iw / 2 - yy) ** 2))
        c.rect(ix + inset, yy, iw - 2 * inset, ih / 7 + 2,
               (42 + k * 3, 38 + k * 4, 92 - k * 7))
    for k in range(16):  # stars
        sx = ix + 10 + ((seed * 41 + k * 47) % max(20, int(iw - 20)))
        sy = iy + 22 + ((seed * 67 + k * 37) % 250)
        c.ellipse(sx, sy, 1.8, 1.8, (236, 232, 214))
    if seed % 3 == 2:  # crescent moon in one window
        c.ellipse(ix + iw - 40, iy + 104, 20, 20, (244, 236, 204))
        c.ellipse(ix + iw - 31, iy + 97, 17, 17, (46, 42, 96))
    base = iy + ih - 4  # lit city silhouette
    bx, k = ix + 4, 0
    while bx < ix + iw - 16:
        bw = 24 + ((seed * 31 + k * 19) % 30)
        bh = 96 + ((seed * 47 + k * 29) % 168)
        c.rect(bx, base - bh, bw, bh, (22, 24, 56))
        c.polygon([(bx, base - bh), (bx + bw / 2, base - bh - 12),
                   (bx + bw, base - bh)], (22, 24, 56))
        for wy in range(int(base - bh + 16), int(base - 14), 21):
            for wx in range(int(bx + 6), int(bx + bw - 6), 12):
                if (wx * 7 + wy * 11 + seed) % 5 == 0:
                    c.rect(wx, wy, 5, 7, (246, 202, 116))
        bx += bw + 8
        k += 1
    # Thin mullions, sill, little potted plant like the reference.
    c.rect(ix + iw / 2 - 3, iy + 6, 6, ih - 6, _PRO_SAGE)
    for f in (0.36, 0.6, 0.82):
        c.rect(ix, iy + ih * f - 2.5, iw, 5, _PRO_SAGE)
    c.rect(x - 14, y + h + 6, w + 28, 13, _PRO_CREAM)
    c.rect(x - 14, y + h + 19, w + 28, 6, _PRO_SAGE)
    px = x + w - 30
    c.polygon([(px - 14, y + h + 6), (px + 14, y + h + 6),
               (px + 9, y + h - 18), (px - 9, y + h - 18)], (152, 98, 72))
    for k in range(5):
        a = -math.pi / 2 + (k - 2) * 0.48
        c.line(px, y + h - 16, px + 24 * math.cos(a),
               y + h - 16 + 24 * math.sin(a), 5, (72, 142, 94))
        c.ellipse(px + 26 * math.cos(a), y + h - 16 + 26 * math.sin(a),
                  7, 5, (88, 164, 104))

def _pro_lamp(c, x, y):
    c.ellipse(x, y, 40, 52, (238, 192, 106, 22))
    c.ellipse(x, y, 24, 34, (238, 192, 106, 34))
    c.rounded_rect(x - 11, y - 22, 22, 44, 7, (196, 158, 96))
    c.rounded_rect(x - 7, y - 17, 14, 34, 5, (254, 228, 166))
    c.rect(x - 14, y - 27, 28, 6, (110, 88, 58))
    c.rect(x - 14, y + 22, 28, 6, (110, 88, 58))

_PRO_BG_CACHE = {}

def _pro_background(scene_i):
    """Baked station: perspective ceiling beams, cream arched windows
    over a purple city, pillars with gold lamps, tiled lower wall."""
    if scene_i in _PRO_BG_CACHE:
        return _PRO_BG_CACHE[scene_i]
    c = _Canvas((16, 18, 40), (44, 58, 66))
    c.frame()
    for k in range(16):  # wall gradient
        c.rect(0, k * 80, 720, 82, (30 + k, 40 + k, 58 + k // 2))
    drift = 8 * math.sin(scene_i * 1.7)
    for i, ax in enumerate((-86, 118, 322, 526)):
        _pro_arch(c, ax + drift * (0.3 + i * 0.12), 78, 172, 612,
                  scene_i * 4 + i + 1)
    for i, px in enumerate((96, 300, 504, 692)):  # pillars + lamps
        c.rect(px + drift * 0.5, 60, 26, 660, (62, 84, 88))
        c.rect(px + drift * 0.5, 60, 6, 660, (84, 108, 110))
        _pro_lamp(c, px + 13 + drift * 0.5, 352)
    # Ceiling: diagonal beams converging, like the reference roof.
    c.polygon([(0, 0), (720, 0), (720, 66), (0, 128)], (20, 24, 48))
    for k in range(6):
        x0 = -80 + k * 150
        c.line(x0, 128, x0 + 210, 0, 10, (52, 66, 84))
    # Lower tiled wall + floor sheen at the bottom.
    c.polygon([(0, 1146), (720, 1026), (720, 1280), (0, 1280)],
              (54, 72, 78))
    for gx in range(-60, 820, 64):
        c.line(gx, 1280, gx + 170, 1020, 3, (44, 60, 68))
    for k in range(4):
        yy = 1108 + k * 46
        c.line(0, yy + 60, 720, yy - 60, 3, (44, 60, 68))
    # Small arched doorway glow, bottom centre-left.
    c.rect(238, 1186, 92, 94, (24, 28, 52))
    c.ellipse(284, 1186, 46, 46, (24, 28, 52))
    c.arc(284, 1186, 46, 46, math.pi, math.pi * 2, 6, _PRO_CREAM)
    for k in range(5):  # vignette
        a = 30 - k * 6
        c.rect(0, k * 24, 720, 24, (8, 10, 24, a))
        c.rect(0, 1280 - (k + 1) * 24, 720, 24, (8, 10, 24, a))
        c.rect(k * 16, 0, 16, 1280, (8, 10, 24, a))
        c.rect(720 - (k + 1) * 16, 0, 16, 1280, (8, 10, 24, a))
    bg = bytes(c.buf)
    if len(_PRO_BG_CACHE) > 4:
        _PRO_BG_CACHE.clear()
    _PRO_BG_CACHE[scene_i] = bg
    return bg

def _pro_escalator_base(c, t, cy, direction):
    """Individual 3D steps + teal tiled side panel + brass trim.
    Returns top_y(x): the step surface line people stand on."""
    slope = -0.60
    def top_y(x):
        return cy + slope * (x - 360)
    # Side panel under the steps.
    c.polygon([(-80, top_y(-80) + 66), (800, top_y(800) + 66),
               (800, top_y(800) + 196), (-80, top_y(-80) + 196)],
              (64, 92, 96))
    for gx in range(-60, 820, 54):
        c.line(gx, top_y(gx) + 74, gx - 18, top_y(gx) + 190, 4.5,
               (50, 72, 78))
    for dy in (112, 152):
        _night_band(c, top_y, dy, 4, (50, 72, 78))
    _night_band(c, top_y, 190, 6, (196, 158, 96))
    _night_band(c, top_y, 66, 26, (255, 255, 255, 14))
    _night_band(c, top_y, 164, 30, (0, 0, 0, 36))
    for gx in range(-40, 820, 108):
        c.ellipse(gx, top_y(gx) + 84, 3, 3, (196, 168, 110))
    _night_band(c, top_y, 62, 5, (30, 36, 50))
    # Moving individual steps: pale tread, darker riser, ink edge.
    off = (t * 42 * direction) % 46
    for gx in range(-140, 880, 46):
        x = gx + off
        y = top_y(x)
        c.polygon([(x, y), (x + 44, y - 26), (x + 62, y + 24),
                   (x + 18, y + 50)], (158, 164, 162))
        c.polygon([(x + 18, y + 50), (x + 62, y + 24), (x + 62, y + 46),
                   (x + 18, y + 72)], (104, 114, 118))
        c.line(x + 18, y + 50, x + 62, y + 24, 4, (70, 80, 86))
        c.line(x + 22, y + 34, x + 56, y + 14, 3.5, (130, 138, 136))
        c.line(x + 16, y + 18, x + 50, y - 2, 3.5, (140, 146, 144))
    return top_y

def _pro_rail(c, t, top_y, direction):
    """Front handrail drawn over the riders' legs, gold light dots
    travelling with the steps, like the reference."""
    _night_band(c, top_y, -64, 11, (28, 32, 46))
    _night_band(c, top_y, -52, 4, (150, 160, 158))
    _night_band(c, top_y, -26, 8, (28, 32, 46))
    for k in range(10):
        x = ((k * 96 + t * 42 * direction) % 920) - 100
        c.ellipse(x, top_y(x) - 40, 4.5, 4.5, _PRO_GOLD)
        c.ellipse(x, top_y(x) - 40, 9, 9, (238, 192, 106, 40))

def _pro_person(c, x, feet_y, s, outfit, hair, style, prop, t,
                main=False, tired=True, glasses=False, accent=None,
                facing=1):
    """Normal slim character, reference proportions: small round pale
    face, narrow jacket, separate trouser legs, tiny simple hands.
    Main faces the viewer three-quarter and lip-syncs; riders pass
    in profile with the weary look, hand on the rail or their prop."""
    amp = (_speech_amp(t) or 0.0) if main else 0.0
    bob = (2.0 * math.sin(t * 1.8) +
           (2.4 * amp * math.sin(t * 6.0) if main else 0)) * s
    hip_y = feet_y - 102 * s + bob
    shoulder_y = feet_y - 186 * s + bob
    head_cy = feet_y - 230 * s + bob
    head_r = 29 * s
    c.ellipse(x, feet_y + 7 * s, 40 * s, 8 * s, (12, 16, 30, 90))
    # Trouser legs: one a step forward in the travel direction.
    for leg, (dx, shade) in enumerate(((-13, 0), (15, 14))):
        fx = x + facing * dx * s
        col = (46 + shade, 48 + shade, 64 + shade)
        c.polygon([(x + facing * (dx - 9) * s, hip_y),
                   (x + facing * (dx + 9) * s, hip_y),
                   (fx + 8 * s, feet_y - 10 * s),
                   (fx - 8 * s, feet_y - 10 * s)], col)
        c.ellipse(fx + facing * 6 * s, feet_y - 5 * s, 15 * s, 6.5 * s,
                  _PRO_INK)
        c.ellipse(fx + facing * 8 * s, feet_y - 7 * s, 11 * s, 4.5 * s,
                  (58, 52, 58))
    # Far arm behind the torso, hand hanging small and simple.
    far_hx, far_hy = x - facing * 40 * s, hip_y - 6 * s
    c.line(x - facing * 24 * s, shoulder_y + 12 * s, far_hx, far_hy,
           15 * s, tuple(max(0, v - 26) for v in outfit))
    _pro_hand(c, far_hx, far_hy + 6 * s, s, facing=-facing)
    # Jacket: narrow waist, ink outline, side shading, shirt V.
    for grow, col in ((3.5 * s, _PRO_INK), (0, outfit)):
        c.polygon([(x - 27 * s - grow, hip_y + 16 * s),
                   (x - 24 * s - grow, shoulder_y),
                   (x + 24 * s + grow, shoulder_y),
                   (x + 27 * s + grow, hip_y + 16 * s)], col)
    c.polygon([(x + 8 * s, shoulder_y + 4 * s),
               (x + 24 * s, shoulder_y + 2 * s),
               (x + 27 * s, hip_y + 16 * s), (x + 12 * s, hip_y + 16 * s)],
              (0, 0, 0, 42))
    if accent:
        c.polygon([(x - 10 * s, shoulder_y + 3 * s),
                   (x + 10 * s, shoulder_y + 3 * s),
                   (x, shoulder_y + 40 * s)], accent)
    for k in range(3):
        c.ellipse(x + 3 * s, shoulder_y + (52 + k * 22) * s, 2.4 * s,
                  2.4 * s, _PRO_INK)
    c.line(x - 18 * s, hip_y - 8 * s, x - 6 * s, hip_y - 8 * s, 3 * s,
           _PRO_INK)
    # Near arm: sleeve to elbow, forearm to the small hand.
    pose, env = _gesture(t, amp) if main else ("rest", 0.0)
    if main and pose != "rest":
        hx = x + facing * (52 + 14 * env) * s
        hy = shoulder_y + (74 - 52 * env) * s
        lift = env
    elif prop:
        hx, hy, lift = x + facing * 44 * s, hip_y - 34 * s, 0.0
    else:  # gripping the handrail in front
        hx, hy, lift = x + facing * 46 * s, hip_y - 20 * s, 0.0
    ex = (x + facing * 24 * s + hx) / 2 + facing * 8 * s
    ey = (shoulder_y + 12 * s + hy) / 2 + 16 * s
    c.line(x + facing * 24 * s, shoulder_y + 12 * s, ex, ey, 17 * s,
           outfit)
    c.line(ex, ey, hx, hy, 12 * s, outfit)
    c.ellipse(ex, ey, 8 * s, 8 * s, outfit)
    if prop:
        _night_prop(c, prop, hx + facing * 12 * s, hy - 2 * s, 0.82 * s, t)
        _pro_hand(c, hx, hy + 4 * s, s, facing=facing, grip=True)
    else:
        _pro_hand(c, hx, hy + 4 * s, s, facing=facing,
                  grip=not main, lift=lift)
    # Neck + head.
    c.rect(x - 7 * s, head_cy + head_r - 8 * s, 14 * s, 18 * s, _PRO_FACE)
    if style in ("long", "hijab", "curly", "bob"):
        c.ellipse(x, head_cy - 3 * s, head_r + 7 * s, head_r + 10 * s, hair)
        drop = {"long": 74, "hijab": 68, "curly": 48, "bob": 38}[style]
        c.ellipse(x - (head_r + 1 * s), head_cy + drop * 0.4 * s,
                  11 * s, drop * 0.52 * s, hair)
        c.ellipse(x + (head_r + 1 * s), head_cy + drop * 0.4 * s,
                  11 * s, drop * 0.52 * s, hair)
        if style == "curly":
            for k in range(8):
                a = math.pi * (0.1 + k * 0.12)
                c.ellipse(x - (head_r + 3 * s) * math.cos(a),
                          head_cy - (head_r + 1 * s) * math.sin(a) + 8 * s,
                          10 * s, 10 * s, hair)
    c.ellipse(x, head_cy, head_r + 3 * s, head_r + 4.5 * s, _PRO_INK)
    c.ellipse(x, head_cy, head_r, head_r + 1.5 * s, _PRO_FACE)
    c.ellipse(x - head_r + 2 * s, head_cy + 4 * s, 5 * s, 7 * s, _PRO_FACE)
    for side in (-1, 1):
        c.ellipse(x + side * 19 * s, head_cy + 12 * s, 6.5 * s, 4.5 * s,
                  (238, 170, 152, 130))
    if style == "hijab":
        c.polygon([(x - head_r, head_cy - 6 * s),
                   (x - 18 * s, head_cy - head_r - 3 * s),
                   (x + 19 * s, head_cy - head_r - 3 * s),
                   (x + head_r, head_cy - 8 * s), (x + 22 * s, head_cy + 2 * s),
                   (x, head_cy - 17 * s), (x - 22 * s, head_cy + 2 * s)], hair)
    elif style == "cap":
        c.ellipse(x, head_cy - head_r + 10 * s, head_r + 1 * s, 17 * s, hair)
        c.ellipse(x + facing * (head_r + 10 * s), head_cy - head_r + 16 * s,
                  20 * s, 6 * s, hair)
    elif style in ("short", "slick", "grey", "beard", "bun", "long",
                   "bob", "curly"):
        c.polygon([(x - head_r, head_cy - 9 * s),
                   (x - 19 * s, head_cy - head_r - 2 * s),
                   (x + 13 * s, head_cy - head_r - 5 * s),
                   (x + head_r, head_cy - 16 * s),
                   (x + 25 * s, head_cy - 1 * s), (x + 6 * s, head_cy - 17 * s),
                   (x - 15 * s, head_cy - 16 * s),
                   (x - 26 * s, head_cy + 1 * s)], hair)
        if style == "bun":
            c.ellipse(x, head_cy - head_r - 6 * s, 14 * s, 12 * s, hair)
        if style == "beard":
            c.ellipse(x, head_cy + 24 * s, 24 * s, 17 * s, hair)
            c.ellipse(x, head_cy + 15 * s, 19 * s, 13 * s, _PRO_FACE)
    if glasses:
        for side in (-1, 1):
            c.arc(x + side * 12 * s, head_cy + 2 * s, 10 * s, 9 * s,
                  0, math.pi * 2, 3 * s, _PRO_INK)
        c.line(x - 3 * s, head_cy, x + 3 * s, head_cy, 3 * s, _PRO_INK)
    blink = main and (t % 3.7) > 3.52
    for side in (-1, 1):
        ex = x + side * 12 * s + (facing * 3 * s if not main else 0)
        if tired or blink:
            c.arc(ex, head_cy + 2 * s, 5.5 * s, 4.5 * s, math.pi * 1.08,
                  math.pi * 1.92, 3.4 * s, _PRO_INK)
        else:
            c.ellipse(ex, head_cy + 2 * s, 3.2 * s, 4.6 * s, _PRO_INK)
            c.ellipse(ex + 1.2 * s, head_cy, 1.2 * s, 1.6 * s,
                      (255, 255, 255))
        brow = (5 if tired else 0) * s
        c.line(ex - 6.5 * s, head_cy - 11 * s + brow,
               ex + 6.5 * s, head_cy - 12.5 * s, 3.4 * s, _PRO_INK)
    c.line(x + facing * 2 * s, head_cy + 6 * s, x, head_cy + 13 * s,
           2.6 * s, (206, 164, 140))
    if main:
        open_h = 1.6 + 4.6 * amp
        c.ellipse(x, head_cy + 19 * s, (4.5 + 2 * amp) * s, open_h * s,
                  (122, 58, 58))
        if amp > 0.3:
            c.ellipse(x, head_cy + (19 + open_h * 0.4) * s, 3.6 * s,
                      2.4 * s, (216, 120, 120))
    elif tired:
        c.arc(x, head_cy + 25 * s, 6.5 * s, 5 * s, math.pi * 1.15,
              math.pi * 1.85, 3.4 * s, _PRO_INK)
    else:
        c.arc(x, head_cy + 14 * s, 7 * s, 6 * s, math.pi * 0.15,
              math.pi * 0.85, 3.4 * s, _PRO_INK)
    return head_cy

def _draw_night_scene_pro(c, t, kind, scene_i):
    """Professional reference-style frame: perspective station, two
    diagonal escalators with individual steps, normal slim people
    with small simple hands passing each other, chosen character
    front-centre awake and lip-syncing to the Egyptian voice."""
    c.buf[:] = _pro_background(scene_i)
    back_y = _pro_escalator_base(c, t, 706, 1)
    for k in range(3):
        x = ((k * 330 + scene_i * 150 + t * 34) % 1020) - 150
        outfit, hair, style, prop = _NIGHT_RIDERS[
            (scene_i + k) % len(_NIGHT_RIDERS)]
        _pro_person(c, x, back_y(x) - 2, 0.80, outfit, hair, style,
                    prop, t + k, tired=True, facing=1)
    _pro_rail(c, t, back_y, 1)
    front_y = _pro_escalator_base(c, t, 992, -1)
    for k in range(2):
        x = 880 - ((k * 470 + scene_i * 230 + t * 27) % 1020)
        outfit, hair, style, prop = _NIGHT_RIDERS[
            (scene_i + k + 3) % len(_NIGHT_RIDERS)]
        _pro_person(c, x, front_y(x) - 2, 0.96, outfit, hair, style,
                    prop, t + k * 2, tired=True, facing=-1)
    ch = _char()
    main_x = 322 + 22 * math.sin(t * 0.5 + scene_i)
    _pro_person(c, main_x, front_y(main_x) + 54, 1.22, ch["outfit"],
                ch["hair"], ch["style"], _NIGHT_KIND_PROP.get(kind), t,
                main=True, tired=False, glasses=bool(ch.get("glasses")),
                accent=ch.get("accent"), facing=1)
    _pro_rail(c, t, front_y, -1)
    # Foreground escalator edge, bottom-left, for depth.
    fg_y = lambda x: 1296 - 0.60 * x
    c.polygon([(-40, fg_y(-40)), (430, fg_y(430)), (430, fg_y(430) + 90),
               (-40, fg_y(-40) + 90)], (44, 64, 70))
    _night_band(c, fg_y, -34, 12, (22, 26, 40))
    _night_band(c, fg_y, -20, 4, (196, 158, 96))
    for k in range(5):
        x = 30 + k * 92
        c.ellipse(x, fg_y(x) - 8, 4, 4, _PRO_GOLD)
    for k in range(20):  # sparse gold dust
        dx = (k * 101 + scene_i * 61 + t * (5 + k % 5)) % 740 - 10
        dy = (k * 157 + scene_i * 83) % 1160 + 50 + 12 * math.sin(t + k)
        c.ellipse(dx, dy, 2.0, 2.0, (244, 210, 140, 80))

def make_generated_scene(dest, kind, duration, work, scene_i, seed=0):
    """Render one original animated scene: lip-sync from the real voice
    envelope, topic backdrop, and a slow cinematic camera drift/push."""
    global _SPEECH
    _SPEECH = _voice_envelope(work, scene_i, duration)
    frames = max(30, int(math.ceil(duration * 30)))  # 30fps smooth motion
    label = None  # night style: Arabic line sits at the top

    def encode(with_text):
        # Camera: gentle push-in + lateral drift over the oversampled
        # stage (crop window shrinks/moves; every frame is unique).
        # Every generated scene gets its own camera move + grade, so a
        # multi-scene video never looks like one frozen scene repeated.
        drift = (30, -26, 18, -34, 24, -18)[scene_i % 6]
        zoom = (0.045, 0.07, 0.03, 0.06, 0.05, 0.08)[scene_i % 6]
        grade = ("eq=saturation=0.96:contrast=1.04",
                 "eq=saturation=1.02:contrast=1.05:brightness=0.008",
                 "colorbalance=rs=0.04:gs=0.01:bs=-0.04,eq=saturation=0.98",
                 "colorbalance=rs=-0.02:bs=0.05,eq=saturation=1.0",
                 "eq=saturation=0.94:contrast=1.06",
                 "colorbalance=rs=0.05:bs=-0.05,eq=saturation=0.99")[scene_i % 6]
        vf = (f"scale=864:1536:flags=lanczos,"
              f"crop=792:1408:x='36+{drift}*sin(t*0.55+{scene_i})'"
              f":y='64-34*t/{duration:.3f}',"
              f"zoompan=z='1+{zoom}*on/{frames}':d=1"
              f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
              f":s=720x1280:fps=30,{grade}")
        if with_text and label:
            text_path = f"{work}/generated-label-{scene_i}.txt"
            open(text_path, "w", encoding="utf-8").write(label[0])
            vf += (f",drawtext=font='Noto Sans Arabic':textfile={text_path}"
                   f":fontsize={label[3]}:fontcolor=0x123B3C"
                   f":x={label[1]}-text_w/2:y={label[2]}-text_h/2")
        vf += ",format=yuv420p"
        proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo",
             "-pix_fmt", "rgb24", "-s", "960x1706", "-r", "30", "-i", "-",
             "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "18", "-an", dest],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        canvas = _Canvas((24, 30, 56), (46, 60, 70))
        try:
            for f in range(frames):
                t = f / 30.0
                canvas.frame()
                # Khaled 2026-12-29: every AZVIRA video in the night
                # escalator cartoon style of his reference clip.
                # Khaled 2026-12-29 v2: professional style, normal
                # character, small simple reference hand.
                _draw_night_scene_pro(canvas, t, kind, scene_i)
                # Soft light sweep + vignette-ish edge shading.
                sweep = (t * 260 + scene_i * 180) % 1100 - 190
                canvas.polygon([(sweep, 0), (sweep + 130, 0),
                                (sweep - 60, 1280), (sweep - 190, 1280)],
                               (255, 255, 255, 16))
                proc.stdin.write(canvas.buf)
            proc.stdin.close()
        except BrokenPipeError:
            pass
        err = proc.stderr.read().decode("utf-8", "replace")
        if proc.wait() != 0:
            raise RuntimeError(f"generated scene ffmpeg failed: {err[:300]}")
        return dest

    try:
        encode(with_text=True)
    except Exception as e:
        print(f"generated scene label failed ({e}); retrying without sign text")
        encode(with_text=False)
    width, height, seconds = _probe_video(dest)
    if (width, height) != (720, 1280) or seconds < duration - 0.2:
        raise RuntimeError(f"generated scene unusable {width}x{height} {seconds:.2f}s")
    print(f"scene {scene_i+1}: generated-local {kind} scene "
          f"{seconds:.2f}s (original drawn animation, not real footage)")
    return dest, {"scene": scene_i + 1, "kind": "generated-local",
                  "provider": "zafi-local",
                  "detail": f"مشهد رسومي أصلي متحرك ({kind}) رسمه أزفيرا محليًا، "
                            "مش لقطة حقيقية ومش شخص حقيقي",
                  "attribution": "مشهد رسومي أصلي من أزفيرا (رسم محلي متحرك)",
                  "license": "original", "url": None}

def _humanize_tts_text(text):
    """Punctuation-only breathing pauses for the voice track. Words are
    untouched, so speech still matches the burned subtitles exactly;
    commas just tell the neural voice where a human would breathe."""
    words = text.split()
    if len(words) <= 7:
        return text
    out, since_pause = [], 0
    joiners = {"و", "بس", "عشان", "يعني", "وكمان", "وبعدين", "لكن", "أو"}
    for i, w in enumerate(words):
        out.append(w)
        since_pause += 1
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if (since_pause >= 6 and nxt in joiners
                and not w.endswith(("،", ".", "؟", "!", ":"))):
            out[-1] = w + "،"
            since_pause = 0
    return " ".join(out)

def _voice_segments(text):
    """Human-voice skill: speak sentence by sentence, never one flat
    robot pass. Words stay exact; only prosody and pauses change."""
    parts = re.split(r'(?<=[.!؟?؛])\s+', str(text or '').strip())
    segs = []
    for part in parts:
        words = part.split()
        if len(words) <= 11:
            if part: segs.append(part)
            continue
        buf = []
        for w in words:
            buf.append(w)
            if len(buf) >= 7 and w.endswith(('،', ':', '؛')):
                segs.append(' '.join(buf)); buf = []
        if buf: segs.append(' '.join(buf))
    return segs or [str(text or '')]

def _open_voice_endpoint(text, out, voice):
    """Optional self-hosted open-source human voice (e.g. Habibi-TTS
    EGY Apache-2.0 checkpoint or Chatterbox MIT) run by the user.
    No key is invented and nothing is sent unless the owner explicitly
    configures AZVIRA_HUMAN_VOICE_URL in the render environment."""
    url = os.environ.get('AZVIRA_HUMAN_VOICE_URL', '').strip()
    if not url:
        return False
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != 'https' and parsed.hostname not in ('localhost', '127.0.0.1'):
        raise RuntimeError('human voice endpoint must be https or localhost')
    locale = '-'.join(voice.split('-')[:2])
    body = json.dumps({'text': text, 'voice': voice, 'dialect': locale,
                       'language': locale}, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=body, method='POST',
        headers={'Content-Type': 'application/json', 'Accept': 'audio/*'})
    token = os.environ.get('AZVIRA_HUMAN_VOICE_TOKEN', '').strip()
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read(30_000_000)
    if len(data) < 2000:
        raise RuntimeError('human voice endpoint returned no audio')
    open(out, 'wb').write(data)
    return True

async def _tts_segment(text, out, voice, scene_i, seg_i):
    import edge_tts
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    kwargs = {"proxy": proxy} if proxy else {}
    drift = (-1, 0, 1, 0)[(scene_i + seg_i) % 4]
    tail = text.strip()
    # Emotion-aware human prosody: tone follows meaning, words untouched.
    # v4 Muse-matched: natural pace (-5%), near-neutral pitch, no volume
    # push; emotion is a small colour around that calm centre, the way a
    # person speaking quietly to one listener actually sounds.
    if tail.endswith(("؟", "?")):
        kwargs.update(rate=f"{-5 + drift:+d}%", pitch="+1Hz", volume="+0%")
    elif tail.endswith("!") or any(w in text for w in ("مبروك", "رائع", "جميل", "ممتاز", "يلا")):
        kwargs.update(rate=f"{-3 + drift:+d}%", pitch="+1Hz", volume="+2%")
    elif any(w in text for w in ("حزين", "للأسف", "مشكلة", "خسارة", "تعب")):
        kwargs.update(rate=f"{-8 + drift:+d}%", pitch="-3Hz", volume="-2%")
    elif any(w in text for w in ("بسرعة", "دلوقتي", "حالا", "مهم", "انتبه")):
        kwargs.update(rate=f"{-4 + drift:+d}%", pitch="+0Hz", volume="+2%")
    elif seg_i == 0:
        kwargs.update(rate=f"{-6 + drift:+d}%", pitch="-1Hz", volume="+0%")
    else:
        kwargs.update(rate=f"{-5 + drift:+d}%", pitch=f"{-1 + drift:+d}Hz", volume="+0%")
    kwargs["boundary"] = "WordBoundary"
    timings = []
    with open(out, "wb") as fh:
        async for chunk in edge_tts.Communicate(
                _humanize_tts_text(text), voice, **kwargs).stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                timings.append({"text": chunk.get("text", ""),
                    "offset": chunk.get("offset", 0) / 1e7,
                    "duration": chunk.get("duration", 0) / 1e7})
    return timings

async def tts_one(text, out, voice, scene_i=0):
    # 1) Owner-configured open-source human voice, exact dialect.
    try:
        if _open_voice_endpoint(text, out, voice):
            print(f"voice scene {scene_i+1}: open-source endpoint {voice}")
            return
    except Exception as e:
        print(f"open voice endpoint failed, exact-dialect fallback: {e}")
    # 2) Exact-locale neural voice, sentence prosody + natural pauses.
    segs = _voice_segments(text)
    if len(segs) == 1:
        timings = await _tts_segment(segs[0], out, voice, scene_i, 0)
    else:
        work = out + '.segments'; os.makedirs(work, exist_ok=True)
        wavs, timings, offset = [], [], 0.0
        for i, seg in enumerate(segs):
            raw = f"{work}/seg{i}.mp3"; wav = f"{work}/seg{i}.wav"
            seg_timings = await _tts_segment(seg, raw, voice, scene_i, i)
            # v4: trim each segment's own edge silence first, then add ONE
            # human breath (Muse reference pause = 0.41s). v3 stacked pad
            # on top of TTS silence and left 1.5s holes between sentences.
            pause = 0.42 if seg.strip().endswith(('؟', '?')) else 0.38 if seg.strip().endswith('!') else 0.34
            if i == len(segs) - 1: pause = 0.04
            trim = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.04,"
                    "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.04,areverse")
            run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af",
                 f"{trim},apad=pad_dur={pause}", "-ar", "48000",
                 "-c:a", "pcm_s16le", wav])
            for t in seg_timings:
                timings.append({**t, "offset": t["offset"] + offset})
            offset += dur(wav); wavs.append(wav)
        listing = f"{work}/list.txt"
        open(listing, 'w').write(''.join(f"file '{w}'\n" for w in wavs))
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0",
             "-i", listing, "-c:a", "libmp3lame", "-b:a", "192k", out])
    if timings:
        timing_path = out.rsplit(".", 1)[0] + ".words.json"
        open(timing_path, "w", encoding="utf-8").write(
            json.dumps(timings, ensure_ascii=False))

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
            # Exact dialect: retry the chosen voice, then only the other
            # voice of the SAME locale — never silently switch dialect.
            locale = "-".join(voice_name.split("-")[:2])
            same_locale = [v for v in _LOCALE_VOICES.get(locale, [])
                           if v != voice_name]
            voices = (voice_name, voice_name, *same_locale)
        elif voice_mode == "female":
            voices = ("ar-EG-SalmaNeural", "ar-EG-SalmaNeural", "ar-EG-ShakirNeural")
        else:
            # Retry the same voice first: one transient TTS failure must
            # not flip the narrator gender mid-video.
            voices = ("ar-EG-ShakirNeural", "ar-EG-ShakirNeural", "ar-EG-SalmaNeural")
        for voice in voices:
            try:
                asyncio.run(tts_one(text, raw, voice, i))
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
            pad = sum(math.sin(2 * math.pi * f * tt) + 0.35 * math.sin(4 * math.pi * f * tt) + 0.22 * math.sin(2 * math.pi * f * 1.003 * tt + 0.6)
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
        # Warm bass line + soft kick/hat so the bed feels produced,
        # still 100% synthesized locally (no samples, no license).
        root = freqs[0]
        for beat in range(8):
            bs = int((ci * bar + beat * 0.5) * sr)
            bf = root * (1 if beat % 4 in (0, 3) else 1.5)
            for j in range(int(0.42 * sr)):
                if bs + j >= len(cycle):
                    break
                pt = j / sr
                cycle[bs + j] += 0.11 * math.exp(-pt * 5.5) * math.sin(
                    2 * math.pi * bf * pt)
            if beat % 2 == 0:  # soft kick
                for j in range(int(0.16 * sr)):
                    if bs + j >= len(cycle):
                        break
                    pt = j / sr
                    cycle[bs + j] += 0.16 * math.exp(-pt * 22) * math.sin(
                        2 * math.pi * (110 - 320 * pt) * pt)
            else:  # brushed hat (deterministic pseudo-noise)
                seed_n = ci * 7919 + beat * 104729
                for j in range(int(0.07 * sr)):
                    if bs + j >= len(cycle):
                        break
                    seed_n = (seed_n * 1103515245 + 12345) % (2 ** 31)
                    cycle[bs + j] += 0.028 * math.exp(-j / sr * 60) * (
                        seed_n / 2 ** 30 - 1)
    n = int(total * sr)
    x = [cycle[i % len(cycle)] * min(i / sr / 1.5, 1) *
         min(max(total - i / sr, 0) / 2.5, 1) for i in range(n)]
    write_wav(f"{work}/music.wav", x)

def fmt_ass(s):
    cs = int(round(s * 100)); h, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"

def make_subs(title, texts, starts, voice_durs, work, total=0):
    head = ("[Script Info]\nTitle: AZVIRA\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n"
            "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Noto Sans Arabic,54,&H0040C8F0,&H00FFFFFF,&H00141A2E,&H60000000,-1,0,0,0,100,100,0,0,1,3,1,8,44,44,150,1\n"
            "Style: Title,Noto Sans Arabic,60,&H0040C8F0,&H0040C8F0,&H00141A2E,&H60000000,-1,0,0,0,100,100,0,0,1,3,1,8,40,40,58,1\n"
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
        span = max(0.4, voice_durs[i])
        exact = None
        try:
            exact = json.load(open(f"{work}/voice-{i}.words.json",
                                   encoding="utf-8"))
            if len(exact) < max(1, len(words) // 2):
                exact = None
        except Exception:
            exact = None
        if exact:
            first = exact[0]["offset"]
            last_end = exact[-1]["offset"] + exact[-1]["duration"]
            scale = span / max(0.1, last_end - first)
            def word_time(k):
                e = exact[min(k, len(exact) - 1)]
                return (start + (e["offset"] - first) * scale,
                        max(0.08, e["duration"] * scale))
            wi = 0
            for chunk in chunks:
                a = word_time(wi)[0]
                b = word_time(wi + len(chunk) - 1)[0] + word_time(wi + len(chunk) - 1)[1]
                karaoke = "".join(
                    f"{{\\kf{max(4, round(word_time(wi + j)[1] * 100))}}}{w} "
                    for j, w in enumerate(chunk)).strip()
                lines.append(f"Dialogue: 0,{fmt_ass(a)},{fmt_ass(b)},Default,,0,0,0,,"
                             f"{{\\fad(90,90)\\fscx106\\fscy106\\t(0,140,\\fscx100\\fscy100)}}{karaoke}\n")
                wi += len(chunk)
            continue
        weight = lambda w: max(2.0, len(w) * 1.0 + (2.5 if w.endswith(
            ("،", ".", "؟", "!", ":")) else 0.0))
        total_w = max(1.0, sum(weight(w) for w in words)); done_w = 0.0
        for chunk in chunks:
            a = start + span * done_w / total_w
            done_w += sum(weight(w) for w in chunk)
            b = start + span * done_w / total_w - 0.02
            # Word-by-word karaoke sweep synced to the spoken line:
            # each word lights up as it is said (duration ~ word length).
            weights = [max(2, len(w)) for w in chunk]
            chunk_cs = max(10, int((b - a) * 100))
            karaoke = "".join(
                f"{{\\kf{max(4, round(chunk_cs * wt / sum(weights)))}}}{w} "
                for w, wt in zip(chunk, weights)).strip()
            lines.append(f"Dialogue: 0,{fmt_ass(a)},{fmt_ass(b)},Default,,0,0,0,,"
                         f"{{\\fad(90,90)\\fscx106\\fscy106\\t(0,140,\\fscx100\\fscy100)}}{karaoke}\n")
    if total > 6:
        # End card only in the final beat, never over the last subtitle.
        last_sub_end = (starts[-1] + 0.3 + voice_durs[-1] + 0.2) if starts else 0
        end_start = max(total - 1.3, last_sub_end + 0.05)
        if end_start < total - 0.4:
            lines.append(f"Dialogue: 1,{fmt_ass(end_start)},{fmt_ass(total-0.1)},End,,0,0,0,,"
                         f"{{\\fad(250,250)}}AZVIRA | أزفيرا\\Nتابعنا للمزيد\n")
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
    req = urllib.request.Request(url, headers={"User-Agent": "AZVIRA-Renderer"})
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
    title = (pkg.get("title") or pkg.get("idea") or "AZVIRA | أزفيرا").strip()[:60]
    scenes = [s for s in (pkg.get("scenes") or [])
              if str(s.get("text") or s.get("script") or "").strip()][:60]
    raw_texts = [str(s.get("text") or s.get("script") or "").strip() for s in scenes]
    if len(raw_texts) < 1:
        raise SystemExit("package needs at least 1 scene text")
    # Spoken words == burned subtitles, exactly: egyptianize ONCE here and
    # feed the same strings to TTS and to the subtitle writer.
    # Exact dialect: only Egyptian packages get Egyptianized wording;
    # a Saudi/Moroccan/etc. script stays exactly as written for its voice.
    dialect = str(pkg.get("dialect") or "")
    voice_locale = "-".join(str(pkg.get("voiceName") or "").split("-")[:2])
    if dialect in ("", "ar-EG") and voice_locale in ("", "ar-EG"):
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from egyptian import egyptianize
            texts = [egyptianize(t) for t in raw_texts]
        except Exception:
            texts = raw_texts
    else:
        texts = raw_texts
    print("dialect", dialect or voice_locale or "ar-EG",
          "renderService", pkg.get("renderService") or "github-actions-free")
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
        scenes, texts = expanded_scenes[:60], expanded_texts[:60]
    n = len(texts)
    voice_mode = pkg.get("voiceMode") or "auto"
    user_audio = os.environ.get("NEXORA_USER_VOICE") or pkg.get("userVoicePath")
    if voice_mode == "own" and not user_audio and pkg.get("userVoiceUrl"):
        user_audio = f"{work}/user-voice.ogg"
        req = urllib.request.Request(pkg["userVoiceUrl"],
                                     headers={"User-Agent": "AZVIRA-Renderer"})
        with urllib.request.urlopen(req, timeout=120) as r, open(user_audio, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        print("user voice downloaded", os.path.getsize(user_audio), "bytes")
    scene_mode = pkg.get("sceneMode") or "animated"
    global _CHARACTER_ID
    _CHARACTER_ID = pkg.get("characterId") if pkg.get("characterId") in CHARACTERS else "layla"
    print("character", _CHARACTER_ID)
    if scene_mode not in ("animated", "real", "ai"):
        scene_mode = "animated"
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
    used_licensed = set()
    source_records = []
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
            source_records.append(
                {"scene": i + 1, "kind": "generated-ai", "provider": "ai-image",
                 "detail": "مشهد مولّد بالذكاء الاصطناعي ومتحرك، مش لقطة حقيقية",
                 "attribution": "مشهد مولّد بالذكاء الاصطناعي",
                 "license": "generated", "url": None})
            continue
        if scene_mode == "animated":
            # Khaled's standing order: original professional animation
            # for every video, drawn locally with lip-sync acting.
            sc = scenes[i] if i < len(scenes) else {}
            kind = generated_scene_kind(pkg.get("idea") or title, texts[i], sc)
            clip, record = make_generated_scene(
                f"{work}/generated-scene{i}.mp4", kind, scene_durs[i],
                work, i, seed + i)
            source_records.append(record)
            inputs += ["-stream_loop", "-1", "-ss", "0",
                       "-t", f"{scene_durs[i]:.3f}", "-i", clip]
            fc.append(f"[{i}:v]fps=30,scale=720:1280:flags=lanczos,"
                      "eq=saturation=1.0:contrast=1.04:brightness=0.005,"
                      "curves=all='0/0 0.25/0.24 0.75/0.77 1/1',"
                      "unsharp=5:5:0.5:5:5:0.0,noise=alls=2:allf=t,"
                      "vignette=PI/5,setsar=1,format=yuv420p"
                      f"[v{i}]")
            continue
        # REAL Pexels moving footage first, semantically matched.
        # Search B-roll by the scene/idea plan when an API key exists;
        # otherwise use only curated clips that pass the same scoring.
        # Fallback chain (additive): no Pexels/library match -> broader
        # documented licensed search -> original local animated scene.
        # Random filler is still refused at every step; the old
        # BrollNoMatch refusal returns only when the generated fallback
        # is disabled with ZAFI_GENERATED_FALLBACK=0.
        sc = scenes[i] if i < len(scenes) else {}
        plan = broll_plan_for(sc, pkg.get("idea") or title, texts[i])
        clip = f"{work}/pexels-scene{i}.mp4"
        ss, cx = 1.0, 0.5
        got = None
        record = None
        if plan.get("specific"):
            try:
                found = pexels_search_clip(plan, clip, seed + i, used_vids,
                                           scene_durs[i])
                if found:
                    clip, vid, ss = found
                    used_vids.add(vid)
                    got = clip
                    record = {"scene": i + 1, "kind": "real-pexels",
                              "provider": "pexels-search",
                              "detail": f"لقطة Pexels حقيقية مطابقة ({vid})",
                              "attribution": "Pexels (pexels.com/license)",
                              "license": "Pexels License",
                              "url": f"https://www.pexels.com/video/{vid}/"}
            except BrollNoMatch as e:
                print(f"pexels search no match ({e}); curated matched library")
            except Exception as e:
                print(f"pexels search failed ({e}); curated matched library")
            if not got:
                ranked = []
                for cand in PEXELS_CLIPS:
                    verdict = score_broll_candidate(cand[1], plan)
                    if verdict["accepted"]:
                        ranked.append((verdict["score"] - (25 if cand[0] in used_vids else 0), cand))
                if ranked:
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
                            record = {"scene": i + 1, "kind": "real-pexels",
                                      "provider": "pexels-library",
                                      "detail": f"لقطة Pexels حقيقية من المكتبة المنتقاة ({vid})",
                                      "attribution": "Pexels (pexels.com/license)",
                                      "license": "Pexels License",
                                      "url": f"https://www.pexels.com/video/{vid}/"}
                            break
                        except Exception as e:
                            last = e
                    if not got:
                        print(f"matched Pexels library unavailable ({last}); "
                              "widening to licensed sources")
                else:
                    print(f"no curated Pexels clip matches '{plan.get('query')}'; "
                          "refusing random scenes, widening to licensed sources")
        else:
            print("no specific B-roll concept matches the idea; "
                  "refusing random scenes, using fallback chain")
        if not got:
            licensed = licensed_search_clip(
                plan, f"{work}/licensed-scene{i}.mp4", work, i,
                used_licensed, scene_durs[i])
            if licensed:
                clip, record = licensed
                ss, cx = 0.0, 0.5
                got = clip
        if not got:
            if _env_off("ZAFI_GENERATED_FALLBACK"):
                raise BrollNoMatch(
                    "quality gate: no matched B-roll in Pexels/library/"
                    "licensed sources and generated fallback is disabled; "
                    "refusing random scenes")
            kind = generated_scene_kind(pkg.get("idea") or title, texts[i], sc)
            clip, record = make_generated_scene(
                f"{work}/generated-scene{i}.mp4", kind, scene_durs[i],
                work, i, seed + i)
            ss, cx = 0.0, 0.5
            got = clip
        source_records.append(record)
        inputs += ["-stream_loop", "-1", "-ss", str(ss), "-t", f"{scene_durs[i]:.3f}", "-i", clip]
        # NO zoompan on real footage: zoompan repeats every input frame
        # and freezes the motion into an animated still (the old bug).
        # Play the clip at natural speed, center-crop to 9:16.
        fc.append(f"[{i}:v]fps=30,crop='min(iw,ih*9/16)':'min(ih,iw*16/9)':"
                  f"'(iw-min(iw,ih*9/16))*{cx}':'(ih-min(ih,iw*16/9))/2',"
                  f"scale=720:1280:flags=lanczos,{grade},setsar=1,format=yuv420p[v{i}]")
    transitions = ["fade", "smoothleft", "circleopen", "smoothright",
                   "wipeleft", "fade", "slideright", "circleclose"]
    prev, offset = "v0", 0.0
    for i in range(1, n):
        offset += scene_durs[i - 1] - XFADE
        label = "vx" if i == n - 1 else f"x{i}"
        fc.append(f"[{prev}][v{i}]xfade=transition={transitions[(i-1) % len(transitions)]}:duration={XFADE}:"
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
    fc.append(f"[{2*n}:a]atrim=0:{total:.3f},extrastereo=m=1.7,volume=0.34[music_raw]")
    fc.append("[music_raw][voice_key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[music]")
    whoosh_labels = []
    for i in range(n - 1):
        delay = max(0, int((starts[i + 1] + 0.1) * 1000))
        fc.append(f"[{2*n+1+i}:a]aresample=48000,adelay={delay}|{delay},volume=0.16[wh{i}]")
        whoosh_labels.append(f"[wh{i}]")
    mix_inputs = "[voice_mix][music]" + "".join(whoosh_labels)
    fc.append(mix_inputs + f"amix=inputs={2 + len(whoosh_labels)}:normalize=0,"
              "aecho=0.8:0.22:16:0.10,loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.25,"
              f"afade=t=out:st={max(0, total-0.7):.3f}:d=0.7,aresample=48000[aout]")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    # Telegram bots reject very large videos: balance bitrate by duration
    # so a practical 180-second render stays deliverable (~45MB target)
    # instead of rendering beautifully and then failing to send.
    maxrate_mbps = max(1.2, min(6.0, 45 * 8 / max(total, 1)))
    crf = "19" if total <= 60 else "21" if total <= 120 else "22"
    print(f"encoding balance: total={total:.1f}s crf={crf} maxrate={maxrate_mbps:.2f}Mbps")
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(fc),
         "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", crf,
         "-maxrate", f"{maxrate_mbps:.2f}M", "-bufsize", f"{maxrate_mbps * 2:.2f}M",
         "-profile:v", "high", "-level", "4.1",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
         "-metadata", f"title={title} — AZVIRA",
         "-metadata", "comment=" + (
             "Real video clips: Pexels (pexels.com/license). Music generated locally."
             if aggregate_source_kind(source_records) == "real-pexels" else
             f"Scene source: {aggregate_source_kind(source_records)} "
             "(see source.json sidecar). Music generated locally."),
         out])
    quality_gate(out, total, starts)
    write_source_sidecar(work, out, source_records)
    print("DONE", out, round(total, 2), "s", os.path.getsize(out), "bytes")

def render_character_sheet(dest):
    """Contact sheet of all 10 characters (5x2), names burned by ffmpeg."""
    global _CHARACTER_ID, _SPEECH
    _SPEECH = []
    frames = []
    for cid in CHARACTERS:
        _CHARACTER_ID = cid
        canvas = _Canvas((186, 228, 246), (250, 240, 222))
        canvas.frame()
        _draw_sky(canvas, 1.2, ground_y=1080, ground=(214, 196, 160))
        _draw_character(canvas, 4.2)   # explain gesture, hands natural
        frames.append(bytes(canvas.buf))
    w, h = 960, 1706
    vf = "scale=432:768,tile=5x2:nb_frames=10:padding=12:margin=12:color=white"
    proc = subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo",
        "-pix_fmt","rgb24","-s",f"{w}x{h}","-r","1","-i","-","-vf",vf,
        "-frames:v","1",dest], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    for f in frames: proc.stdin.write(f)
    proc.stdin.close(); err = proc.stderr.read().decode("utf-8","replace")
    if proc.wait() != 0: raise RuntimeError(err[:300])
    return dest


if __name__ == "__main__":
    try:
        if len(sys.argv) > 2 and sys.argv[1] == "--character-sheet":
            print(render_character_sheet(sys.argv[2]))
        else:
            main()
    except BrollNoMatch as e:
        print("BROLL_NO_MATCH:", e, flush=True)
        work = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nexora-render"
        os.makedirs(work, exist_ok=True)
        open(f"{work}/broll-no-match.txt", "w", encoding="utf-8").write(str(e))
        raise SystemExit(3)
