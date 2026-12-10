"""SQLite persistence (stdlib only). Projects and runs survive restarts."""
import json, os, sqlite3, threading, time, uuid

DB_PATH = os.environ.get("GREENCI_DB", os.path.join(os.path.dirname(__file__), "greenci.db"))
_lock = threading.Lock()
JSON_COLS = {"detection", "analysis", "result"}


def _run(sql, args=(), fetch=False):
    with _lock:
        c = sqlite3.connect(DB_PATH)
        c.row_factory = sqlite3.Row
        try:
            cur = c.execute(sql, args)
            rows = [dict(r) for r in cur.fetchall()] if fetch else None
            c.commit()
            return rows
        finally:
            c.close()


def _hydrate(row):
    if row is None:
        return None
    for k in JSON_COLS & row.keys():
        row[k] = json.loads(row[k]) if row[k] else None
    return row


def init():
    _run("""CREATE TABLE IF NOT EXISTS projects(
        id TEXT PRIMARY KEY, name TEXT, source TEXT, repo_url TEXT, ref TEXT, path TEXT,
        status TEXT, error TEXT, created_at REAL, detection TEXT, analysis TEXT)""")
    _run("""CREATE TABLE IF NOT EXISTS runs(
        id TEXT PRIMARY KEY, project_id TEXT, mode TEXT, status TEXT, created_at REAL, result TEXT)""")
    _run("""CREATE TABLE IF NOT EXISTS commits(
        project_id TEXT, sha TEXT, analysis TEXT, PRIMARY KEY(project_id, sha))""")
    if "auto_run" not in [r["name"] for r in _run("PRAGMA table_info(projects)", fetch=True)]:
        _run("ALTER TABLE projects ADD COLUMN auto_run INTEGER DEFAULT 0")
    _run("UPDATE runs SET status='failed', result=? WHERE status IN ('queued','running')",
         (json.dumps({"error": "Server restarted during run"}),))
    _run("UPDATE projects SET status='failed', error='Server restarted during setup' WHERE status='cloning'")


def create_project(**f):
    pid = uuid.uuid4().hex[:10]
    _run("INSERT INTO projects(id,name,source,repo_url,ref,path,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
         (pid, f["name"], f["source"], f.get("repo_url"), f.get("ref"), f["path"], "cloning", time.time()))
    return pid


def update_project(pid, **f):
    cols = ", ".join(f"{k}=?" for k in f)
    vals = [json.dumps(v) if k in JSON_COLS else v for k, v in f.items()]
    _run(f"UPDATE projects SET {cols} WHERE id=?", (*vals, pid))


def get_project(pid):
    rows = _run("SELECT * FROM projects WHERE id=?", (pid,), True)
    return _hydrate(rows[0]) if rows else None


def list_projects():
    return [_hydrate(r) for r in _run("SELECT * FROM projects ORDER BY created_at DESC", fetch=True)]


def delete_project(pid):
    _run("DELETE FROM runs WHERE project_id=?", (pid,))
    _run("DELETE FROM commits WHERE project_id=?", (pid,))
    _run("DELETE FROM projects WHERE id=?", (pid,))


def create_run(project_id, mode):
    rid = uuid.uuid4().hex[:10]
    _run("INSERT INTO runs(id,project_id,mode,status,created_at) VALUES(?,?,?,?,?)",
         (rid, project_id, mode, "queued", time.time()))
    return rid


def update_run(rid, status, result=None):
    _run("UPDATE runs SET status=?, result=COALESCE(?, result) WHERE id=?",
         (status, json.dumps(result) if result is not None else None, rid))


def list_runs(project_id):
    return [_hydrate(r) for r in _run(
        "SELECT * FROM runs WHERE project_id=? ORDER BY created_at DESC", (project_id,), True)]


def get_commit(pid, sha):
    rows = _run("SELECT analysis FROM commits WHERE project_id=? AND sha=?", (pid, sha), True)
    return _hydrate(rows[0])["analysis"] if rows else None


def put_commit(pid, sha, analysis):
    _run("INSERT OR REPLACE INTO commits(project_id, sha, analysis) VALUES(?,?,?)", (pid, sha, json.dumps(analysis)))
