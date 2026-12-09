/*!
 * Multimodal RAG chat widget, by KTK.
 * Embed on any site:
 *   <script src="https://YOUR-SERVER/widget.js" data-key="pk_..." defer></script>
 * Optional attributes: data-title, data-color, data-position="left|right", data-open="true"
 */
(function () {
  "use strict";
  var script = document.currentScript || document.querySelector('script[src*="widget.js"][data-key]');
  if (!script || window.__mmragWidget) return;
  window.__mmragWidget = true;

  var BASE = new URL(script.src, location.href).origin;
  var KEY = script.getAttribute("data-key") || "";
  var POS = script.getAttribute("data-position") === "left" ? "left" : "right";
  var cfg = {
    app_name: script.getAttribute("data-title") || "Ask our docs",
    primary_color: script.getAttribute("data-color") || "#4f46e5",
    welcome: "Hi! Ask me anything about our documentation.",
    placeholder: "Ask a question…",
    logo_url: "",
  };
  var history = [];
  var busy = false;

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function safeUrl(u) {
    try {
      var x = new URL(u, BASE);
      return x.protocol === "http:" || x.protocol === "https:" ? x.href : "#";
    } catch (e) {
      return "#";
    }
  }
  // Tiny, safe markdown: escape first, then add a few inline/block formats.
  function md(text, valid) {
    var lines = esc(text).split(/\n/);
    var out = [], list = null;
    lines.forEach(function (l) {
      var m = l.match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/);
      if (m) {
        if (!list) { list = []; }
        list.push("<li>" + inline(m[1]) + "</li>");
        return;
      }
      if (list) { out.push("<ul>" + list.join("") + "</ul>"); list = null; }
      var h = l.match(/^#{1,4}\s+(.*)$/);
      if (h) out.push("<p><b>" + inline(h[1]) + "</b></p>");
      else if (l.trim()) out.push("<p>" + inline(l) + "</p>");
    });
    if (list) out.push("<ul>" + list.join("") + "</ul>");
    return out.join("");
    function inline(s) {
      return s
        .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
        .replace(/(^|[\s(])[_*]([^_*\s][^_*]*?)[_*](?=[\s).,!?:;]|$)/g, "$1<i>$2</i>")
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, function (_, t, u) {
          return '<a href="' + safeUrl(u.replace(/&amp;/g, "&")) + '" target="_blank" rel="noopener">' + t + "</a>";
        })
        .replace(/\[(\d{1,3})\]/g, function (m, n) {
          return valid[n] ? '<button class="cite" data-n="' + n + '">' + n + "</button>" : m;
        });
    }
  }

  var host = document.createElement("div");
  host.style.cssText = "position:fixed;bottom:20px;" + POS + ":20px;z-index:2147483000;";
  document.body.appendChild(host);
  var root = host.attachShadow({ mode: "open" });

  function css() {
    var c = cfg.primary_color;
    return (
      ":host{all:initial}*{box-sizing:border-box;font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}" +
      ".fab{width:56px;height:56px;border-radius:50%;border:0;background:" + c + ";color:#fff;cursor:pointer;box-shadow:0 6px 24px rgba(0,0,0,.25);display:grid;place-items:center}" +
      ".panel{position:absolute;bottom:70px;" + POS + ":0;width:min(400px,calc(100vw - 32px));height:min(620px,calc(100vh - 110px));background:#fff;color:#1d1d1f;border-radius:16px;box-shadow:0 12px 48px rgba(0,0,0,.25);display:none;flex-direction:column;overflow:hidden;font-size:14.5px;line-height:1.55}" +
      ".panel.open{display:flex}" +
      ".head{display:flex;align-items:center;gap:10px;padding:12px 14px;background:" + c + ";color:#fff}" +
      ".head img{width:26px;height:26px;border-radius:6px}.head b{flex:1}.x{background:transparent;border:0;color:#fff;font-size:20px;cursor:pointer}" +
      ".body{flex:1;overflow-y:auto;padding:14px}" +
      ".m{margin:10px 0}.u{display:flex;justify-content:flex-end}.u span{background:#f1f1f3;padding:8px 13px;border-radius:16px;max-width:85%;white-space:pre-wrap}" +
      ".a p{margin:.35em 0}.a ul{margin:.35em 0;padding-left:20px}.a code{background:#f3f3f5;padding:0 4px;border-radius:4px}.a a{color:" + c + "}" +
      ".cite{border:0;background:#eef;color:" + c + ";font-size:11px;font-weight:700;border-radius:5px;padding:0 5px;cursor:pointer;vertical-align:1px}" +
      ".imgs{display:grid;grid-template-columns:repeat(2,1fr);gap:6px;margin:8px 0}.imgs a{display:block;border:1px solid #e5e5e8;border-radius:10px;overflow:hidden;background:#fff}.imgs img{width:100%;height:100px;object-fit:contain;display:block}" +
      ".tbl{border:1px solid #e5e5e8;border-radius:10px;overflow:auto;max-height:240px;margin:8px 0;font-size:12.5px}.tbl table{border-collapse:collapse;width:100%}.tbl th,.tbl td{border:1px solid #eee;padding:4px 7px;text-align:left}.tbl th{background:#f6f6f7}" +
      ".lnk{display:block;border:1px solid #e5e5e8;border-radius:10px;padding:7px 10px;margin:6px 0;color:#1d1d1f;text-decoration:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.lnk:hover{background:#f6f6f7}" +
      ".src{font-size:12px;color:#6b6b73;margin-top:6px}" +
      ".foot{display:flex;gap:6px;padding:10px;border-top:1px solid #eee}.foot textarea{flex:1;resize:none;border:1px solid #e5e5e8;border-radius:12px;padding:8px 10px;font-size:14px;outline:0;max-height:100px}" +
      ".foot button{border:0;background:" + c + ";color:#fff;border-radius:12px;padding:0 14px;cursor:pointer}.foot button:disabled{opacity:.5}" +
      ".dots span{display:inline-block;width:6px;height:6px;margin-right:4px;border-radius:50%;background:#999;animation:b 1.2s infinite}.dots span:nth-child(2){animation-delay:.15s}.dots span:nth-child(3){animation-delay:.3s}@keyframes b{40%{opacity:1}0%,80%,100%{opacity:.25}}" +
      ".err{color:#c33;font-size:13px}"
    );
  }

  function render() {
    root.innerHTML =
      "<style>" + css() + "</style>" +
      '<div class="panel" part="panel"><div class="head">' +
      (cfg.logo_url ? '<img src="' + esc(safeUrl(cfg.logo_url)) + '" alt="">' : "") +
      "<b>" + esc(cfg.app_name) + '</b><button class="x" aria-label="Close">×</button></div>' +
      '<div class="body"><div class="m a"><p>' + esc(cfg.welcome) + "</p></div></div>" +
      '<div class="foot"><textarea rows="1" placeholder="' + esc(cfg.placeholder) + '"></textarea><button>Send</button></div></div>' +
      '<button class="fab" aria-label="Open chat"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z"/></svg></button>';
    var panel = root.querySelector(".panel");
    root.querySelector(".fab").onclick = function () {
      panel.classList.toggle("open");
      if (panel.classList.contains("open")) root.querySelector("textarea").focus();
    };
    root.querySelector(".x").onclick = function () { panel.classList.remove("open"); };
    var ta = root.querySelector("textarea");
    var btn = root.querySelector(".foot button");
    btn.onclick = function () { send(ta, btn); };
    ta.onkeydown = function (e) {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(ta, btn); }
    };
    if (script.getAttribute("data-open") === "true") panel.classList.add("open");
  }

  function add(cls, html) {
    var body = root.querySelector(".body");
    var d = document.createElement("div");
    d.className = "m " + cls;
    d.innerHTML = html;
    body.appendChild(d);
    body.scrollTop = body.scrollHeight;
    return d;
  }

  function extras(sources, cited) {
    var set = {}; cited.forEach(function (n) { set[n] = 1; });
    var html = "";
    var imgs = sources.filter(function (s) { return s.kind === "image" && s.asset_url; });
    if (imgs.length) {
      html += '<div class="imgs">' + imgs.slice(0, 4).map(function (s) {
        var u = safeUrl(BASE + s.asset_url);
        return '<a href="' + esc(u) + '" target="_blank" rel="noopener" title="' + esc((s.meta && s.meta.caption) || "") + '"><img src="' + esc(u) + '" alt=""></a>';
      }).join("") + "</div>";
    }
    sources.forEach(function (s) {
      if (!set[s.n]) return;
      if (s.kind === "table") html += '<div class="tbl">' + s.content + "</div>"; // server-generated, cells escaped
      if (s.kind === "link") html += '<a class="lnk" target="_blank" rel="noopener" href="' + esc(safeUrl(s.content)) + '">🔗 ' + esc((s.meta && s.meta.anchor) || s.content) + "</a>";
    });
    var docs = {};
    sources.forEach(function (s) { if (set[s.n]) docs[(s.doc_title || s.source) + (s.page ? " p." + s.page : "")] = 1; });
    var names = Object.keys(docs);
    if (names.length) html += '<div class="src">Sources: ' + esc(names.join(" · ")) + "</div>";
    return html;
  }

  function send(ta, btn) {
    var q = ta.value.trim();
    if (!q || busy) return;
    busy = true; btn.disabled = true; ta.value = "";
    add("u", "<span>" + esc(q) + "</span>");
    var el = add("a", '<div class="dots"><span></span><span></span><span></span></div>');
    var text = "", sources = [], valid = {};
    fetch(BASE + "/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": KEY },
      body: JSON.stringify({ question: q, history: history.slice(-6) }),
    })
      .then(function (r) {
        if (!r.ok || !r.body) throw new Error(r.status === 429 ? "Too many questions, please wait a moment." : "The assistant is unavailable right now.");
        var reader = r.body.getReader(), dec = new TextDecoder(), buf = "";
        function pump() {
          return reader.read().then(function (res) {
            if (res.done) return;
            buf += dec.decode(res.value, { stream: true });
            var i;
            while ((i = buf.indexOf("\n\n")) >= 0) {
              var line = buf.slice(0, i).trim(); buf = buf.slice(i + 2);
              if (line.indexOf("data:") !== 0) continue;
              var ev = JSON.parse(line.slice(5));
              if (ev.type === "sources") { sources = ev.sources; sources.forEach(function (s) { valid[s.n] = s; }); }
              else if (ev.type === "token") { text += ev.text; el.innerHTML = md(text, valid); }
              else if (ev.type === "error") { el.innerHTML += '<p class="err">' + esc(ev.message) + "</p>"; }
              else if (ev.type === "done") { el.innerHTML = md(text, valid) + extras(sources, ev.cited || []); }
              root.querySelector(".body").scrollTop = 1e9;
            }
            return pump();
          });
        }
        return pump();
      })
      .catch(function (e) { el.innerHTML = '<p class="err">' + esc(e.message) + "</p>"; })
      .then(function () {
        history.push({ role: "user", content: q }, { role: "assistant", content: text });
        busy = false; btn.disabled = false; ta.focus();
        Array.prototype.forEach.call(el.querySelectorAll(".cite"), function (b) {
          var s = valid[b.getAttribute("data-n")];
          if (!s) return;
          b.title = (s.doc_title || s.source) + (s.page ? " p." + s.page : "");
          b.onclick = function () {
            var u = s.kind === "link" ? s.content : s.asset_url ? BASE + s.asset_url : s.page_url ? BASE + s.page_url : s.source_type === "web" ? s.source : "";
            if (u) window.open(safeUrl(u), "_blank", "noopener");
          };
        });
      });
  }

  fetch(BASE + "/api/config", { headers: { "X-API-Key": KEY } })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (c) {
      if (c && c.brand) {
        ["app_name", "primary_color", "welcome", "placeholder", "logo_url"].forEach(function (k) {
          if (c.brand[k] && !(k === "app_name" && script.getAttribute("data-title")) && !(k === "primary_color" && script.getAttribute("data-color"))) cfg[k] = c.brand[k];
        });
      }
    })
    .catch(function () {})
    .then(render);
})();
