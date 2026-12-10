import React, { useCallback, useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "./api.js";

const fmt = (v, unit = "") => (v == null ? "-" : `${v}${unit}`);

export function History({ id, p, runs }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  const running = runs.some((r) => r.status === "queued" || r.status === "running");
  const key = `${p.analysis?.head_sha}|${runs.filter((r) => r.status === "done").length}`;
  const load = useCallback(
    () => api.history(id).then((d) => { setData(d); setErr(null); }).catch((e) => setErr(e.message)),
    [id]
  );
  useEffect(() => { load(); }, [load, key]);
  useEffect(() => {
    if (!(running || data?.backfilling)) return;
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [running, data?.backfilling, load]);

  const backfill = async () => {
    setBusy(true); setMsg(null);
    try {
      const r = await api.backfill(id, { count: 5 });
      setMsg(r.commits ? `Running both pipelines on ${r.commits} commit(s). This takes a few minutes.` : "Every recent commit already has measured runs.");
      load();
    } catch (e) { setMsg(e.message); }
    setBusy(false);
  };

  if (err) return <p className="err">{err}</p>;
  if (!data) return <p>Loading history…</p>;
  const s = data.summary;
  const rows = data.commits.slice().reverse();
  const chart = rows.map((r) => ({
    name: r.sha,
    selected: r.tests_selected,
    skipped: Math.max(r.tests_total - r.tests_selected, 0),
    saved: r.measured ? r.measured.saving.energy : null,
    conventional: r.measured ? r.measured.conv.energy_j : null,
    green: r.measured ? r.measured.green.energy_j : null,
  }));
  const label = s.energy_method === "measured" ? "measured" : "estimated";

  return (
    <>
      <h2>Per-commit analysis and averages</h2>
      <div className="panel">
        <div className="row">
          <button className="btn" disabled={busy || running || data.backfilling} onClick={backfill}>
            {data.backfilling ? "Running recent commits…" : "Run last 5 commits"}
          </button>
          <span className="hint">
            Checks out each recent commit, runs conventional and green on it, then returns to the newest code.
            Turn on auto-run above to add every future commit automatically.
          </span>
        </div>
        {msg && <p className="hint">{msg}</p>}
      </div>

      <div className="panel">
        <div className="grid">
          <div className="kv"><b>Commits analyzed</b><span>{s.commits}</span></div>
          <div className="kv"><b>Commits with both runs</b><span>{s.measured_commits}</span></div>
          <div className="kv"><b>Avg tests skipped</b><span>{fmt(s.avg_tests_skipped_pct, "%")}</span></div>
          <div className="kv"><b>Avg time saved</b><span>{fmt(s.avg_time_saved_pct, "%")}</span></div>
          <div className="kv"><b>Avg CPU time saved</b><span>{fmt(s.avg_cpu_saved_pct, "%")}</span></div>
          <div className="kv"><b>Avg energy saved ({label})</b><span>{fmt(s.avg_energy_saved_pct, "%")}</span></div>
          <div className="kv"><b>Overall energy saved</b><span>{fmt(s.overall_energy_saved_pct, "%")}</span></div>
          <div className="kv"><b>Total energy saved</b><span>{fmt(s.total_energy_saved_j, " J")}</span></div>
        </div>
        {s.measured_commits === 0 && (
          <p className="hint">No commit has both a conventional and a green run yet. Use "Run last 5 commits", or run both pipelines on the newest commit.</p>
        )}
        <p className="hint">
          "Avg" is the mean of each commit's own saving. "Overall" compares the summed totals, so heavier commits count for more.
          Short runs are noisy, so treat small differences with care.
        </p>
      </div>

      {rows.length > 0 && (
        <div className="charts">
          <div className="panel chart">
            <h4>Energy saved per commit (%, {label})</h4>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={chart}>
                <CartesianGrid vertical={false} stroke="#d6ded7" />
                <XAxis dataKey="name" />
                <YAxis width={44} unit="%" />
                <Tooltip />
                <Bar dataKey="saved" name="Energy saved" fill="#23764a" radius={[4, 4, 0, 0]} />
                {s.avg_energy_saved_pct != null && (
                  <ReferenceLine y={s.avg_energy_saved_pct} stroke="#a86a12" strokeDasharray="5 4"
                    label={{ value: `average ${s.avg_energy_saved_pct}%`, fill: "#a86a12", fontSize: 12, position: "insideTopRight" }} />
                )}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="panel chart">
            <h4>Energy per commit (J, {label})</h4>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={chart}>
                <CartesianGrid vertical={false} stroke="#d6ded7" />
                <XAxis dataKey="name" />
                <YAxis width={44} />
                <Tooltip />
                <Legend />
                <Bar dataKey="conventional" name="Conventional" fill="#5b6b7a" radius={[4, 4, 0, 0]} />
                <Bar dataKey="green" name="Green" fill="#23764a" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="panel chart">
            <h4>Tests green runs vs skips, per commit</h4>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={chart}>
                <CartesianGrid vertical={false} stroke="#d6ded7" />
                <XAxis dataKey="name" />
                <YAxis width={44} allowDecimals={false} />
                <Tooltip />
                <Legend />
                <Bar dataKey="selected" name="Run" stackId="t" fill="#23764a" />
                <Bar dataKey="skipped" name="Skipped" stackId="t" fill="#b9c4bc" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      <div className="panel scroll">
        <table>
          <thead>
            <tr><th>Commit</th><th>Message</th><th>Files</th><th>+ / -</th><th>Tests run</th>
              <th>Conventional</th><th>Green</th><th>Energy saved</th></tr>
          </thead>
          <tbody>
            {data.commits.map((r) => (
              <tr key={r.sha}>
                <td className="mono">{r.sha}</td>
                <td>{r.message}{r.full_run && <> <span className="badge warn">full suite</span></>}</td>
                <td className="num">{r.files_changed}</td>
                <td className="num">+{r.added} / -{r.deleted}</td>
                <td className="num">{r.tests_selected} of {r.tests_total}</td>
                <td className="num">{r.measured ? `${r.measured.conv.duration_s}s · ${r.measured.conv.energy_j} J` : "-"}</td>
                <td className="num">{r.measured ? `${r.measured.green.duration_s}s · ${r.measured.green.energy_j} J` : "-"}</td>
                <td className="num">{r.measured ? `${r.measured.saving.energy}%` : "not run yet"}</td>
              </tr>
            ))}
            {data.commits.length === 0 && <tr><td colSpan={8}>No commits with history to analyze.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
