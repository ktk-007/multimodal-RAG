import { useCallback, useEffect, useRef, useState } from "react";
import { AuthError, api, type Doc, type Job } from "../api";
import { Icon } from "./Icon";

export function Library({ onClose, onChange, onAuth }: { onClose: () => void; onChange: () => void; onAuth: () => void }) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [url, setUrl] = useState("");
  const [err, setErr] = useState("");
  const [drag, setDrag] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const [d, j] = await Promise.all([api.documents(), api.jobs()]);
      setDocs(d);
      setJobs(j.filter((x) => x.status !== "done").slice(0, 8));
      return j.some((x) => x.status === "queued" || x.status === "running");
    } catch (e: any) {
      if (e instanceof AuthError) onAuth();
      setErr(String(e.message || e));
      return false;
    }
  }, [onAuth]);

  useEffect(() => {
    let alive = true;
    let wasActive = false;
    const tick = async () => {
      const active = await load();
      if (wasActive && !active) onChange();
      wasActive = active;
      if (alive) setTimeout(tick, active ? 1500 : 6000);
    };
    tick();
    return () => {
      alive = false;
    };
  }, [load, onChange]);

  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);

  const run = async (p: Promise<unknown>) => {
    setErr("");
    try {
      await p;
      await load();
    } catch (e: any) {
      if (e instanceof AuthError) onAuth();
      setErr(String(e.message || e));
    }
  };

  const total = (d: Doc) => Object.entries(d.counts);

  return (
    <div className="overlay left" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <h3>Documents</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <Icon name="close" />
          </button>
        </div>

        <div
          className={drag ? "dropzone over" : "dropzone"}
          onClick={() => file.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            run(api.upload(Array.from(e.dataTransfer.files)));
          }}
        >
          <Icon name="upload" size={22} />
          <span>Drop files or click to upload</span>
          <span className="muted small">PDF, images, text, HTML</span>
          <input ref={file} type="file" multiple hidden onChange={(e) => e.target.files && run(api.upload(Array.from(e.target.files)))} />
        </div>

        <form
          className="url-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (url.trim()) run(api.addUrl(url.trim()).then(() => setUrl("")));
          }}
        >
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://… add a web page" />
          <button className="primary" type="submit" disabled={!url.trim()}>
            Add
          </button>
        </form>
        {err && <div className="error">{err}</div>}

        {jobs.length > 0 && (
          <ul className="jobs">
            {jobs.map((j) => (
              <li key={j.id}>
                <span className="ellipsis">{j.source}</span>
                {j.status === "error" ? (
                  <span className="error small">{j.error}</span>
                ) : (
                  <span className="muted small">
                    {j.message} · {Math.round((j.progress || 0) * 100)}%
                  </span>
                )}
                {j.status !== "error" && (
                  <div className="bar">
                    <div style={{ width: `${Math.round((j.progress || 0) * 100)}%` }} />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}

        <ul className="docs">
          {docs.length === 0 && <li className="muted">No documents yet.</li>}
          {docs.map((d) => (
            <li key={d.id}>
              <Icon name={d.source_type === "web" ? "globe" : d.source_type === "image" ? "image" : "file"} />
              <div className="doc-info">
                <span className="ellipsis" title={d.source}>
                  {d.title}
                </span>
                <span className="muted small">
                  {total(d)
                    .map(([k, v]) => `${v} ${k}${v === 1 ? "" : "s"}`)
                    .join(" · ")}
                </span>
              </div>
              <button
                className="icon-btn danger"
                title="Delete"
                aria-label={`Delete ${d.title}`}
                onClick={() => confirm(`Delete "${d.title}"?`) && run(api.deleteDocument(d.id).then(onChange))}
              >
                <Icon name="trash" size={16} />
              </button>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
