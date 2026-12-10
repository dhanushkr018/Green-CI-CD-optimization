"""GreenCI API. Run: uvicorn main:app --port 4000"""
import os, re, shutil, tempfile, threading, time, zipfile
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import db, detect, gitinfo, impact, runner

WORKSPACE = os.environ.get("GREENCI_WORKSPACE", os.path.join(os.path.dirname(__file__), "workspace"))
WATCH_SECONDS = int(os.environ.get("GREENCI_WATCH_SECONDS", "20"))
os.makedirs(WORKSPACE, exist_ok=True)
db.init()

app = FastAPI(title="GreenCI")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])

_sync_lock = threading.Lock()
BACKFILLING = set()


class NewRepo(BaseModel):
    name: str
    repo_url: str
    ref: Optional[str] = None
    token: Optional[str] = None  # used for the clone only, never stored


class AnalyzeIn(BaseModel):
    base: Optional[str] = None
    head: str = "HEAD"


class RunIn(BaseModel):
    mode: str = "both"  # conventional | green | both
    install: bool = False
    timeout_s: int = 1800


class BackfillIn(BaseModel):
    count: int = 5
    timeout_s: int = 1800


class SettingsIn(BaseModel):
    auto_run: bool


def _repo_path(pid):
    return os.path.join(WORKSPACE, pid, "repo")


def _finish_setup(pid, path):
    db.update_project(pid, status="ready", detection=detect.detect(path))


def _safe_extract(zf, dest):
    root = os.path.realpath(dest)
    for m in zf.namelist():
        if not os.path.realpath(os.path.join(dest, m)).startswith(root + os.sep) and m != "":
            raise ValueError("Unsafe path in ZIP archive")
    zf.extractall(dest)
    entries = [e for e in os.listdir(dest) if e != "__MACOSX"]
    if len(entries) == 1 and os.path.isdir(os.path.join(dest, entries[0])):  # unwrap single top-level folder
        inner = os.path.join(dest, entries[0])
        for e in os.listdir(inner):
            shutil.move(os.path.join(inner, e), dest)
        os.rmdir(inner)


def _get(pid):
    p = db.get_project(pid)
    if not p:
        raise HTTPException(404, "Project not found")
    return p


def _busy(pid):
    return pid in BACKFILLING or any(r["status"] in ("queued", "running") for r in db.list_runs(pid))


# ---------------------------------------------------------------- projects
@app.post("/api/projects")
def create_from_repo(body: NewRepo):
    if not re.match(r"^https://[\w.-]+/[\w./~-]+$", body.repo_url):
        raise HTTPException(400, "Enter an https:// repository URL, e.g. https://github.com/owner/repo")
    pid = db.create_project(name=body.name, source="github", repo_url=body.repo_url, ref=body.ref, path="")
    path = _repo_path(pid)
    db.update_project(pid, path=path)

    def work():
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            gitinfo.clone(body.repo_url, path, body.ref, body.token)
            _finish_setup(pid, path)
        except Exception as e:  # surfaced to the UI
            db.update_project(pid, status="failed", error=str(e)[:500])
    threading.Thread(target=work, daemon=True).start()
    return db.get_project(pid)


