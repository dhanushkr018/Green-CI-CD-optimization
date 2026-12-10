import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { Compare } from "./Compare.jsx";
import { History } from "./History.jsx";

const ago = (t) => new Date(t * 1000).toLocaleString();

function Status({ s }) {
  const cls = s === "ready" || s === "done" ? "" : s === "failed" ? "bad" : "warn";
  return <span className={`badge ${cls}`}>{s}</span>;
}

function usePoll(fn, deps, active, ms = 2000) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => fn().then((d) => { setData(d); setError(null); }).catch((e) => setError(e.message)), deps); // eslint-disable-line
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!active(data)) return;
    const t = setInterval(load, ms);
    return () => clearInterval(t);
  }, [data, load]); // eslint-disable-line
  return [data, error, load];
}

export default function App() {
  const [view, setView] = useState({ name: "dashboard" });
  return (
    <div className="shell">
      <aside className="side">
        <p className="brand">Green<span>CI</span></p>
        <nav className="nav">
          <button className={view.name === "dashboard" ? "on" : ""} onClick={() => setView({ name: "dashboard" })}>Projects</button>
          <button className={view.name === "new" ? "on" : ""} onClick={() => setView({ name: "new" })}>New project</button>
        </nav>
      </aside>
      <main>
        {view.name === "dashboard" && <Dashboard open={(id) => setView({ name: "project", id })} create={() => setView({ name: "new" })} />}
        {view.name === "new" && <NewProject done={(id) => setView({ name: "project", id })} />}
        {view.name === "project" && <Project id={view.id} back={() => setView({ name: "dashboard" })} />}
      </main>
    </div>
  );
}

