import { useCallback, useEffect, useRef, useState } from "react";
import { AuthError, api, chat, getKey, setKey, type Health, type Source } from "./api";
import { Answer } from "./components/Answer";
import { Composer } from "./components/Composer";
import { Library } from "./components/Library";
import { Icon } from "./components/Icon";
import { Viewer, type ViewerTarget } from "./components/Viewer";

export interface Msg {
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
  cited?: number[];
  error?: string;
  pending?: boolean;
}

const SUGGESTIONS = [
  "Summarise the key findings",
  "Show me the charts about sales",
  "What tables are in these documents?",
  "Which links are referenced?",
];

export default function App() {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "light");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [busy, setBusy] = useState(false);
  const [libOpen, setLibOpen] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [appName, setAppName] = useState("Multimodal RAG");
  const [needKey, setNeedKey] = useState(false);
  const [viewer, setViewer] = useState<ViewerTarget | null>(null);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);

  const refreshHealth = useCallback(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
    api
      .config()
      .then((c) => {
        setAppName(c.brand.app_name || "Multimodal RAG");
        document.documentElement.style.setProperty("--accent", c.brand.primary_color || "#4f46e5");
        document.title = c.brand.app_name || document.title;
        setNeedKey(false);
      })
      .catch((e) => e instanceof AuthError && setNeedKey(true));
  }, []);

  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [msgs]);

  const send = async (question: string) => {
    if (!question.trim() || busy) return;
    const history = msgs.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content }));
    setMsgs((m) => [...m, { role: "user", content: question }, { role: "assistant", content: "", pending: true }]);
    setBusy(true);
    const ctrl = new AbortController();
    abort.current = ctrl;
    const patch = (f: (m: Msg) => Msg) =>
      setMsgs((all) => {
        const copy = all.slice();
        copy[copy.length - 1] = f(copy[copy.length - 1]);
        return copy;
      });
    try {
      await chat(
        question,
        history,
        (e) => {
          if (e.type === "sources") patch((m) => ({ ...m, sources: e.sources }));
          else if (e.type === "token") patch((m) => ({ ...m, content: m.content + e.text }));
          else if (e.type === "done") patch((m) => ({ ...m, cited: e.cited, pending: false }));
          else if (e.type === "error") patch((m) => ({ ...m, error: e.message, pending: false }));
        },
        ctrl.signal,
      );
    } catch (err: any) {
      if (err instanceof AuthError) setNeedKey(true);
      if (err?.name !== "AbortError") patch((m) => ({ ...m, error: String(err.message || err), pending: false }));
    } finally {
      patch((m) => ({ ...m, pending: false }));
      setBusy(false);
      abort.current = null;
    }
  };

  const empty = msgs.length === 0;

  return (
    <div className="app">
      <header className="topbar">
        <button className="icon-btn" onClick={() => setLibOpen(true)} title="Documents" aria-label="Open documents">
          <Icon name="library" />
        </button>
        <span className="brand">{appName}</span>
        {health && !health.llm.ok && (
          <span className="pill warn" title={health.llm.error || ""}>
            Model offline
          </span>
        )}
        <div className="spacer" />
        {!empty && (
          <button className="icon-btn" onClick={() => setMsgs([])} title="New chat" aria-label="New chat">
            <Icon name="plus" />
          </button>
        )}
        <button
          className="icon-btn"
          onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          title={theme === "dark" ? "Light mode" : "Dark mode"}
          aria-label="Toggle dark mode"
        >
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
      </header>

      <main className={empty ? "thread empty" : "thread"}>
        {empty ? (
          <div className="welcome">
            <h1>What would you like to know?</h1>
            <p className="muted">
              Ask about your documents. Answers can include text, tables, charts, images and links, each with its
              source.
            </p>
            {health && health.items === 0 && (
              <button className="ghost" onClick={() => setLibOpen(true)}>
                <Icon name="upload" /> Add your first document
              </button>
            )}
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} onClick={() => send(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="messages">
            {msgs.map((m, i) =>
              m.role === "user" ? (
                <div key={i} className="msg user">
                  <div className="bubble">{m.content}</div>
                </div>
              ) : (
                <div key={i} className="msg assistant">
                  <Answer msg={m} onOpen={setViewer} />
                </div>
              ),
            )}
            <div ref={bottom} />
          </div>
        )}
      </main>

      <footer className="composer-wrap">
        <Composer
          busy={busy}
          onSend={send}
          onStop={() => abort.current?.abort()}
          onUploaded={refreshHealth}
          onAuth={() => setNeedKey(true)}
        />
        <p className="fineprint">Answers are generated from your documents and can contain mistakes. Check the sources.</p>
      </footer>

      {libOpen && <Library onClose={() => setLibOpen(false)} onChange={refreshHealth} onAuth={() => setNeedKey(true)} />}
      {viewer && <Viewer target={viewer} onClose={() => setViewer(null)} />}
      {needKey && (
        <KeyDialog
          onSave={(k) => {
            setKey(k);
            refreshHealth();
          }}
        />
      )}
    </div>
  );
}

function KeyDialog({ onSave }: { onSave: (k: string) => void }) {
  const [v, setV] = useState(getKey());
  return (
    <div className="overlay">
      <form
        className="dialog"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(v.trim());
        }}
      >
        <h3>API key required</h3>
        <p className="muted">This server is protected. Enter the admin key (ADMIN_API_KEY) to continue.</p>
        <input autoFocus type="password" value={v} onChange={(e) => setV(e.target.value)} placeholder="API key" />
        <button className="primary" type="submit">
          Continue
        </button>
      </form>
    </div>
  );
}
