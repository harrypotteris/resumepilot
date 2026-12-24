"""MCP server that exposes ResumePilot's resume retrieval as a tool.

It wraps the local ResumePilot FastAPI backend over HTTP, with:
  - input validation
  - retries with exponential backoff for timeouts, network errors, 429 and 5xx
  - no retry for other 4xx errors (those are the caller's fault)
  - clear, readable error messages returned to the MCP client

Run (stdio transport):   python resumepilot_mcp_server.py
Inspect interactively:   mcp dev resumepilot_mcp_server.py

Install:  pip install "mcp[cli]" httpx

Configuration (environment variables):
  RESUMEPILOT_URL            base URL of the FastAPI backend   (default http://127.0.0.1:8000)
  RESUMEPILOT_RETRIEVE_PATH  retrieval route                   (default /retrieve)
  RESUMEPILOT_MAX_ATTEMPTS   total tries per call              (default 3)
  RESUMEPILOT_BASE_DELAY     first backoff delay in seconds    (default 0.5)
  RESUMEPILOT_TIMEOUT        per-request timeout in seconds    (default 10)

NOTE: the request/response shape below ({"query", "top_k"} in, JSON out) is an
assumption. Match it to your real FastAPI route in `retrieve_resume_facts`.
"""

import asyncio
import logging
import os
import sys

import httpx
from mcp.server.fastmcp import FastMCP

# stdio transport uses stdout for protocol messages, so log to stderr only.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("resumepilot-mcp")

BASE_URL = os.getenv("RESUMEPILOT_URL", "http://127.0.0.1:8000").rstrip("/")
RETRIEVE_PATH = os.getenv("RESUMEPILOT_RETRIEVE_PATH", "/retrieve")
MAX_ATTEMPTS = int(os.getenv("RESUMEPILOT_MAX_ATTEMPTS", "3"))
BASE_DELAY = float(os.getenv("RESUMEPILOT_BASE_DELAY", "0.5"))
TIMEOUT = float(os.getenv("RESUMEPILOT_TIMEOUT", "10"))

API_KEY = os.getenv("RESUMEPILOT_API_KEY", "")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class RetrievalError(Exception):
    """Raised when the backend cannot return a usable answer."""


async def post_with_retry(
    client: httpx.AsyncClient,
    url: str,
    payload: dict,
    max_attempts: int = MAX_ATTEMPTS,
    base_delay: float = BASE_DELAY,
):
    """POST JSON and return the parsed response, retrying transient failures."""
    last_error = "unknown error"
    for attempt in range(1, max_attempts + 1):
        try:
            response = await client.post(url, json=payload)
        except httpx.TransportError as exc:  # timeouts, connection refused, resets
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            if response.status_code in RETRYABLE_STATUS:
                last_error = f"HTTP {response.status_code}"
            elif response.status_code >= 400:
                raise RetrievalError(
                    f"Backend rejected the request (HTTP {response.status_code}): "
                    f"{response.text[:200]}"
                )
            else:
                try:
                    return response.json()
                except ValueError as exc:
                    raise RetrievalError("Backend returned a response that is not valid JSON") from exc

        if attempt < max_attempts:
            delay = base_delay * (2 ** (attempt - 1))
            log.warning(
                "Attempt %d/%d failed (%s); retrying in %.2fs", attempt, max_attempts, last_error, delay
            )
            await asyncio.sleep(delay)

    raise RetrievalError(f"Backend unavailable after {max_attempts} attempts (last error: {last_error})")


mcp = FastMCP("resumepilot")


@mcp.tool()
async def retrieve_resume_facts(query: str, top_k: int = 5) -> dict:
    """Retrieve the resume passages most relevant to a question or form field.

    Args:
        query: What to look up, e.g. "Which programming languages do you know?".
        top_k: How many passages to return (1 to 20).

    Returns a dict with the query and the retrieved passages from the resume.
    If the resume does not contain the answer, the list may be empty; do not guess.
    """
    query = query.strip()
    if not query:
        raise ValueError("query must not be empty")
    if not 1 <= top_k <= 20:
        raise ValueError("top_k must be between 1 and 20")

    url = f"{BASE_URL}{RETRIEVE_PATH}"
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"X-API-Key": API_KEY}) as client:
        try:
            results = await post_with_retry(client, url, {"query": query, "top_k": top_k})
        except RetrievalError as exc:
            # Raising makes the MCP client receive a tool error with this message.
            raise RuntimeError(str(exc)) from exc

    return {"query": query, "top_k": top_k, "results": results}


if __name__ == "__main__":
    mcp.run()