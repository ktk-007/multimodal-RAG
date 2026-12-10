import { useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Source } from "../api";
import type { Msg } from "../App";
import { Icon } from "./Icon";
import type { ViewerTarget } from "./Viewer";

const CITE = /\[(\d{1,3})\](?!\()/g;

function where(s: Source) {
  const name = s.doc_title || s.source;
  return s.page ? `${name} · p.${s.page}` : name;
}

function host(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export function Answer({ msg, onOpen }: { msg: Msg; onOpen: (t: ViewerTarget) => void }) {
  const [showAll, setShowAll] = useState(false);
  const sources = msg.sources || [];
  const byN = useMemo(() => new Map(sources.map((s) => [s.n, s])), [sources]);
  const cited = new Set(msg.cited || []);
  const done = !msg.pending;

  // Turn [3] into a link the markdown renderer can style as a citation chip.
  const md = msg.content.replace(CITE, (m, n) => (byN.has(Number(n)) ? `[${n}](#cite-${n})` : m));

  const images = sources
    .filter((s) => s.kind === "image" && s.asset_url)
    .sort((a, b) => Number(cited.has(b.n)) - Number(cited.has(a.n)));
  const tables = sources.filter((s) => s.kind === "table" && cited.has(s.n));
  const links = sources.filter((s) => s.kind === "link" && cited.has(s.n));

  const open = (s: Source) => onOpen({ source: s });

  return (
    <div className="answer">
      {msg.pending && !msg.content && <div className="typing"><span /><span /><span /></div>}
      <div className="markdown">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            a: ({ href, children, ...rest }) => {
              if (href?.startsWith("#cite-")) {
                const s = byN.get(Number(href.slice(6)));
                return (
                  <button className={`cite k-${s?.kind}`} title={s ? where(s) : ""} onClick={() => s && open(s)}>
                    {children}
                  </button>
                );
              }
              return (
                <a href={href} target="_blank" rel="noopener noreferrer" {...rest}>
                  {children}
                </a>
              );
            },
          }}
        >
          {md}
        </ReactMarkdown>
      </div>

      {msg.error && <div className="error">{msg.error}</div>}

      {done && images.length > 0 && (
        <div className="gallery">
          {images.map((s) => (
            <figure key={s.id} onClick={() => open(s)} className={cited.has(s.n) ? "cited" : ""}>
              <img src={s.asset_url} alt={s.meta.caption || "Figure"} loading="lazy" />
              <figcaption>
                <b>[{s.n}]</b> {s.meta.caption || where(s)}
              </figcaption>
            </figure>
          ))}
        </div>
      )}

      {done &&
        tables.map((s) => (
          <div key={s.id} className="table-card">
            <div className="card-head">
              <Icon name="table" size={15} />
              <span>
                <b>[{s.n}]</b> {s.meta.caption || "Table"} <span className="muted">— {where(s)}</span>
              </span>
            </div>
            <div className="table-scroll" dangerouslySetInnerHTML={{ __html: s.content }} />
          </div>
        ))}

      {done && links.length > 0 && (
        <div className="links">
          {links.map((s) => (
            <a key={s.id} className="link-card" href={s.content} target="_blank" rel="noopener noreferrer">
              <Icon name="globe" size={16} />
              <span className="link-text">
                <span className="link-title">{s.meta.anchor || s.content}</span>
                <span className="muted small">{host(s.content)}</span>
              </span>
              <Icon name="external" size={14} />
            </a>
          ))}
        </div>
      )}

      {done && sources.length > 0 && (
        <div className="sources">
          <button className="sources-toggle" onClick={() => setShowAll(!showAll)}>
            {sources.length} sources {showAll ? "▴" : "▾"}
          </button>
          {showAll && (
            <ol className="source-list">
              {sources.map((s) => (
                <li key={s.id} onClick={() => (s.kind === "link" ? window.open(s.content, "_blank") : open(s))}>
                  <span className={`badge k-${s.kind}`}>{s.n}</span>
                  <Icon name={s.kind === "text" ? "file" : s.kind} size={14} />
                  <span className="src-where">{where(s)}</span>
                  <span className="src-snippet muted">{s.text.replace(/\s+/g, " ").slice(0, 110)}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}
