"""Real git change analysis via the git CLI."""
import io, os, subprocess, tarfile


def git(path, *args):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "git failed")
    return r.stdout


def is_repo(path):
    return os.path.isdir(os.path.join(path, ".git"))


def commit_count(path):
    try:
        return int(git(path, "rev-list", "--count", "HEAD").strip())
    except RuntimeError:
        return 0


def head_sha(path):
    try:
        return git(path, "rev-parse", "--short", "HEAD").strip()
    except RuntimeError:
        return None


def clone(url, dest, ref=None, token=None):
    if not url.startswith("https://"):
        raise ValueError("Only https:// repository URLs are supported")
    auth = url.replace("https://", f"https://x-access-token:{token}@", 1) if token else url
    cmd = ["git", "clone", "--depth", "50", "--no-tags"]
    if ref:
        cmd += ["--branch", ref]
    r = subprocess.run([*cmd, "--", auth, dest], capture_output=True, text=True, timeout=600,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise RuntimeError(r.stderr.replace(token or "\0", "***").strip() or "git clone failed")
    git(dest, "remote", "set-url", "origin", url)  # never keep the token on disk


def changes(path, base=None, head="HEAD"):
    """Changed files, line counts and commits for base..head (default: the latest commit)."""
    if not is_repo(path) or commit_count(path) < 1:
        return {"has_history": False, "base": None, "head": None, "files": [], "commits": []}
    if base is None:
        base = "HEAD~1" if commit_count(path) >= 2 else None
    if base is None:
        return {"has_history": False, "base": None, "head": head_sha(path), "files": [], "commits": []}
    stat = {}
    for line in git(path, "diff", "--numstat", "--no-renames", base, head).splitlines():
        a, d, f = line.split("\t", 2)
        stat[f] = (0 if a == "-" else int(a), 0 if d == "-" else int(d))
    files = []
    for line in git(path, "diff", "--name-status", "--no-renames", base, head).splitlines():
        s, f = line.split("\t", 1)
        a, d = stat.get(f, (0, 0))
        files.append({"path": f, "status": {"A": "added", "M": "modified", "D": "deleted"}.get(s[0], s[0]),
                      "added": a, "deleted": d})
    commits = []
    for line in git(path, "log", "--pretty=%h\x1f%an\x1f%aI\x1f%s", f"{base}..{head}").splitlines():
        h, an, dt, s = line.split("\x1f", 3)
        commits.append({"sha": h, "author": an, "date": dt, "message": s})
    return {"has_history": True, "base": base, "head": head, "files": files, "commits": commits}


def local_head(path):
    return git(path, "rev-parse", "HEAD").strip()


def upstream_branch(path):
    try:
        return git(path, "rev-parse", "--abbrev-ref", "@{u}").strip().split("/", 1)[1]
    except (RuntimeError, IndexError):
        return None


def remote_head(path):
    """Latest commit on the tracked branch of origin, without downloading anything."""
    branch = upstream_branch(path)
    if not branch:
        return None
    out = git(path, "ls-remote", "origin", f"refs/heads/{branch}").split()
    return out[0] if out else None


def sync(path):
    """Fetch the newest commits and move the checkout to them. Returns (changed, previous_head)."""
    before = local_head(path)
    git(path, "fetch", "--depth", "50", "origin")
    git(path, "reset", "--hard", "@{u}")
    return local_head(path) != before, before


def recent_commits(path, limit=10):
    """Newest commits that have a parent to diff against (skips the shallow-clone boundary)."""
    out = git(path, "log", "-n", str(limit * 2 + 5), "--pretty=%H\x1f%an\x1f%aI\x1f%s", "HEAD")
    commits = []
    for line in out.splitlines():
        h, an, dt, s = line.split("\x1f", 3)
        try:
            git(path, "rev-parse", "--verify", "-q", h + "~1")
        except RuntimeError:
            continue
        commits.append({"sha": h, "short": h[:7], "author": an, "date": dt, "message": s})
        if len(commits) >= limit:
            break
    return commits


def export_tree(path, sha, dest):
    """Write the files of one commit into dest, without touching the working copy."""
    r = subprocess.run(["git", "-C", path, "archive", "--format=tar", sha], capture_output=True, timeout=180)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "git archive failed")
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
        try:
            t.extractall(dest, filter="data")
        except TypeError:  # Python without extraction filters
            t.extractall(dest)
