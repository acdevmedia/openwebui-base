# Open WebUI base (vLLM)

Open WebUI with vLLM, PostgreSQL + pgvector, Apache Tika, SearXNG and BGE-M3 RAG in one GPU pod. Most people should deploy a model-specific template instead.

## Before deploying
Create the Runpod secret `OPENWEBUI_ADMIN_PASSWORD` (12+ characters) and set `WEBUI_ADMIN_EMAIL`. Optional secrets: `OPENWEBUI_DB_APP_PASSWORD`, `OPENWEBUI_DB_VECTOR_PASSWORD`, `HUGGINGFACE_TOKEN`.

## Needs
CUDA 13 host driver, a volume mounted at `/workspace`.

## Use
- Port 8080: Open WebUI. Sign in with the admin account; sign-up is closed.
- TCP 5432: PostgreSQL, TLS only, private networks unless you allow your IP.
- TCP 22: SSH, only if you set `PUBLIC_KEY`.

First start downloads the models; watch the container log for `READY`. The terminal is off unless you connect a separate Open Terminal.

Details: https://github.com/acdevmedia/openwebui-base
