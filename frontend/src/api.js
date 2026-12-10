async function j(r) {
  if (!r.ok) {
    let m = r.statusText;
    try { m = (await r.json()).detail || m; } catch { /* keep statusText */ }
    throw new Error(typeof m === "string" ? m : JSON.stringify(m));
  }
  return r.json();
}
const post = (url, body) =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) }).then(j);

export const api = {
  projects: () => fetch("/api/projects").then(j),
  project: (id) => fetch(`/api/projects/${id}`).then(j),
  createRepo: (b) => post("/api/projects", b),
  upload: (name, file) => {
    const f = new FormData();
    f.append("name", name);
    f.append("file", file);
    return fetch("/api/projects/upload", { method: "POST", body: f }).then(j);
  },
  remove: (id) => fetch(`/api/projects/${id}`, { method: "DELETE" }).then(j),
  check: (id) => fetch(`/api/projects/${id}/check`).then(j),
  sync: (id) => post(`/api/projects/${id}/sync`),
  history: (id) => fetch(`/api/projects/${id}/history?limit=10`).then(j),
  backfill: (id, b) => post(`/api/projects/${id}/backfill`, b),
  settings: (id, b) => post(`/api/projects/${id}/settings`, b),
  analyze: (id, b) => post(`/api/projects/${id}/analyze`, b),
  runs: (id) => fetch(`/api/projects/${id}/runs`).then(j),
  startRuns: (id, b) => post(`/api/projects/${id}/runs`, b),
};
