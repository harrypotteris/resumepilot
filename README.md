# ResumePilot

A Chrome extension and a FastAPI backend that fill in job application forms from your resume. The extension scans the form, the backend retrieves the most relevant parts of your resume and asks an LLM for answers, and the extension fills the fields. The same retrieval is also exposed as an MCP tool.

Tested on Workday application forms.

## How it works

1. **Extension** (`content.js`, `scanner.js`): scans the page for form fields (text, textarea, select, radio groups, custom dropdowns) and sends them to the backend.
2. **Backend `POST /fill`** (`backend/main.py`): for each field, retrieves the most similar resume chunks, then asks an NVIDIA-hosted LLM to answer using only those chunks. Sensitive or legal fields (gender, ethnicity, visa, salary and similar) are always left blank.
3. **Retrieval** (`backend/rag.py`): your resume LaTeX is cleaned to plain text, split into chunks, embedded locally with `BAAI/bge-small-en-v1.5` (via `fastembed`), and searched by cosine similarity.
4. **MCP server** (`mcp_server/`): exposes the retrieval as the tool `retrieve_resume_facts`.

## Project structure

```
resumepilot/
  manifest.json, background.js, content.js, scanner.js, popup.html, popup.js   Chrome extension
  backend/
    main.py        FastAPI app: /fill, /retrieve, /health
    rag.py         LaTeX cleaning, chunking, local embeddings, search
    llm.py
    resume.txt     your resume LaTeX (not committed)
    index.json     generated embedding index (not committed)
    .env           API settings (not committed)
  mcp_server/
    resumepilot_mcp_server.py        MCP server with retries
    test_resumepilot_mcp_server.py   pytest tests
```

## Backend setup

Requires Python 3.11 or newer.

```bash
pip install fastapi uvicorn numpy pydantic openai python-dotenv fastembed httpx pytest "mcp[cli]<2"
```

The `mcp<2` pin is needed: the MCP server uses the `FastMCP` API from mcp 1.x.

1. Create `backend/.env`:

   ```
   NVIDIA_API_KEY=your-key
   NVIDIA_MODEL=chat-model-id
   ```

   Both are used only by `/fill` (the chat step). Pick a chat model your key can access from https://build.nvidia.com. Embeddings run locally, so no embedding model or key is needed.

2. Put your resume LaTeX in `backend/resume.txt`. It expects a template with `\section`, `\resumeSubheading`, `\resumeProject` and `\resumeItem`. `rag.py` converts these to plain text sections.

3. Build the index (the first run downloads the embedding model, about 67 MB):

   ```bash
   cd backend
   python rag.py build
   python rag.py "programming languages"   # quick test: prints the top 3 chunks
   ```

4. Start the backend:

   ```bash
   python -m uvicorn main:app --reload
   ```

   Open http://127.0.0.1:8000/docs to try the routes.

## Chrome extension setup

1. Open `chrome://extensions` and turn on Developer mode.
2. Click **Load unpacked** and select the project root folder (the one containing `manifest.json`).
3. Open a job application page, start the extension from its popup, and review the filled fields before submitting.

The extension talks to the backend running locally, so keep the backend running while you use it.

## API

| Route | Method | Purpose |
|---|---|---|
| `/fill` | POST | Takes `{"url", "fields"}` and returns answers with confidence scores |
| `/retrieve` | POST | Takes `{"query", "top_k"}` (top_k 1 to 20) and returns `[{"text", "score"}]` |
| `/health` | GET | Returns `{"ok": true}` |

## MCP server

`mcp_server/resumepilot_mcp_server.py` exposes resume retrieval as one MCP tool, `retrieve_resume_facts(query, top_k)`. It calls the backend's `POST /retrieve` over HTTP and adds:

- input validation (non-empty query, `top_k` between 1 and 20)
- retries with exponential backoff for timeouts, connection errors, 429 and 5xx responses
- no retry for other 4xx errors, which are the caller's fault
- readable error messages returned to the MCP client

Settings can be changed with environment variables: `RESUMEPILOT_URL`, `RESUMEPILOT_RETRIEVE_PATH`, `RESUMEPILOT_MAX_ATTEMPTS`, `RESUMEPILOT_BASE_DELAY` and `RESUMEPILOT_TIMEOUT`.

### Run it

```bash
# terminal 1: the backend
cd backend
python -m uvicorn main:app

# terminal 2: the MCP Inspector
cd mcp_server
npx @modelcontextprotocol/inspector python resumepilot_mcp_server.py
```

In the Inspector, click Connect, open Tools, and run `retrieve_resume_facts` with a query such as "programming languages". To see the error handling, stop the backend and run the tool again. It retries three times and then returns a "Backend unavailable after 3 attempts" error. Start the backend again and the same server works without a restart.

Use `python`, not `mcp dev`, to launch the Inspector: `mcp dev` builds a fresh environment through `uv` and may install mcp 2.x.

### Tests

```bash
cd mcp_server
pytest -q
```

The six tests use a mocked backend and cover success on the first try, recovery after transient 503 errors, giving up after the maximum attempts, retrying network errors, no retry on a 422, and invalid JSON.

## Privacy

`resume.txt`, `index.json` and `.env` hold personal data and keys, and they are listed in `.gitignore`. Embeddings are computed on your machine. Only the form fields and the retrieved resume chunks are sent to the LLM when you use `/fill`.

## Notes

- If you change `resume.txt`, run `python rag.py build` again.
- The embedding model is the one used to build the index. Changing it later means rebuilding the index.
