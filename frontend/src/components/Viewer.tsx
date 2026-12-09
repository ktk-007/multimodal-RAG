import { useEffect } from "react";
import type { Source } from "../api";
import { Icon } from "./Icon";

export interface ViewerTarget {
  source: Source;
}

export function Viewer({ target, onClose }: { target: ViewerTarget; onClose: () => void }) {
  const s = target.source;
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);

  const isWeb = s.source_type === "web";
  return (
    <div className="overlay" onClick={onClose}>
      <div className="viewer" onClick={(e) => e.stopPropagation()}>
        <div className="viewer-head">
          <span className="badge">{s.n}</span>
          <div className="viewer-title">
            <b>{s.doc_title || s.source}</b>
            <span className="muted small">
              {s.kind}
              {s.page ? ` · page ${s.page}` : ""}
            </span>
          </div>
          {isWeb && (
            <a className="icon-btn" href={s.source} target="_blank" rel="noopener noreferrer" title="Open page">
              <Icon name="external" />
            </a>
          )}
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <Icon name="close" />
          </button>
        </div>
        <div className="viewer-body">
          {s.kind === "image" && s.asset_url && <img className="viewer-img" src={s.asset_url} alt={s.meta.caption || ""} />}
          {s.kind === "table" && <div className="table-scroll" dangerouslySetInnerHTML={{ __html: s.content }} />}
          {s.kind === "link" && (
            <a href={s.content} target="_blank" rel="noopener noreferrer">
              {s.content}
            </a>
          )}
          {s.meta.description && <p>{s.meta.description}</p>}
          {s.kind === "text" && <blockquote className="quote">{s.text}</blockquote>}
          {s.kind !== "text" && s.meta.caption && <p className="muted">{s.meta.caption}</p>}
          {s.page_url && (
            <details open={s.kind === "text"}>
              <summary>Page {s.page} preview</summary>
              <img className="viewer-page" src={s.page_url} alt={`Page ${s.page}`} loading="lazy" />
            </details>
          )}
        </div>
      </div>
    </div>
  );
}
