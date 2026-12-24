FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 FASTEMBED_CACHE_PATH=/app/.cache

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# resume.txt is baked into the image: push it to a PRIVATE registry only
COPY main.py rag.py resume.txt ./

# Downloads the embedding model and builds index.json at build time.
# The dummy key only satisfies the import; no API call is made.
RUN NVIDIA_API_KEY=build-only python rag.py build \
    && useradd --create-home appuser \
    && chown -R appuser /app

USER appuser
ENV HF_HUB_OFFLINE=1 REQUIRE_KEY=1
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
