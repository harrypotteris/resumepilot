# ResumePilot

A Chrome extension and a FastAPI backend that fill in job application forms from your resume. The extension scans the form, the backend retrieves the most relevant parts of your resume and asks an LLM for answers, and the extension fills the fields. The same retrieval is also exposed as an MCP tool. The backend runs locally or on Azure App Service, protected by an API key.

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
    llm.py         quick test of the NVIDIA chat model
    requirements.txt
    resume.txt     your resume LaTeX (not committed)
    index.json     generated embedding index (not committed)
    .env           API settings (not committed)
  mcp_server/
    resumepilot_mcp_server.py        MCP server with retries
    test_resumepilot_mcp_server.py   pytest tests
  deploy-appservice.ps1              Azure App Service deployment
  deploy.ps1, backend/Dockerfile     container deployment (not yet tested)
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

By default the extension talks to `http://localhost:8000`, so keep the local backend running while you use it. To use a deployed backend, see below.

## Deploy to Azure App Service

Needs the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), an Azure subscription, `backend/.env` and `backend/resume.txt`.

```powershell
az login
.\deploy-appservice.ps1 -AppName your-unique-name -Location eastasia
```

The script creates a Linux App Service (B1 plan, Python 3.12), stores the settings, uploads the backend and prints the URL and API key. Choose a region your subscription allows.

Keep the app from idling:

```powershell
az webapp config set -n your-unique-name -g resumepilot-web-rg --always-on true
```

Point the extension at it: open the extension's service worker console from `chrome://extensions` and run

```js
chrome.storage.local.set({ backendUrl: 'https://YOUR-URL', apiKey: 'YOUR-KEY' })
```

`chrome.storage.local.clear()` switches back to the local backend.

Troubleshooting:

- **Upload returns 504:** the build may still be running. Check `az webapp log deployment show -n your-unique-name -g resumepilot-web-rg`.
- **`/fill` returns 404 from the model:** your key cannot use that model. Change the `NVIDIA_MODEL` app setting.
- **Region blocked (`RequestDisallowedByAzure`):** pick another `-Location`.

The plan is billed while it exists, even if the app is stopped. Remove everything with `az group delete -n resumepilot-web-rg`.

## API

When `APP_KEY` is set, `/fill` and `/retrieve` require it in the `X-API-Key` header.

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

Settings can be changed with environment variables: `RESUMEPILOT_URL`, `RESUMEPILOT_RETRIEVE_PATH`, `RESUMEPILOT_MAX_ATTEMPTS`, `RESUMEPILOT_BASE_DELAY`, `RESUMEPILOT_TIMEOUT` and `RESUMEPILOT_API_KEY` (needed for a deployed backend).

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

`resume.txt`, `index.json` and `.env` hold personal data and keys, and they are listed in `.gitignore`. Embeddings are computed by the backend, not by an external API. When you use `/fill`, only the form fields and the retrieved resume chunks are sent to the LLM.

If you deploy to Azure, `resume.txt` is uploaded to your App Service and the index is built there. API keys are stored as app settings. Model answers are not logged unless `LOG_ANSWERS=1`.

## Notes

- If you change `resume.txt`, run `python rag.py build` again.
- The embedding model is the one used to build the index. Changing it later means rebuilding the index.
