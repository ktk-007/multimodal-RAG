# Getting started on Windows (step by step)

This guide assumes no prior setup. It takes about 20–30 minutes the first time, and most of that is downloads.

You can run the app in one of two ways. Pick one:

- **Option A: no Docker (recommended for a laptop).** You install Python, Node.js and Ollama.
- **Option B: Docker Desktop.** You install one program, and everything runs in containers.

---

## Option A: no Docker

### 1. Install the three tools (one time)

1. **Python 3.12:** go to https://www.python.org/downloads/, download the installer and run it.
   On the first screen, **tick "Add python.exe to PATH"**, then click *Install Now*.
2. **Node.js LTS (22.12 or newer):** go to https://nodejs.org, download the LTS installer and click through with the defaults. If you already have Node.js, check `node --version` and update older versions with `winget upgrade OpenJS.NodeJS.LTS`.
3. **Ollama** runs the AI model locally for free. Go to https://ollama.com/download, choose Windows and install it.
   Afterwards a small llama icon appears in your system tray. That means it is running.

Check that everything installed: open **PowerShell** (Start menu, type *PowerShell*) and run:

```powershell
python --version
node --version
ollama --version
```

Each command should print a version number.

### 2. Get the project

If you already have the folder (for example `C:\Projects\Multimodal RAG`), skip ahead. Otherwise:

```powershell
cd C:\Projects
git clone https://github.com/ktk-007/multimodal-RAG.git "Multimodal RAG"
```

### 3. Start it

1. Open the project folder in File Explorer.
2. Right-click **`start.ps1`** and choose **Run with PowerShell**.
   If Windows blocks it, open PowerShell in the folder and run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```

The first run:

- creates a private Python environment in `.venv` and installs packages (a few minutes)
- builds the web interface
- creates your settings file `.env`
- downloads the AI model `gemma4:e2b` (a few GB, one time only)
- starts the server and opens **http://localhost:8000** in your browser

Leave the PowerShell window open while you use the app. Press **Ctrl+C** in it to stop. To start again later, run `start.ps1` again. Later starts take only seconds.

> **16 GB of RAM or more?** Open `.env` in Notepad and change `LLM_MODEL=gemma4:e2b` to `LLM_MODEL=gemma4:e4b` for better answers.

---

## Option B: Docker Desktop

1. Install **Docker Desktop** from https://www.docker.com/products/docker-desktop/ and start it. Wait until it says *Engine running*.
2. Open PowerShell in the project folder and run:
   ```powershell
   copy .env.example .env
   docker compose up -d
   ```
3. Wait for the model download to finish. You can watch it with `docker compose logs -f ollama-pull`.
4. Open **http://localhost:8000**.

To stop, run `docker compose down`. Your documents are kept in a Docker volume.

With an NVIDIA GPU, start with `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d` instead.

---

## Using the app

### Add documents

- Click the **paperclip** next to the message box, or the **book icon** (top left) and then *Drop files or click to upload*.
- Supported files: **PDF**, images (PNG, JPG, WebP…), text and Markdown, HTML, EPUB.
- **Tip:** answers search across every document in the knowledge base. To keep unrelated sources apart (for example one company's docs vs. another's), use separate collections, as described in [EMBED_WIDGET.md](EMBED_WIDGET.md).
- To add a **web page**, open the book icon, paste a URL into *add a web page* and click **Add**.
- A progress bar shows each file being processed. A typical 50-page PDF takes well under a minute (about 12 seconds in testing on a 4-core machine). Turning on figure captioning (`CAPTION_IMAGES=true`) makes it much slower on CPU.

The app extracts the text, every **table**, every **image**, every **chart** drawn in the PDF, and every **link**.

### Ask questions

Type a question and press **Enter**. Some examples:

- "Summarise the key findings"
- "Show me the chart about quarterly sales"
- "What was revenue by region?" (shows the table)
- "Where can I read more about X?" (shows links)

In the answer:

- **Blue numbers** like `1` are citations. Click one to see the exact source: the image, the table, or a preview of the PDF page.
- Cited **charts and images** appear as thumbnails. Click to enlarge.
- Cited **tables** appear as real tables.
- Cited **links** appear as cards. Click to open.
- **N sources** lists everything the answer was based on.

The **moon or sun** icon (top right) switches between dark and light mode. The **+** icon starts a new chat.

---

## Use a free API key instead of a local model (optional)

This avoids the multi-GB model download and is faster on old laptops. The trade-off is that your questions and the matching document snippets are sent to that provider.

1. Get a free key from **Google AI Studio** (Gemini) at https://aistudio.google.com/apikey, or from **Groq** at https://console.groq.com/keys.
2. Open `.env` in Notepad and set (Gemini example):
   ```
   LLM_PROVIDER=openai
   OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
   OPENAI_API_KEY=paste-your-key-here
   LLM_MODEL=gemini-3.8-flash
   ```
   For Groq, use `OPENAI_BASE_URL=https://api.groq.com/openai/v1` and a model from their models page, such as `qwen/qwen3.8-27b`.
3. Restart `start.ps1`. Ollama is not needed in this mode.

Free tiers have rate limits and model names change over time. Check the provider's model list if you get an error.

---

## Put it on your own website

1. Protect the server: in `.env`, set `ADMIN_API_KEY=` to a long random password, then restart. The web UI will ask for this key.
2. Open **http://localhost:8000/docs**, click *Authorize*, enter the admin key, and call `GET /api/collections`. Copy the `public_key` of the `default` collection.
3. Add this to any web page:
   ```html
   <script src="http://localhost:8000/widget.js" data-key="pk_..." data-title="Ask our docs" defer></script>
   ```

For a real site, the server must be reachable from the internet. See [DEPLOYMENT.md](DEPLOYMENT.md), which includes a **free** option, and [EMBED_WIDGET.md](EMBED_WIDGET.md).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| "Model offline" badge at the top | Ollama isn't running, or the model isn't downloaded. Start Ollama from the Start menu, then run `ollama pull gemma4:e2b`. |
| `start.ps1` closes instantly | Run it from a PowerShell window to see the error: `powershell -ExecutionPolicy Bypass -File .\start.ps1` |
| `python` not found | Reinstall Python and tick "Add to PATH", then open a new PowerShell window. |
| A PDF gives "No extractable content" | It is a scanned image PDF with no text layer. Run OCR first, for example in a PDF editor, then upload again. |
| Answers are slow | Normal on CPU. Use `gemma4:e2b`, close other heavy apps, use a GPU, or switch to the free API mode. |
| UI build fails with a Vite / Node version error | Update Node.js to 22.12+ (`winget upgrade OpenJS.NodeJS.LTS`) and run `start.ps1` again. |
| Port 8000 already in use | Edit the last line of `start.ps1` and change `--port 8000` to another port, such as 8010. |
| Start over with an empty knowledge base | Stop the app and delete the `data` folder. |
