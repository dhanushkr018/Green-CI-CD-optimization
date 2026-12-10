"""Runs a command while sampling real CPU, memory and duration with psutil.
Energy is MEASURED only when Intel RAPL is readable; otherwise it is ESTIMATED from CPU time."""
import os, shutil, subprocess, threading, time
import psutil

WATTS_PER_CORE = float(os.environ.get("GREENCI_WATTS_PER_CORE", "12"))
RAPL = "/sys/class/powercap/intel-rapl:0/energy_uj"
INTERVAL = 0.5


def _rapl():
    try:
        with open(RAPL) as f:
            return int(f.read())
    except (OSError, ValueError):
        return None


def _tree(proc):
    try:
        return [proc, *proc.children(recursive=True)]
    except psutil.Error:
        return []


def _kill_tree(p):
    try:
        victims = psutil.Process(p.pid).children(recursive=True)
    except psutil.Error:
        victims = []
    for v in victims:
        try:
            v.kill()
        except psutil.Error:
            pass
    p.kill()


def measure(argv, cwd, timeout=1800, env=None):
    argv = [shutil.which(argv[0]) or argv[0], *argv[1:]]  # Windows: resolves mvn.cmd, npm.cmd
    out = []
    start, rapl0 = time.time(), _rapl()
    p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         errors="replace", env={**os.environ, **(env or {})})
    t = threading.Thread(target=lambda: [out.append(l) for l in p.stdout], daemon=True)
    t.start()
    try:
        root = psutil.Process(p.pid)
    except psutil.Error:
        root = None
    cpu_by_pid, samples, peak, timed_out = {}, [], 0.0, False
    prev_cpu, prev_t = 0.0, start
    while p.poll() is None:
        e = time.time() - start
        time.sleep(0.03 if e < 0.5 else 0.1 if e < 5 else INTERVAL)
        now = time.time()
        rss = 0
        for pr in (_tree(root) if root else []):
            try:
                ct = pr.cpu_times()
                cpu_by_pid[pr.pid] = max(cpu_by_pid.get(pr.pid, 0.0), ct.user + ct.system)
                rss += pr.memory_info().rss
            except psutil.Error:
                pass
        total = sum(cpu_by_pid.values())
        pct = max(0.0, (total - prev_cpu) / max(now - prev_t, 1e-6) * 100)
        prev_cpu, prev_t = total, now
        peak = max(peak, rss / 1048576)
        samples.append({"t": round(now - start, 1), "cpu": round(pct, 1), "mem": round(rss / 1048576, 1)})
        if now - start > timeout:
            timed_out = True
            _kill_tree(p)
    t.join(timeout=5)
    duration = time.time() - start
    rapl1 = _rapl()
    cpu_s = sum(cpu_by_pid.values())
    if rapl0 is not None and rapl1 is not None and rapl1 >= rapl0:
        energy, method = (rapl1 - rapl0) / 1e6, "measured"  # whole-package joules via RAPL
    else:
        energy, method = cpu_s * WATTS_PER_CORE, "estimated"
    text = "".join(out)
    return {"exit_code": p.returncode, "timed_out": timed_out, "duration_s": round(duration, 2),
            "cpu_seconds": round(cpu_s, 2), "avg_cpu_pct": round(cpu_s / max(duration, 1e-6) * 100, 1),
            "peak_mem_mb": round(peak, 1), "energy_j": round(energy, 2), "energy_method": method,
            "samples": samples[-600:], "output_tail": text[-4000:], **parse_counts(text)}


def parse_counts(text):
    import re
    def n(p):
        m = re.search(p, text)
        return int(m.group(1)) if m else 0
    return {"passed": n(r"(\d+) passed") or n(r"Tests:\s+(?:\d+ failed, )?(\d+) passed") or n(r"Ran (\d+) tests?"),
            "failed": n(r"(\d+) failed")}
