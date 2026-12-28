#!/usr/bin/env python3
"""NEXORA real Telegram call bridge (separate-number user accounts, per user).

The Cloudflare Worker cannot log in to MTProto or place voice calls itself,
so this bridge polls it with the setup/bridge code and:
  * performs the phone -> login-code sign-in each user drives from the
    secure login page (their own second number, from their workspace),
  * stores each session string back on the server AES-GCM encrypted
    (never printed, never in chat), so a restart resumes logged in,
  * dials real 1-to-1 Telegram voice calls for queued reminder/finished
    jobs from that user's second number, speaking via a voice note first.

Setup (free):
  pip install telethon pytgcalls
  NEXORA_SETUP_CODE=<setup or bridge code> python3 scripts/telegram-call-bridge.py
"""
import asyncio
import json
import os
import sys
import time
import urllib.request

ORIGIN = os.environ.get("NEXORA_ORIGIN", "https://zafi.khaledhany2510.workers.dev")
CODE = os.environ.get("NEXORA_SETUP_CODE", "")
# Voice-call MEDIA is UDP (WebRTC). On hosts where outbound UDP is blocked
# (this VM: sendto -> PermissionError) the call rings and can be answered
# but stays on "connecting" forever with no audio. So the always-on local
# instance runs NO_CALLS (logins only) and real calls run ONESHOT on a
# host with UDP egress (free GitHub Actions, call-bridge.yml), dispatched
# by the Worker whenever a call job is queued.
NO_CALLS = os.environ.get("NEXORA_BRIDGE_NO_CALLS") == "1"
ONESHOT = os.environ.get("NEXORA_CALL_ONESHOT") == "1"
ONESHOT_WAIT = int(os.environ.get("NEXORA_ONESHOT_WAIT_SEC", "300"))


