import { useRef, useState } from "react";
import { AuthError, api } from "../api";
import { Icon } from "./Icon";

const ACCEPT = ".pdf,.epub,.xps,.png,.jpg,.jpeg,.webp,.gif,.bmp,.tif,.tiff,.txt,.md,.csv,.json,.html,.htm";

export function Composer(props: {
  busy: boolean;
  onSend: (q: string) => void;
  onStop: () => void;
  onUploaded: () => void;
  onAuth: () => void;
}) {
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const ta = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);

  const submit = () => {
    if (!text.trim() || props.busy) return;
    props.onSend(text.trim());
    setText("");
    requestAnimationFrame(() => ta.current && (ta.current.style.height = "auto"));
  };

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setNote(`Uploading ${files.length} file${files.length > 1 ? "s" : ""}…`);
    try {
      const { jobs } = await api.upload(Array.from(files));
      const ids = jobs.map((j) => j.job_id).filter(Boolean) as string[];
      const bad = jobs.filter((j) => j.status === "error");
      if (bad.length) setNote(bad.map((b) => `${b.source}: ${b.error}`).join("; "));
      // poll until processed
      for (let i = 0; i < 600 && ids.length; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        const all = await api.jobs();
        const mine = all.filter((j) => ids.includes(j.id!));
        const running = mine.filter((j) => j.status === "queued" || j.status === "running");
        const failed = mine.filter((j) => j.status === "error");
        if (running.length) {
          setNote(`Processing ${running[0].source}: ${running[0].message} (${Math.round((running[0].progress || 0) * 100)}%)`);
        } else {
          setNote(
            failed.length
              ? `Failed: ${failed.map((f) => `${f.source} (${f.error})`).join(", ")}`
              : `Ready: ${mine.map((m) => m.source).join(", ")}. Ask away!`,
          );
          props.onUploaded();
          setTimeout(() => setNote(""), 6000);
          break;
        }
      }
    } catch (e: any) {
      if (e instanceof AuthError) props.onAuth();
      setNote(String(e.message || e));
    }
    if (file.current) file.current.value = "";
  };

  return (
    <div className="composer-outer">
      {note && <div className="upload-note">{note}</div>}
      <div className="composer">
        <button className="icon-btn" onClick={() => file.current?.click()} title="Add documents" aria-label="Add documents">
          <Icon name="clip" />
        </button>
        <input ref={file} type="file" multiple accept={ACCEPT} hidden onChange={(e) => upload(e.target.files)} />
        <textarea
          ref={ta}
          rows={1}
          value={text}
          placeholder="Ask anything about your documents…"
          onChange={(e) => {
            setText(e.target.value);
            e.target.style.height = "auto";
            e.target.style.height = Math.min(e.target.scrollHeight, 220) + "px";
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        {props.busy ? (
          <button className="send" onClick={props.onStop} title="Stop" aria-label="Stop">
            <Icon name="stop" />
          </button>
        ) : (
          <button className="send" onClick={submit} disabled={!text.trim()} title="Send" aria-label="Send">
            <Icon name="send" />
          </button>
        )}
      </div>
    </div>
  );
}
