## MCP server

`mcp_server/resumepilot_mcp_server.py` exposes ResumePilot's resume retrieval as an MCP tool, `retrieve_resume_facts(query, top_k)`. It calls the backend's `POST /retrieve` route over HTTP with:

- input validation (non-empty query, `top_k` between 1 and 20)
- retries with exponential backoff for timeouts, connection errors, 429 and 5xx
- no retry for other 4xx errors, which are the caller's fault
- readable error messages returned to the MCP client

### Setup

```bash
pip install fastembed httpx pytest "mcp[cli]<2"
```

The `<2` pin is needed: the server uses the `FastMCP` API from mcp 1.x.

1. Create `backend/.env` with `NVIDIA_API_KEY` and `NVIDIA_MODEL` (used only by `/fill`).
2. Put your resume LaTeX in `backend/resume.txt`.
3. Build the index (embeddings run locally with `BAAI/bge-small-en-v1.5`, so no embedding API key is needed):

```bash
cd backend
python rag.py build
```

### Run

```bash
# terminal 1
cd backend
python -m uvicorn main:app

# terminal 2
cd mcp_server
npx @modelcontextprotocol/inspector python resumepilot_mcp_server.py
```

In the Inspector, connect, open Tools, and run `retrieve_resume_facts`. Stop the backend and run it again to see the retries and the final error.

### Tests

```bash
cd mcp_server
pytest -q
```

The six tests use a mocked backend and cover success, recovery after transient errors, giving up after the maximum attempts, network errors, no retry on a 422, and invalid JSON.
