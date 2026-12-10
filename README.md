# GreenCI (React + FastAPI)

Create a project from a GitHub repo or ZIP, detect its language and test framework, analyze the git
change and which tests it impacts, then run the **conventional** (full) suite against the **green**
(impacted tests only) suite and compare measured duration, CPU time, memory and energy.

## Run

```bash
# backend  -> http://localhost:4000
cd backend
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 4000

# frontend -> http://localhost:5173 (proxies /api to :4000)
cd frontend
npm install
npm run dev
```
Requires Python 3.10+, Node 18+ and `git` on PATH. The project under test also needs its own
toolchain (pytest, npm, mvn...). For Python projects, install their dependencies into the Python that
runs the backend, or set `GREENCI_PYTHON=/path/to/project/venv/bin/python`. For npm projects, tick
"Install dependencies first" on the first run.

## What is real

| Piece | How |
|---|---|
| Clone | `git clone --depth 50` (https only; token used for the clone, then removed from the remote) |
| Detection | Walks the checkout: `pom.xml`, `build.gradle`, `package.json`, `pyproject.toml`, `requirements.txt`, test files |
| Git changes | `git diff --numstat/--name-status` and `git log` for base..head (default: latest commit) |
| Test impact | File-level import graph (Python `ast`; JS/TS import/require; Java class references), reverse BFS from changed files |
| Runs | Real test command via `subprocess`; psutil samples CPU and memory of the whole process tree |
| Storage | SQLite (`backend/greenci.db`), cloned code in `backend/workspace/` |

## Energy honesty

Energy is labeled **measured** only when Intel RAPL (`/sys/class/powercap/intel-rapl:0/energy_uj`) is
readable, and then it is whole-package, so unrelated load on the machine is included. Otherwise it is
**estimated** as CPU seconds x `GREENCI_WATTS_PER_CORE` (default 12 W). Duration, CPU time and memory
are always measured. Use the estimate to compare runs, not as an absolute figure.

## Test selection rules

- A test is impacted if it, or anything it imports (transitively), changed.
- Changes to build/test config (`package.json`, `requirements.txt`, `pom.xml`, `conftest.py`, ...) or
  non-code files inside test folders force the full suite, so green never silently under-tests.
- No git history (ZIP, or a single commit): every file counts as changed, so green equals conventional.
- Limits: dynamic imports, reflection and files read at runtime are invisible to the graph. For npm
  projects without jest/vitest/mocha, green falls back to the full suite.

## Security

Runs execute the project's own test code on your machine with your permissions. Use only trusted
repositories, or run the backend inside a container/VM. There is no authentication; do not expose
port 4000 publicly.

## API

`POST /api/projects` · `POST /api/projects/upload` · `GET /api/projects[/{id}]` · `DELETE /api/projects/{id}`
`POST /api/projects/{id}/analyze` · `POST /api/projects/{id}/runs` (`mode`: conventional | green | both) · `GET /api/projects/{id}/runs`
Interactive docs at http://localhost:4000/docs.
