# Open Terminal

**Not inside the Open WebUI pod.** The terminal's API key gives full command and file access, and a Runpod pod cannot isolate it from the databases and secrets. Run it as its own small CPU pod instead.

## Set up

1. Create the Runpod secret `OPEN_TERMINAL_API_KEY`: a random value of at least 24 characters.
2. Deploy a **CPU** pod from `ghcr.io/open-webui/open-terminal:slim@sha256:37916cb37534317f7730a5c5fa4f059e224d13e635a6e097a7fa8a1eedf121b9` with HTTP port 8000 and:
   - `OPEN_TERMINAL_API_KEY={{ RUNPOD_SECRET_OPEN_TERMINAL_API_KEY }}`
   - `OPEN_TERMINAL_ENABLE_AGENTS=false`
3. On the Open WebUI pod set `OPEN_TERMINAL_URL=https://<terminal-pod-id>-8000.proxy.runpod.net` and `OPEN_TERMINAL_API_KEY={{ RUNPOD_SECRET_OPEN_TERMINAL_API_KEY }}`, then restart it.

Give the terminal pod no other secrets and no shared volume. Never deploy it before the secret exists. Its proxy URL is reachable from the internet, so the key is the only protection. The URL and key stay server-side in Open WebUI.

Connections you add yourself under **Admin Settings → Integrations** are kept across restarts.

## Compose

`compose.yaml` runs it as its own locked-down container on an internal network.