def udp_selftest():
    """True when outbound UDP actually leaves this host (STUN binding)."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(5)
    try:
        s.sendto(bytes.fromhex("0001000800000000000000000000000000000000"),
                 ("stun.l.google.com", 19302))
        s.recvfrom(2048)
        return True
    except Exception as e:
        print("udp selftest failed:", type(e).__name__, e, flush=True)
        return False
    finally:
        s.close()


def mtproto_proxy():
    """Direct TCP is blocked on this host; route MTProto through the
    environment's HTTP CONNECT egress proxy when one is configured.
    Credentials come from the environment and are never printed."""
    from urllib.parse import urlparse, unquote
    raw = (os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
           or os.environ.get("all_proxy") or os.environ.get("ALL_PROXY") or "")
    if not raw:
        return None
    u = urlparse(raw)
    if not u.hostname:
        return None
    scheme = "socks5" if u.scheme.startswith("socks") else "http"
    return (scheme, u.hostname, u.port or 3128, True,
            unquote(u.username) if u.username else None,
            unquote(u.password) if u.password else None)


def bridge_post(payload):
    last = None
    for _ in range(6):
        try:
            req = urllib.request.Request(
                ORIGIN + "/api/connect/telegram-call/bridge",
                data=json.dumps({**payload, "code": CODE}).encode(),
                headers={"Content-Type": "application/json",
                         "User-Agent": "NEXORA-Bridge/1.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # egress proxy drops connections; retry
            last = e
            time.sleep(2)
    raise last


async def bpost(payload):
    """bridge_post off the event loop: a slow egress proxy must not stall
    login handling or MTProto keepalives."""
    return await asyncio.to_thread(bridge_post, payload)


def delivery_of(sent):
    t = type(getattr(sent, "type", None)).__name__
    return {"SentCodeTypeApp": "app", "SentCodeTypeSms": "sms",
            "SentCodeTypeCall": "call", "SentCodeTypeFlashCall": "flash-call",
            "SentCodeTypeFragmentSms": "sms", "SentCodeTypeFirebaseSms": "sms",
            "SentCodeTypeEmailCode": "email"}.get(t, "app")


async def main():
    if not CODE:
        sys.exit("Set NEXORA_SETUP_CODE first (never in chat).")
    # Egress proxy drops connections regularly; startup must survive it
    # instead of dying before the poll loop ever starts.
    data = None
    for attempt in range(60):
        try:
            data = bridge_post({})
            break
        except Exception as e:
            print("startup poll retry", attempt, type(e).__name__, flush=True)
            await asyncio.sleep(5)
    if not data:
        sys.exit("Bridge could not reach the server at startup.")
    if not data.get("ok"):
        sys.exit("Bridge rejected: " + str(data.get("error")))
    app = data["app"]
    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        from telethon.errors import SessionPasswordNeededError
    except ImportError:
        sys.exit("Install first: pip install telethon pytgcalls")

    clients = {}       # userId -> connected TelegramClient
    user_apps = {}     # userId -> own Telegram API creds (encrypted at rest)

    def app_for(user_id):
        return user_apps.get(str(user_id)) or app
    pending = {}       # loginId -> (client, phone, phone_code_hash)
    calls = None
    try:
        from pytgcalls import PyTgCalls
        have_calls = True
    except Exception as e:  # honest fallback: message + loud ping, no fake call
        print("pytgcalls unavailable, message-only mode:", e, flush=True)
        have_calls = False

    async def client_for(user_id, session=""):
        if user_id in clients:
            return clients[user_id]
        a = app_for(user_id)
        c = TelegramClient(StringSession(session or None),
                           int(a["apiId"]), a["apiHash"],
                           proxy=mtproto_proxy())
        await c.connect()
        if session and await c.is_user_authorized():
            clients[user_id] = c
            me = await c.get_me()
            print("resumed session for", user_id, "as", me.first_name, flush=True)
            return c
        return c

    async def send_code(job):
        last = None
        for attempt in range(2):
            a = app_for(job.get("userId"))
            c = TelegramClient(StringSession(), int(a["apiId"]), a["apiHash"],
                               proxy=mtproto_proxy())
            try:
                await asyncio.wait_for(c.connect(), 45)
                sent = await asyncio.wait_for(
                    c.send_code_request(job["phone"]), 45)
                pending[job["id"]] = (c, job["phone"], sent.phone_code_hash)
                return delivery_of(sent)
            except Exception as e:
                last = e
                try:
                    await c.disconnect()
                except Exception:
                    pass
                msg = str(e).lower()
                transient = ("bytes read" in msg or "closed" in msg
                             or "timed out" in msg or "connection" in msg
                             or type(e).__name__ in ("TimeoutError", "ConnectionError"))
                if not transient or attempt == 1:
                    raise
                print("send_code transient, retrying fresh client:",
                      type(e).__name__, flush=True)
                await asyncio.sleep(3)
        raise last

    async def handle_login(job):
        lid, user_id, state = job["id"], job["userId"], job["state"]
        try:
            if state == "waiting-bridge" and lid in pending:
                # Code already sent but the status update never landed;
                # re-report instead of leaving the page waiting forever.
                await bpost({"loginUpdate": {"id": lid, "state": "code-sent"}})
            elif state == "waiting-bridge":
                delivery = await send_code(job)
                await bpost({"loginUpdate": {"id": lid, "state": "code-sent",
                                             "delivery": delivery}})
                print("login code sent for", user_id, "via", delivery, flush=True)
            elif state == "code-entered" and lid not in pending:
                # Bridge restarted after the code was sent; the old
                # phone_code_hash is gone, so send a fresh code instead
                # of silently ignoring the confirmation forever.
                delivery = await send_code(job)
                await bpost({"loginUpdate": {"id": lid, "state": "code-sent",
                    "delivery": delivery,
                    "error": "اتبعت كود جديد على الرقم التاني. حط الكود الجديد ودوس تأكيد."}})
                print("login code resent for", user_id, flush=True)
            elif state == "code-entered" and lid in pending:
                c, phone, pch = pending[lid]
                try:
                    if job.get("password") and not job.get("otp"):
                        await asyncio.wait_for(c.sign_in(password=job["password"]), 60)
                    else:
                        await asyncio.wait_for(
                            c.sign_in(phone, job["otp"], phone_code_hash=pch), 60)
                except SessionPasswordNeededError:
                    if job.get("password"):
                        await asyncio.wait_for(c.sign_in(password=job["password"]), 60)
                    else:
                        await bpost({"loginUpdate": {"id": lid, "state": "needs-password"}})
                        return
                me = await c.get_me()
                clients[user_id] = c
                del pending[lid]
                await bpost({"loginUpdate": {
                    "id": lid, "state": "done",
                    "account": "@" + me.username if me.username else me.first_name,
                    "session": c.session.save()}})
                print("login done for", user_id, "as", me.first_name, flush=True)
        except Exception as e:
            msg = str(e)
            name = type(e).__name__
            flood = getattr(e, "seconds", None)
            if name == "FloodWaitError" or (flood and "wait" in msg.lower()):
                # Telegram throttles repeated code requests; say so plainly
                # with the wait, instead of a generic failure.
                pending.pop(lid, None)
                mins = max(1, round((flood or 60) / 60))
                await bpost({"loginUpdate": {"id": lid, "state": "error",
                    "floodSeconds": int(flood or 60),
                    "error": "تيليجرام وقف إرسال الكود مؤقتًا عشان اتطلب كذا مرة. "
                             "استنى حوالي %d دقيقة وبعدين دوس ابعت كود جديد." % mins}})
                print("login flood-wait for", user_id, flood, flush=True)
                return
            transient = ("bytes read" in msg or "closed" in msg.lower()
                         or "timed out" in msg.lower() or "connection" in msg.lower()
                         or name in ("TimeoutError", "ConnectionError"))
            if transient and lid in pending:
                # Reconnect the same pending client; the code stays valid
                # and the page can confirm again without a new code.
                try:
                    await pending[lid][0].disconnect()
                except Exception:
                    pass
                try:
                    await pending[lid][0].connect()
                except Exception:
                    pass
                await bpost({"loginUpdate": {"id": lid, "state": "code-sent",
                    "error": "الاتصال اتقطع لحظة، دوس تأكيد تاني بنفس الكود."}})
            else:
                pending.pop(lid, None)
                friendly = (
                    "الاتصال بتيليجرام اتقطع قبل ما الكود يتبعت. دوس ابعت كود جديد وجرب تاني."
                    if transient else
                    "الرقم ده مش مسجل في تيليجرام أو مش مظبوط. اتأكد من الرقم التاني وجرب تاني."
                    if name in ("PhoneNumberInvalidError", "PhoneNumberBannedError",
                                "PhoneNumberUnoccupiedError") else
                    "الكود غلط أو انتهى، اطلب كود جديد."
                    if "code" in msg.lower() or "Code" in name else
                    "كلمة سر التحقق بخطوتين غلط، جرب تاني."
                    if "Password" in name else
                    "مكملش الربط، جرّب تاني من الأول.")
                await bpost({"loginUpdate": {"id": lid, "state": "error",
                    "floodSeconds": int(flood or 60),
                                             "error": friendly}})
            print("login error for", user_id, name, flush=True)

    async def ring_private(c, target, seconds=30):
        """Real 1-to-1 Telegram voice call via MTProto phone.requestCall.
        PyTgCalls play() is for group calls and fails on a private user;
        requestCall is what actually rings the user's phone. We ring for
        `seconds`, then discard. (No audio stream is exchanged; the loud
        message before it carries the reminder text.)"""
        import hashlib, random as _random
        from telethon.tl.functions.messages import GetDhConfigRequest
        from telethon.tl.functions.phone import (RequestCallRequest,
                                                 DiscardCallRequest)
        from telethon.tl.types import (PhoneCallProtocol, InputPhoneCall,
                                       PhoneCallDiscardReasonHangup)
        from telethon.utils import get_input_user
        dh = await asyncio.wait_for(
            c(GetDhConfigRequest(version=0, random_length=256)), 30)
        g = dh.g
        prime = int.from_bytes(dh.p, "big")
        a = int.from_bytes(os.urandom(256), "big") % (prime - 2) + 2
        g_a = pow(g, a, prime).to_bytes(256, "big")
        updates = await asyncio.wait_for(c(RequestCallRequest(
            user_id=get_input_user(target),
            g_a_hash=hashlib.sha256(g_a).digest(),
            protocol=PhoneCallProtocol(
                udp_p2p=True, udp_reflector=True, min_layer=65,
                max_layer=92, library_versions=[]),
            random_id=_random.getrandbits(31))), 30)
        call = getattr(updates, "phone_call", None)
        if call is None:
            for u in getattr(updates, "updates", []) or []:
                pc = getattr(u, "phone_call", None)
                if pc is not None:
                    call = pc
                    break
        print("private call ringing, id", getattr(call, "id", None), flush=True)
        if call is not None:
            async def _discard():
                await asyncio.sleep(seconds)
                try:
                    await c(DiscardCallRequest(
                        peer=InputPhoneCall(id=call.id,
                                            access_hash=call.access_hash),
                        duration=seconds,
                        reason=PhoneCallDiscardReasonHangup(),
                        connection_id=0))
                except Exception as e:
                    print("discard call:", type(e).__name__, flush=True)
            asyncio.create_task(_discard())
        return call

    # ---- Two-way voice conversation in the real private call ----
    # PyTgCalls play() with a CallConfig (chat_id > 0) dials a real 1-to-1
    # Telegram call and streams our Egyptian TTS as the microphone; record()
    # captures the user's voice. The Worker transcribes it (Whisper) and
    # executes it through the same Telegram handler as a typed message,
    # returning the reply text for the bridge to speak back in the call.
    import base64 as _b64
    import re as _re
    import subprocess as _sp
    import tempfile as _tf
    calls_by_client = {}

    async def tts_file(text):
        import edge_tts
        ca = "/run/hatch/egress-tls/ca-bundle.pem"
        if os.path.exists(ca):
            try:
                import ssl, certifi
                import edge_tts.network as _net
                import edge_tts.communicate as _comm
                ctx = ssl.create_default_context(cafile=certifi.where())
                ctx.load_verify_locations(cafile=ca)
                _net.SSL_CTX = ctx; _comm.SSL_CTX = ctx
            except Exception:
                pass
        proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
        kw = {"proxy": proxy} if proxy else {}
        clean = _re.sub(r"https?://\S+", "", str(text))[:700].strip() or "تمام."
        fd, path = _tf.mkstemp(suffix=".mp3", prefix="nexora-call-")
        os.close(fd)
        last = None
        for voice in ("ar-EG-ShakirNeural", "ar-EG-SalmaNeural"):
            try:
                await asyncio.wait_for(
                    edge_tts.Communicate(clean, voice, rate="+8%", **kw).save(path), 40)
                if os.path.getsize(path) > 1000:
                    return path
            except Exception as e:
                last = e
        raise RuntimeError("tts failed: " + type(last).__name__)

    def audio_seconds(path):
        try:
            out = _sp.run(["ffprobe", "-v", "error", "-show_entries",
                           "format=duration", "-of", "csv=p=0", path],
                          capture_output=True, text=True, timeout=10)
            return float(out.stdout.strip() or 0)
        except Exception:
            return 6.0

    async def speak(calls, chat_id, text, first=False):
        from pytgcalls.types import CallConfig, MediaStream
        path = await tts_file(text)
        secs = audio_seconds(path)
        stream = MediaStream(path, video_flags=MediaStream.Flags.IGNORE)
        if first:
            # Dials the real private call; returns once answered+connected,
            # raises TimedOutAnswer if nobody picks up.
            await asyncio.wait_for(
                calls.play(chat_id, stream, config=CallConfig(timeout=60)), 75)
        else:
            await asyncio.wait_for(calls.play(chat_id, stream), 30)
        await asyncio.sleep(secs + 0.7)  # let him hear it all
        try: os.unlink(path)
        except Exception: pass

    def speech_ended(path):
        """True when the recording has speech then ~1.6s of silence."""
        try:
            if os.path.getsize(path) < 4000:
                return False
            out = _sp.run(["ffmpeg", "-i", path, "-af",
                           "silencedetect=noise=-38dB:d=0.9", "-f", "null", "-"],
                          capture_output=True, text=True, timeout=15)
            err = out.stderr
            starts = _re.findall(r"silence_start: ([\d.]+)", err)
            if not starts:
                return False
            dur = audio_seconds(path)
            # speech existed if first silence is not at the very beginning
            return float(starts[-1]) > 0.7 and dur - float(starts[-1]) >= 0.85
        except Exception:
            return False

    async def listen(calls, chat_id, max_seconds=25):
        from pytgcalls.types import RecordStream
        fd, path = _tf.mkstemp(suffix=".mp3", prefix="nexora-hear-")
        os.close(fd)
        await calls.record(chat_id, RecordStream(audio=path))
        waited = 0.0
        try:
            while waited < max_seconds:
                await asyncio.sleep(0.4); waited += 0.4
                if waited >= 2.4 and await asyncio.to_thread(speech_ended, path):
                    break
        finally:
            try: await calls.record(chat_id, None)
            except Exception: pass
            await asyncio.sleep(0.5)
        return path

    async def voice_conversation(c, target, job):
        """Ring, speak the reason, take his spoken command, execute it via
        the Worker, speak the result. Returns a result string."""
        from pytgcalls import PyTgCalls
        chat_id = int(getattr(target, "id", 0) or job.get("tgId") or 0)
        calls = calls_by_client.get(id(c))
        if calls is None:
            calls = PyTgCalls(c)
            await calls.start()
            calls_by_client[id(c)] = calls
            # Which call servers Telegram returns (UDP vs TCP reflector,
            # TURN/STUN) decides whether media can connect on a host with
            # outbound UDP blocked: ICE keeps trying UDP candidates and the
            # answered call sticks on "connecting" with no audio. When UDP
            # egress is blocked and Telegram offered TCP reflectors, pass
            # ONLY the TCP reflectors so media must flow over TCP.
            try:
                from pytgcalls.mtproto.bridged_client import BridgedClient
                if not hasattr(BridgedClient, "_nexora_parse"):
                    _orig_parse = BridgedClient.parse_servers
                    _udp_ok = [None]
                    def _parse_filtered(servers, _orig=_orig_parse):
                        kinds = {}
                        for s in servers or []:
                            k = type(s).__name__ + (
                                ":tcp" if getattr(s, "tcp", False) else
                                ":turn" if getattr(s, "turn", False) else
                                ":stun" if getattr(s, "stun", False) else ":udp")
                            kinds[k] = kinds.get(k, 0) + 1
                        print("call servers:", kinds, flush=True)
                        tcp = [s for s in servers or []
                               if getattr(s, "tcp", False)]
                        if tcp:
                            if _udp_ok[0] is None:
                                _udp_ok[0] = udp_selftest()
                            if not _udp_ok[0]:
                                print("UDP blocked: using TCP reflectors only (",
                                      len(tcp), ")", flush=True)
                                return _orig(tcp)
                        return _orig(servers)
                    BridgedClient._nexora_parse = _parse_filtered
                    BridgedClient.parse_servers = staticmethod(_parse_filtered)
            except Exception as e:
                print("server filter hook failed:", type(e).__name__, flush=True)
        reason = (str(job.get("title", "")).strip() + ". "
                  + str(job.get("text", "")).strip()).strip(" .")
        greeting = ("أهلًا بيك، أنا زافي صاحبك. " + reason
                    + ". ها، تحب أعملك إيه دلوقتي؟ أنا سامعك وبراحتك خالص.")
        await speak(calls, chat_id, greeting, first=True)
        print("call answered, greeting spoken", flush=True)
        turns = 0
        result = "call-answered-no-command"
        try:
            while turns < 8:
                turns += 1
                heard_path = await listen(calls, chat_id)
                try:
                    with open(heard_path, "rb") as f:
                        audio_b64 = _b64.b64encode(f.read()).decode()
                finally:
                    try: os.unlink(heard_path)
                    except Exception: pass
                tr = await bpost({"transcribe": {"audioB64": audio_b64}})
                heard = str((tr or {}).get("text") or "").strip()
                print("call heard:", heard[:120], flush=True)
                if not heard or len(heard) < 2:
                    if turns < 8:
                        await speak(calls, chat_id,
                                    "معلش مسمعتكش كويس، قولها تاني براحتك وأنا معاك.")
                        continue
                    break
                goodbye = _re.search(r"(مع السلامه|مع السلامة|السلام عليكم|سلامات|سلام|باي باي|باي|وداعا|وداعًا|إلى اللقاء|الى اللقاء|اشوفك على خير|أشوفك على خير|نشوفك على خير|تصبح على خير|تصبحي على خير|ليلة سعيدة|خلاص كده|خلصنا|كفاية كده|اقفل المكالمة|اقفل|سكر الخط|سكر|مع السلامة يا|يالله سلام|يلا سلام|هلا باي|تشاو|ciao|bye|goodbye|good bye)", heard, _re.I)
                if goodbye and len(heard) < 60:
                    await speak(calls, chat_id, "تمام يا صاحبي، مع السلامة. أنا موجود وقت ما تحتاجني، كلمني على طول.")
                    result = "call-done-goodbye"
                    break
                # Start executing while the acknowledgement is spoken,
                # so he hears a person respond at once, not dead air.
                cmd_task = asyncio.create_task(bpost({"command": {
                    "tgId": chat_id, "text": heard,
                    "username": job.get("username") or "",
                    "name": getattr(target, "first_name", "") or ""}}))
                await speak(calls, chat_id,
                            "تمام، فهمتك. ثانية واحدة وأخلصها لك.")
                cmd = await cmd_task
                spoken = str((cmd or {}).get("spoken") or
                             "تمام، نفذت طلبك وبعتلك التفاصيل في الشات.")
                await speak(calls, chat_id,
                            spoken + " تحب حاجة تانية ولا كده تمام؟")
                result = "call-command-executed"
        finally:
            try: await calls.leave_call(chat_id)
            except Exception: pass
        return result

    print("bridge online, polling", ORIGIN,
          "no_calls" if NO_CALLS else "oneshot" if ONESHOT else "", flush=True)
    if ONESHOT:
        print("udp egress:", "OK" if udp_selftest() else "BLOCKED", flush=True)
    in_flight = set()
    dead_sessions = set()
    oneshot_deadline = time.time() + ONESHOT_WAIT
    oneshot_done = [0]

    async def run_login(job):
        try:
            await handle_login(job)
        finally:
            in_flight.discard(job["id"])

    while True:
        try:
            data = await bpost({})
            if not data.get("ok"):
                print("poll rejected:", data.get("error"), flush=True)
            else:
                for uid_, own in (data.get("apps") or {}).items():
                    if own:
                        user_apps[str(uid_)] = own
                for user_id, session in (data.get("sessions") or {}).items():
                    # A session used from two IPs at once is permanently
                    # invalidated by Telegram (AuthKeyDuplicatedError), so
                    # exactly ONE bridge instance may own sessions. A dead
                    # session is not retried every poll; re-login replaces it.
                    if user_id not in clients and session not in dead_sessions:
                        try:
                            await asyncio.wait_for(
                                client_for(user_id, session), 45)
                        except Exception as e:
                            if type(e).__name__ == "AuthKeyDuplicatedError":
                                dead_sessions.add(session)
                                await bpost({"sessionDead": {"userId": user_id}})
                                print("session dead (duplicated) for", user_id,
                                      "- re-login required", flush=True)
                            else:
                                print("session resume failed for", user_id,
                                      type(e).__name__, flush=True)
                for job in data.get("logins", []):
                    if job["id"] not in in_flight:
                        in_flight.add(job["id"])
                        asyncio.create_task(run_login(job))
                for job in ([] if NO_CALLS else data.get("jobs", [])):
                    user_id = job.get("fromUserId") or "owner"
                    c = clients.get(user_id)
                    if c is None and len(clients) == 1:
                        # Linked from web workspace, ring queued under the
                        # Telegram identity: one linked number, use it.
                        c = next(iter(clients.values()))
                    if c is None:
                        continue  # no linked number yet; job stays queued
                    target = job.get("username") or int(job["tgId"])
                    try:
                        target = await asyncio.wait_for(
                            c.get_entity(target), 30)
                    except Exception:
                        # Bare id unknown to this account: find the peer in
                        # dialogs/contacts before giving up.
                        found = None
                        try:
                            async for dlg in c.iter_dialogs(limit=200):
                                if dlg.id == int(job.get("tgId") or 0):
                                    found = dlg.entity
                                    break
                        except Exception:
                            pass
                        if found is not None:
                            target = found
                    if job["id"] in in_flight:
                        continue
                    in_flight.add(job["id"])

                    async def run_job(job=job, c=c, target=target):
                        text = (job.get("title", "NEXORA") + "\n"
                                + job.get("text", "")).strip()
                        try:
                            # Direction: FROM the linked second number
                            # TO the account that talks to the bot.
                            me = await c.get_me()
                            target_id = int(getattr(target, "id", 0) or 0)
                            print("call direction: linked", me.first_name,
                                  "-> bot account",
                                  getattr(target, "first_name", target_id),
                                  flush=True)
                            if target_id and int(me.id) == target_id:
                                raise RuntimeError(
                                    "linked number is the bot account itself")
                            # Real call first: speak the reason, take his
                            # spoken command, execute, speak the result.
                            result = await voice_conversation(c, target, job)
                        except Exception as e:
                            # No answer / call failed: one message so the
                            # reminder is never lost, result says plainly.
                            import traceback as _tb
                            print("voice call failed:", type(e).__name__,
                                  repr(e)[:300], flush=True)
                            _tb.print_exc()
                            try:
                                await c.send_message(target, "🔔 " + text)
                                result = ("message-sent-call-failed:"
                                          + type(e).__name__)
                            except Exception as e2:
                                result = "failed:" + str(e2)[:120]
                        try:
                            await bpost({"ack": job["id"], "result": result})
                        except Exception:
                            pass
                        print("job", job["id"], result, flush=True)
                        oneshot_done[0] += 1
                        in_flight.discard(job["id"])

                    asyncio.create_task(run_job())
        except Exception as e:
            print("poll error:", e, flush=True)
        if ONESHOT and not in_flight and (
                oneshot_done[0] >= 3 or time.time() > oneshot_deadline
                or (oneshot_done[0] >= 1 and not (data or {}).get("jobs"))):
            print("oneshot exit, jobs done:", oneshot_done[0], flush=True)
            return
        await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