@app.post("/api/projects/upload")
async def create_from_zip(name: str = Form(...), file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(400, "Upload a .zip file")
    pid = db.create_project(name=name, source="zip", path="")
    path = _repo_path(pid)
    os.makedirs(path, exist_ok=True)
    db.update_project(pid, path=path)
    tmp = os.path.join(WORKSPACE, pid, "upload.zip")
    with open(tmp, "wb") as f:
        shutil.copyfileobj(file.file, f)
    try:
        with zipfile.ZipFile(tmp) as zf:
            _safe_extract(zf, path)
        _finish_setup(pid, path)
    except Exception as e:
        db.update_project(pid, status="failed", error=str(e)[:500])
    finally:
        os.remove(tmp)
    return db.get_project(pid)


@app.get("/api/projects")
def list_projects():
    return db.list_projects()


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return _get(pid)


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    _get(pid)
    db.delete_project(pid)
    shutil.rmtree(os.path.join(WORKSPACE, pid), ignore_errors=True)
    return {"ok": True}


@app.post("/api/projects/{pid}/settings")
def settings(pid: str, body: SettingsIn):
    p = _get(pid)
    if body.auto_run and p["source"] != "github":
        raise HTTPException(400, "Auto-run needs a GitHub project")
    db.update_project(pid, auto_run=1 if body.auto_run else 0)
    return {"auto_run": body.auto_run}


# ---------------------------------------------------------------- analysis
def _do_analysis(p, base, head):
    ch = gitinfo.changes(p["path"], base, head)
    if ch["has_history"]:
        changed = [f["path"] for f in ch["files"] if f["status"] != "deleted"]
        note = None
    else:  # no history (ZIP or single commit): treat every file as changed
        changed = list(detect.walk(p["path"]))
        note = "No git history to compare, so every file counts as changed and the green run equals the full suite."
    imp = impact.analyze(p["path"], changed, p["detection"])
    result = {"git": ch, "impact": imp, "note": note, "head_sha": gitinfo.head_sha(p["path"])}
    db.update_project(p["id"], analysis=result)
    return result


@app.post("/api/projects/{pid}/analyze")
def analyze(pid: str, body: AnalyzeIn = AnalyzeIn()):
    p = _get(pid)
    if p["status"] != "ready":
        raise HTTPException(409, "Project is not ready yet")
    try:
        return _do_analysis(p, body.base, body.head)
    except RuntimeError as e:
        raise HTTPException(400, str(e))


def analyze_commit(p, sha):
    """Analysis of ONE commit (its own changes against its parent), using that commit's own files.
    Cached, because a commit never changes."""
    cached = db.get_commit(p["id"], sha)
    if cached:
        return cached
    try:
        ch = gitinfo.changes(p["path"], f"{sha}~1", sha)
    except RuntimeError:
        return None
    tmp = tempfile.mkdtemp(prefix="greenci-")
    try:
        gitinfo.export_tree(p["path"], sha, tmp)
        info = detect.detect(tmp)
        changed = [f["path"] for f in ch["files"] if f["status"] != "deleted"]
        imp = impact.analyze(tmp, changed, info)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res = {"git": ch, "impact": imp, "note": None, "head_sha": sha[:7]}
    db.put_commit(p["id"], sha, res)
    return res


# ---------------------------------------------------------------- GitHub sync
@app.get("/api/projects/{pid}/check")
def check_remote(pid: str):
    """Is there a newer commit on GitHub than the one GreenCI has?"""
    p = _get(pid)
    if p["source"] != "github" or p["status"] != "ready":
        return {"supported": False, "behind": False}
    try:
        remote, local = gitinfo.remote_head(p["path"]), gitinfo.local_head(p["path"])
    except Exception as e:
        return {"supported": False, "behind": False, "error": str(e)[:200]}
    if not remote:
        return {"supported": False, "behind": False}
    return {"supported": True, "behind": remote != local, "local": local[:7], "remote": remote[:7]}


def _sync_core(p):
    with _sync_lock:
        updated, before = gitinfo.sync(p["path"])
        db.update_project(p["id"], detection=detect.detect(p["path"]))
        fresh = db.get_project(p["id"])
        if updated or not fresh["analysis"]:
            try:  # everything that arrived since the last sync
                _do_analysis(fresh, before if updated else None, "HEAD")
            except RuntimeError:  # old head fell out of the shallow history
                _do_analysis(fresh, None, "HEAD")
        return updated


@app.post("/api/projects/{pid}/sync")
def sync_project(pid: str):
    """Pull the newest commits, re-detect the project and re-run the change analysis."""
    p = _get(pid)
    if p["source"] != "github" or p["status"] != "ready":
        raise HTTPException(400, "Only ready GitHub projects can be synced")
    if _busy(pid):
        raise HTTPException(409, "A run is in progress; sync after it finishes")
    try:
        updated = _sync_core(p)
    except RuntimeError as e:
        raise HTTPException(400, f"Could not sync (private repositories need a token): {e}"[:400])
    return {"updated": updated, "head": gitinfo.head_sha(p["path"])}


# ---------------------------------------------------------------- runs
@app.get("/api/projects/{pid}/runs")
def list_runs(pid: str):
    _get(pid)
    return db.list_runs(pid)


def _launch(p, body):
    if not p["analysis"]:
        _do_analysis(p, None, "HEAD")
        p = db.get_project(p["id"])
    modes = ["conventional", "green"] if body.mode == "both" else [body.mode]
    ids = [db.create_run(p["id"], m) for m in modes]
    threading.Thread(target=_execute, args=(p, list(zip(modes, ids)), body), daemon=True).start()
    return ids


@app.post("/api/projects/{pid}/runs")
def start_runs(pid: str, body: RunIn):
    p = _get(pid)
    if p["status"] != "ready":
        raise HTTPException(409, "Project is not ready yet")
    if body.mode not in ("conventional", "green", "both"):
        raise HTTPException(400, "mode must be conventional, green or both")
    if _busy(pid):
        raise HTTPException(409, "A run is already in progress")
    try:
        return {"run_ids": _launch(p, body)}
    except RuntimeError as e:
        raise HTTPException(400, str(e))


def _execute(p, jobs, body, analysis=None):
    analysis = analysis or p["analysis"]
    info, imp, head = p["detection"], analysis["impact"], analysis.get("head_sha")
    try:
        if body.install and info.get("setup_cmd"):
            runner.measure(info["setup_cmd"], p["path"], timeout=body.timeout_s)  # not recorded
    except Exception:
        pass
    for mode, rid in jobs:
        db.update_run(rid, "running")
        try:
            green = mode == "green"
            files = imp["selected_test_files"] if green else None
            if not green and info["framework"] == "unittest":  # discover skips non-package dirs; list modules explicitly
                files = imp["selected_test_files"] + imp["skipped_test_files"]
            argv, selective = detect.build_cmd(info, files)
            if argv is None:
                raise RuntimeError(f"No test command known for {info['language']}/{info['build_tool']}")
            if green and not selective:
                argv, _ = detect.build_cmd(info, None)
            if green and not files and not imp["full_run_required"]:  # nothing impacted: nothing to execute
                res = {"exit_code": 0, "duration_s": 0, "cpu_seconds": 0, "avg_cpu_pct": 0, "peak_mem_mb": 0,
                       "energy_j": 0, "energy_method": "measured", "samples": [], "passed": 0, "failed": 0,
                       "output_tail": "No tests impacted by this change; nothing was run."}
            else:
                res = runner.measure(argv, p["path"], timeout=body.timeout_s)
            ran_full = (not green) or (green and (imp["full_run_required"] or not selective))
            res.update(command=" ".join(argv), head_sha=head,
                       tests_selected=imp["total_tests"] if ran_full else imp["selected_tests"],
                       tests_total=imp["total_tests"], selective=not ran_full)
            db.update_run(rid, "done", res)
        except Exception as e:
            db.update_run(rid, "failed", {"error": str(e), "head_sha": head})


# ---------------------------------------------------------------- history + averages
def _pct(c, g):
    return round((c - g) / c * 100, 1) if c and c > 0 else 0.0


def _measured(runs, sha7):
    """Newest successful conventional + green run for this commit, with the savings between them."""
    def pick(mode):
        for r in runs:  # newest first
            x = r.get("result") or {}
            if r["mode"] == mode and r["status"] == "done" and x.get("exit_code") == 0 \
                    and (x.get("head_sha") or "")[:7] == sha7:
                return x
        return None
    c, g = pick("conventional"), pick("green")
    if not c or not g:
        return None
    keep = ("duration_s", "cpu_seconds", "peak_mem_mb", "energy_j")
    return {"conv": {k: c[k] for k in keep}, "green": {k: g[k] for k in keep},
            "energy_method": c.get("energy_method"),
            "saving": {"time": _pct(c["duration_s"], g["duration_s"]), "cpu": _pct(c["cpu_seconds"], g["cpu_seconds"]),
                       "energy": _pct(c["energy_j"], g["energy_j"])}}


def _summary(rows):
    m = [r["measured"] for r in rows if r["measured"]]
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None
    conv_e, green_e = sum(x["conv"]["energy_j"] for x in m), sum(x["green"]["energy_j"] for x in m)
    return {"commits": len(rows), "measured_commits": len(m),
            "avg_tests_skipped_pct": avg([r["tests_skipped_pct"] for r in rows]),
            "avg_time_saved_pct": avg([x["saving"]["time"] for x in m]),
            "avg_cpu_saved_pct": avg([x["saving"]["cpu"] for x in m]),
            "avg_energy_saved_pct": avg([x["saving"]["energy"] for x in m]),
            "overall_energy_saved_pct": _pct(conv_e, green_e) if m else None,
            "total_energy_saved_j": round(conv_e - green_e, 1) if m else None,
            "total_time_saved_s": round(sum(x["conv"]["duration_s"] - x["green"]["duration_s"] for x in m), 1) if m else None,
            "energy_method": m[0]["energy_method"] if m else None}


def _history(p, limit):
    runs = db.list_runs(p["id"])
    rows = []
    for c in gitinfo.recent_commits(p["path"], limit):
        a = analyze_commit(p, c["sha"])
        if not a:
            continue
        imp, files = a["impact"], a["git"]["files"]
        total, sel = imp["total_tests"], imp["selected_tests"]
        rows.append({"sha": c["short"], "message": c["message"], "author": c["author"], "date": c["date"],
                     "files_changed": len(files), "added": sum(f["added"] for f in files),
                     "deleted": sum(f["deleted"] for f in files), "tests_selected": sel, "tests_total": total,
                     "full_run": imp["full_run_required"],
                     "tests_skipped_pct": round((1 - sel / total) * 100, 1) if total else 0.0,
                     "measured": _measured(runs, c["short"])})
    return rows


@app.get("/api/projects/{pid}/history")
def history(pid: str, limit: int = 10):
    p = _get(pid)
    if p["status"] != "ready":
        raise HTTPException(409, "Project is not ready yet")
    if not gitinfo.is_repo(p["path"]):
        return {"commits": [], "summary": _summary([]), "backfilling": False, "note": "No git history in this project"}
    rows = _history(p, max(1, min(limit, 30)))
    return {"commits": rows, "summary": _summary(rows), "backfilling": pid in BACKFILLING,
            "auto_run": bool(p.get("auto_run"))}


def _backfill(pid, shas, body):
    """Check out each commit in turn and run both pipelines on it, then return to the newest code."""
    p = db.get_project(pid)
    path = p["path"]
    BACKFILLING.add(pid)
    try:
        orig = gitinfo.git(path, "rev-parse", "--abbrev-ref", "HEAD").strip()
        try:
            for sha in shas:  # oldest first
                gitinfo.git(path, "checkout", "-q", "-f", "--detach", sha)
                a = analyze_commit(p, sha)
                if not a:
                    continue
                q = dict(p, detection=detect.detect(path))
                modes = ("conventional", "green")
                ids = [db.create_run(pid, m) for m in modes]
                _execute(q, list(zip(modes, ids)), body, analysis=a)
        finally:
            gitinfo.git(path, "checkout", "-q", "-f", orig)
    except Exception:
        pass
    finally:
        BACKFILLING.discard(pid)


@app.post("/api/projects/{pid}/backfill")
def backfill(pid: str, body: BackfillIn = BackfillIn()):
    p = _get(pid)
    if p["status"] != "ready" or not gitinfo.is_repo(p["path"]):
        raise HTTPException(400, "Backfill needs a ready project with git history")
    if _busy(pid):
        raise HTTPException(409, "A run is already in progress")
    runs = db.list_runs(pid)
    todo = [c for c in gitinfo.recent_commits(p["path"], max(1, min(body.count, 10)))
            if not _measured(runs, c["short"])]
    if not todo:
        return {"commits": 0}
    BACKFILLING.add(pid)  # claim it now so nothing else starts before the thread does
    threading.Thread(target=_backfill, args=(pid, [c["sha"] for c in reversed(todo)], body), daemon=True).start()
    return {"commits": len(todo)}


# ---------------------------------------------------------------- auto-run watcher
def _auto_cycle(pid):
    p = db.get_project(pid)
    if not p or _busy(pid):
        return
    remote, local = gitinfo.remote_head(p["path"]), gitinfo.local_head(p["path"])
    if remote and remote != local:
        _sync_core(p)
        p = db.get_project(pid)
    head = gitinfo.head_sha(p["path"])
    if any(((r.get("result") or {}).get("head_sha") or "")[:7] == (head or "")[:7] for r in db.list_runs(pid)):
        return  # this commit was already run (successfully or not)
    _launch(p, RunIn(mode="both"))


def _watch_loop():
    while True:
        time.sleep(WATCH_SECONDS)
        try:
            for p in db.list_projects():
                if p["source"] == "github" and p["status"] == "ready" and p.get("auto_run"):
                    try:
                        _auto_cycle(p["id"])
                    except Exception:
                        pass
        except Exception:
            pass


threading.Thread(target=_watch_loop, daemon=True).start()
