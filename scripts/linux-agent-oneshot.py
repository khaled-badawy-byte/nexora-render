#!/usr/bin/env python3
"""One-shot NEXORA Linux executor for GitHub Actions (free, public repo).
Polls the Worker queue over HTTPS, runs authorized jobs in a clean workdir
with a minimal env (no secrets), posts results back, exits when queue empty.
Commands and outputs are never printed to the workflow log."""
import json, os, platform, shutil, signal, socket, subprocess, time, urllib.request
ORIGIN = os.environ.get("NEXORA_ORIGIN", "https://nexora.khaledhany2510.workers.dev").rstrip("/")
SECRET = os.environ.get("NEXORA_LINUX_AGENT_SECRET", "")
WORKDIR = os.environ.get("NEXORA_LINUX_WORKDIR", "/tmp/nexora-work")
os.makedirs(WORKDIR, exist_ok=True)
JOB_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
           "HOME": WORKDIR, "LANG": "C.UTF-8", "TERM": "dumb", "NEXORA_RUNTIME": "1"}
def post(path, payload):
    req = urllib.request.Request(ORIGIN + path,
        data=json.dumps({**payload, "secret": SECRET}).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "NEXORA-Linux-Agent/2.0-actions"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode() or "{}")
def _ver(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=5, env=JOB_ENV)
        out = (p.stdout or p.stderr or "").strip().splitlines()
        return out[0][:60] if out and p.returncode == 0 else None
    except Exception:
        return None
def info():
    ram = ram_used = None
    try:
        mem = {}
        for line in open("/proc/meminfo"):
            k, _, rest = line.partition(":"); mem[k] = int(rest.split()[0])
        ram = round(mem["MemTotal"] / 1048576, 1)
        ram_used = round((mem["MemTotal"] - mem.get("MemAvailable", mem["MemTotal"])) / 1048576, 1)
    except Exception: pass
    return {"name": "GitHub Actions Linux (free executor)", "os": platform.platform(),
            "kernel": platform.release(), "cpu": os.cpu_count(), "ramGb": ram,
            "ramUsedGb": ram_used, "diskFreeGb": round(shutil.disk_usage(WORKDIR).free / 1e9, 1),
            "load": [round(x, 2) for x in os.getloadavg()],
            "docker": _ver(["docker", "--version"]), "python": _ver(["python3", "--version"]),
            "node": _ver(["node", "--version"]), "git": _ver(["git", "--version"]),
            "agentVersion": "2.0-actions"}
def run(job):
    started = time.time(); timeout = min(max(int(job.get("timeoutSec") or 120), 5), 600)
    proc = subprocess.Popen(["/bin/bash", "-lc", job["command"]], cwd=WORKDIR, env=JOB_ENV,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout); code = proc.returncode
    except subprocess.TimeoutExpired:
        try: os.killpg(proc.pid, signal.SIGKILL)
        except Exception: proc.kill()
        out, err = proc.communicate(); code, err = 124, (err or "") + "\n[timeout]"
    post("/api/linux/agent/result", {"jobId": job["id"], "exitCode": code,
        "stdout": (out or "")[-64000:], "stderr": (err or "")[-16000:],
        "durationMs": int((time.time() - started) * 1000)})
def main():
    if not SECRET: raise SystemExit("secret required")
    done = 0; deadline = time.time() + 900
    while time.time() < deadline and done < 20:
        res = post("/api/linux/agent/poll", {"info": info()})
        if not res.get("job"): break
        run(res["job"]); done += 1
    print("jobs executed:", done)
if __name__ == "__main__": main()
