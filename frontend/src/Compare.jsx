import React from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const C = { conventional: "#5b6b7a", green: "#23764a" };

function latestPair(runs) {
  const done = runs.filter((r) => r.status === "done" && r.result);
  for (const g of done.filter((r) => r.mode === "green")) {
    const c = done.find((r) => r.mode === "conventional" && r.result.head_sha === g.result.head_sha && r.created_at <= g.created_at + 600);
    if (c) return [c.result, g.result];
  }
  return null;
}

const saving = (c, g) => (c > 0 ? Math.round(((c - g) / c) * 100) : 0);

export function Compare({ runs }) {
  const pair = latestPair(runs);
  if (!pair) return null;
  const [c, g] = pair;
  const metrics = [
    ["Duration (s)", "duration_s"], ["CPU time (s)", "cpu_seconds"],
    ["Peak memory (MB)", "peak_mem_mb"], [`Energy (J, ${g.energy_method})`, "energy_j"],
  ];
  const n = Math.max(c.samples.length, g.samples.length);
  const series = Array.from({ length: n }, (_, i) => ({
    t: (c.samples[i] || g.samples[i]).t, conventional: c.samples[i]?.cpu ?? null, green: g.samples[i]?.cpu ?? null,
  }));
  const energyLabel = g.energy_method === "measured" ? "Measured via RAPL" : "Estimated from CPU time";

  return (
    <>
      <h2>Conventional vs green</h2>
      <div className="panel saved">
        <div><div className="big">{saving(c.energy_j, g.energy_j)}%</div><div className="hint">less energy ({energyLabel})</div></div>
        <div className="kv"><b>Time saved</b><span>{saving(c.duration_s, g.duration_s)}%</span></div>
        <div className="kv"><b>CPU time saved</b><span>{saving(c.cpu_seconds, g.cpu_seconds)}%</span></div>
        <div className="kv"><b>Tests run</b><span>{g.tests_selected} of {c.tests_selected}</span></div>
      </div>
      {g.exit_code !== c.exit_code && <p className="err">The two runs ended with different results, so the comparison may not be fair. Check the logs.</p>}
      <div className="charts">
        {metrics.map(([title, key]) => (
          <div className="panel chart" key={key}>
            <h4>{title}</h4>
            <ResponsiveContainer width="100%" height={170}>
              <BarChart data={[{ name: "Run", Conventional: c[key], Green: g[key] }]}>
                <CartesianGrid vertical={false} stroke="#d6ded7" />
                <XAxis dataKey="name" hide />
                <YAxis width={44} />
                <Tooltip />
                <Bar dataKey="Conventional" fill={C.conventional} radius={[4, 4, 0, 0]} />
                <Bar dataKey="Green" fill={C.green} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        ))}
      </div>
      {n > 1 && (
        <div className="panel chart">
          <h4>CPU usage over time (%, all cores)</h4>
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={series}>
              <CartesianGrid stroke="#d6ded7" />
              <XAxis dataKey="t" unit="s" />
              <YAxis width={44} />
              <Tooltip />
              <Legend />
              <Line type="monotone" dataKey="conventional" name="Conventional" stroke={C.conventional} dot={false} connectNulls />
              <Line type="monotone" dataKey="green" name="Green" stroke={C.green} dot={false} connectNulls />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </>
  );
}