function Dashboard({ open, create }) {
  const [projects, error, load] = usePoll(api.projects, [], (d) => d?.some((p) => p.status === "cloning"));
  if (error) return <p className="err">Could not reach the backend: {error}. Start it with <span className="mono">uvicorn main:app --port 4000</span>.</p>;
  if (!projects) return <p>Loading…</p>;
  return (
    <>
      <h1>Projects</h1>
      <p className="sub">Compare conventional and green test runs on your own repositories.</p>
      {projects.length === 0 ? (
        <div className="panel empty">
          <h2 style={{ marginTop: 0 }}>No projects yet</h2>
          <p className="sub">Add a GitHub repository or upload a ZIP to measure how much a full test run costs versus a change-aware one.</p>
          <button className="btn" onClick={create}>Create your first project</button>
        </div>
      ) : (
        <div className="panel scroll">
          <table>
            <thead><tr><th>Name</th><th>Source</th><th>Language</th><th>Tests</th><th>Status</th><th>Created</th><th></th></tr></thead>
            <tbody>
              {projects.map((p) => (
                <tr key={p.id}>
                  <td><button className="link" onClick={() => open(p.id)}>{p.name}</button></td>
                  <td>{p.source === "github" ? "GitHub" : "ZIP"}</td>
                  <td>{p.detection?.language || "-"}</td>
                  <td className="num">{p.detection?.test_files ?? "-"}</td>
                  <td><Status s={p.status} /></td>
                  <td>{ago(p.created_at)}</td>
                  <td><button className="btn danger" onClick={async () => { if (confirm(`Delete ${p.name}?`)) { await api.remove(p.id); load(); } }}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function NewProject({ done }) {
  const [step, setStep] = useState(0);
  const [f, setF] = useState({ name: "", source: "github", repo_url: "", ref: "", token: "", file: null });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const valid = step === 0 ? f.name.trim() : f.source === "github" ? /^https:\/\/.+\/.+/.test(f.repo_url) : !!f.file;

  const submit = async () => {
    setBusy(true); setErr(null);
    try {
      const p = f.source === "github"
        ? await api.createRepo({ name: f.name, repo_url: f.repo_url, ref: f.ref || null, token: f.token || null })
        : await api.upload(f.name, f.file);
      done(p.id);
    } catch (e) { setErr(e.message); setBusy(false); }
  };

  return (
    <>
      <h1>New project</h1>
      <div className="steps">{["Details", "Source", "Review"].map((s, i) => <span key={s} className={i === step ? "on" : ""}>{s}</span>)}</div>
      <div className="panel">
        {step === 0 && (<>
          <label htmlFor="n">Project name</label>
          <input id="n" value={f.name} onChange={set("name")} placeholder="payments-service" />
        </>)}
        {step === 1 && (<>
          <div className="row">
            <button className={`btn ${f.source === "github" ? "" : "ghost"}`} onClick={() => setF({ ...f, source: "github" })}>GitHub repository</button>
            <button className={`btn ${f.source === "zip" ? "" : "ghost"}`} onClick={() => setF({ ...f, source: "zip" })}>Upload ZIP</button>
          </div>
          {f.source === "github" ? (<>
            <label htmlFor="u">Repository URL</label>
            <input id="u" value={f.repo_url} onChange={set("repo_url")} placeholder="https://github.com/owner/repo" />
            <label htmlFor="r">Branch or tag (optional)</label>
            <input id="r" value={f.ref} onChange={set("ref")} placeholder="main" />
            <label htmlFor="t">Access token (private repositories only)</label>
            <input id="t" type="password" value={f.token} onChange={set("token")} />
            <p className="hint">Used for the clone only. It is not stored.</p>
          </>) : (<>
            <label htmlFor="z">ZIP file</label>
            <input id="z" type="file" accept=".zip" onChange={(e) => setF({ ...f, file: e.target.files[0] })} />
            <p className="hint">A ZIP has no git history unless it contains a .git folder, so every file counts as changed.</p>
          </>)}
        </>)}
        {step === 2 && (
          <div className="grid">
            <div className="kv"><b>Name</b><span>{f.name}</span></div>
            <div className="kv"><b>Source</b><span>{f.source === "github" ? f.repo_url : f.file?.name}</span></div>
            {f.ref && <div className="kv"><b>Ref</b><span>{f.ref}</span></div>}
          </div>
        )}
        {err && <p className="err">{err}</p>}
      </div>
      <div className="row">
        {step > 0 && <button className="btn ghost" onClick={() => setStep(step - 1)}>Back</button>}
        {step < 2
          ? <button className="btn" disabled={!valid} onClick={() => setStep(step + 1)}>Continue</button>
          : <button className="btn" disabled={busy} onClick={submit}>{busy ? "Creating…" : "Create project"}</button>}
      </div>
    </>
  );
}

function Project({ id, back }) {
  const [p, perr, reload] = usePoll(() => api.project(id), [id], (d) => d?.status === "cloning");
  const [runs, , reloadRuns] = usePoll(() => api.runs(id), [id], (d) => d?.some((r) => r.status === "queued" || r.status === "running"));
  const [base, setBase] = useState("");
  const [install, setInstall] = useState(false);
  const [busy, setBusy] = useState(null);
  const [err, setErr] = useState(null);

  const [info, setInfo] = useState(null); // { behind, local, remote } from GitHub
  const [auto, setAuto] = useState(true);
  const [syncMsg, setSyncMsg] = useState(null);
  const autoRef = useRef(true);
  const busyRef = useRef(false);
  const runningRef = useRef(false);
  autoRef.current = auto;
  runningRef.current = !!runs?.some((r) => r.status === "queued" || r.status === "running");

  const doSync = useCallback(async (automatic) => {
    if (busyRef.current) return;
    busyRef.current = true;
    try {
      const r = await api.sync(id);
      setSyncMsg(r.updated ? `${automatic ? "New commit detected, synced" : "Synced"}: ${r.head}` : "Already up to date");
      setInfo((i) => ({ ...(i || {}), behind: false }));
      await reload();
    } catch (e) { setSyncMsg(e.message); }
    busyRef.current = false;
  }, [id, reload]);

  const isGithub = p?.source === "github" && p?.status === "ready";
  useEffect(() => {
    if (!isGithub) return;
    let stop = false;
    const tick = async () => {
      try {
        const c = await api.check(id);
        if (stop) return;
        setInfo(c);
        reload();
        reloadRuns();
        if (c.behind && autoRef.current && !runningRef.current) doSync(true);
      } catch { /* offline: try again next tick */ }
    };
    tick();
    const t = setInterval(tick, 15000);
    return () => { stop = true; clearInterval(t); };
  }, [id, isGithub, doSync, reload, reloadRuns]);

  if (perr) return <p className="err">{perr}</p>;
  if (!p) return <p>Loading…</p>;
  const act = (name, fn) => async () => {
    setBusy(name); setErr(null);
    try { await fn(); } catch (e) { setErr(e.message); }
    setBusy(null);
  };
  const analyze = act("analyze", async () => { await api.analyze(id, { base: base || null }); reload(); });
  const run = (mode) => act(mode, async () => { await api.startRuns(id, { mode, install }); reload(); reloadRuns(); });
  const a = p.analysis, d = p.detection;
  const active = runs?.some((r) => r.status === "queued" || r.status === "running");

  return (
    <>
      <button className="link" onClick={back}>Back to projects</button>
      <h1>{p.name} <Status s={p.status} /></h1>
      <p className="sub">{p.repo_url || "Uploaded ZIP"}</p>
      {isGithub && (
        <div className="panel row">
          <span className={`badge ${info?.behind ? "warn" : info?.supported === false ? "grey" : ""}`}>
            {info == null ? "checking GitHub…" : info.supported === false ? "auto-detect unavailable" : info.behind ? "new commit on GitHub" : "up to date"}
          </span>
          {info?.local && <span className="mono">analyzing {info.local}</span>}
          <button className="btn ghost" disabled={active} onClick={() => doSync(false)}>Sync now</button>
          <label style={{ margin: 0, fontWeight: 400 }}>
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Auto-sync new commits (checks every 15 s)
          </label>
          <label style={{ margin: 0, fontWeight: 400 }}>
            <input type="checkbox" checked={!!p.auto_run}
              onChange={async (e) => { try { await api.settings(id, { auto_run: e.target.checked }); reload(); } catch (x) { setSyncMsg(x.message); } }} />
            {" "}Auto-run both pipelines on each new commit
          </label>
          {syncMsg && <span className="hint">{syncMsg}</span>}
        </div>
      )}
      {p.status === "cloning" && <div className="panel">Cloning and detecting the project…</div>}
      {p.status === "failed" && <div className="panel"><p className="err">Setup failed</p><p className="mono">{p.error}</p></div>}
      {p.status === "ready" && d && (<>
        <div className="panel grid">
          <div className="kv"><b>Language</b><span>{d.language}</span></div>
          <div className="kv"><b>Build tool</b><span>{d.build_tool || "-"}</span></div>
          <div className="kv"><b>Test framework</b><span>{d.framework || "-"}</span></div>
          <div className="kv"><b>Source files</b><span>{d.source_files}</span></div>
          <div className="kv"><b>Test files</b><span>{d.test_files}</span></div>
        </div>
        {d.language === "Unknown" && <p className="err">No supported project type found. GreenCI supports Python, JavaScript/TypeScript (npm) and Java (Maven/Gradle).</p>}

        <h2>Change analysis</h2>
        <div className="panel">
          <div className="row">
            <input style={{ maxWidth: 280 }} value={base} onChange={(e) => setBase(e.target.value)} placeholder="Base commit (default: previous commit)" aria-label="Base commit" />
            <button className="btn" disabled={busy === "analyze"} onClick={analyze}>{busy === "analyze" ? "Analyzing…" : a ? "Re-analyze" : "Analyze changes"}</button>
          </div>
          {a && <Analysis a={a} />}
        </div>

        <h2>Pipeline runs</h2>
        <div className="panel">
          <div className="row">
            <button className="btn" disabled={active || busy} onClick={run("both")}>Run both and compare</button>
            <button className="btn ghost" disabled={active || busy} onClick={run("conventional")}>Conventional only</button>
            <button className="btn ghost" disabled={active || busy} onClick={run("green")}>Green only</button>
            {d.setup_cmd && <label style={{ margin: 0, fontWeight: 400 }}><input type="checkbox" checked={install} onChange={(e) => setInstall(e.target.checked)} /> Install dependencies first</label>}
          </div>
          <p className="hint">Runs execute this project's test command on the server. Only run projects you trust.</p>
          {err && <p className="err">{err}</p>}
          <RunsTable runs={runs || []} />
        </div>
        <Compare runs={runs || []} />
        <History id={id} p={p} runs={runs || []} />
      </>)}
    </>
  );
}

function Analysis({ a }) {
  const g = a.git, im = a.impact;
  return (
    <>
      {a.note && <p className="hint">{a.note}</p>}
      <div className="grid" style={{ marginTop: 14 }}>
        <div className="kv"><b>Files changed</b><span>{g.has_history ? g.files.length : "all"}</span></div>
        <div className="kv"><b>Commits</b><span>{g.commits.length}</span></div>
        <div className="kv"><b>Tests selected by green run</b><span>{im.selected_tests} of {im.total_tests}</span></div>
        <div className="kv"><b>Import edges analyzed</b><span>{im.graph_edges}</span></div>
      </div>
      {im.full_run_required && <p><span className="badge warn">Full suite</span> {im.full_run_reason}, so the green run executes every test.</p>}
      {g.commits.length > 0 && (<div className="scroll"><h2>Commits</h2><table><tbody>
        {g.commits.map((c) => <tr key={c.sha}><td className="mono">{c.sha}</td><td>{c.message}</td><td>{c.author}</td></tr>)}
      </tbody></table></div>)}
      {g.files.length > 0 && (<div className="scroll"><h2>Changed files</h2><table>
        <thead><tr><th>File</th><th>Status</th><th>+</th><th>-</th></tr></thead><tbody>
          {g.files.map((f) => <tr key={f.path}><td className="mono">{f.path}</td><td>{f.status}</td><td className="num">{f.added}</td><td className="num">{f.deleted}</td></tr>)}
        </tbody></table></div>)}
      <div className="scroll"><h2>Test impact</h2>
        {im.impacted.length === 0 ? <p className="hint">No tests depend on the changed files.</p> : (
          <table><thead><tr><th>Impacted test file</th><th>Reached from</th><th>Tests</th></tr></thead><tbody>
            {im.impacted.map((t) => <tr key={t.test}><td className="mono">{t.test}</td><td className="mono">{t.caused_by}</td><td className="num">{t.tests}</td></tr>)}
          </tbody></table>)}
        {im.skipped_test_files.length > 0 && <p className="hint">Skipped by green run: {im.skipped_test_files.length} test file(s).</p>}
      </div>
    </>
  );
}

function RunsTable({ runs }) {
  const [open, setOpen] = useState(null);
  if (!runs.length) return <p className="hint">No runs yet.</p>;
  return (
    <div className="scroll"><table>
      <thead><tr><th>Mode</th><th>Status</th><th>Tests run</th><th>Duration</th><th>CPU time</th><th>Peak memory</th><th>Energy</th><th>Commit</th><th></th></tr></thead>
      <tbody>{runs.map((r) => {
        const x = r.result || {};
        return (<React.Fragment key={r.id}>
          <tr>
            <td>{r.mode}</td>
            <td><Status s={r.status} />{r.status === "done" && x.exit_code !== 0 && <> <span className="badge bad">tests failed</span></>}</td>
            <td className="num">{x.tests_selected ?? "-"}</td>
            <td className="num">{x.duration_s != null ? `${x.duration_s}s` : "-"}</td>
            <td className="num">{x.cpu_seconds != null ? `${x.cpu_seconds}s` : "-"}</td>
            <td className="num">{x.peak_mem_mb != null ? `${x.peak_mem_mb} MB` : "-"}</td>
            <td className="num">{x.energy_j != null ? <>{x.energy_j} J <span className={`badge ${x.energy_method === "measured" ? "" : "grey"}`}>{x.energy_method}</span></> : "-"}</td>
            <td className="mono">{x.head_sha || "-"}</td>
            <td>{(x.output_tail || x.error) && <button className="link" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "Hide log" : "Log"}</button>}</td>
          </tr>
          {open === r.id && <tr><td colSpan={9}><p className="mono">{x.command}</p><pre className="log">{x.error || x.output_tail}</pre></td></tr>}
        </React.Fragment>);
      })}</tbody>
    </table></div>
  );
}
