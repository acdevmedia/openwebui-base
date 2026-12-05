# Open Terminal

**Off by default in the Runpod single-container image.** The terminal's API key gives full command and file access, and a Runpod pod cannot create the separate container needed to isolate it from the databases, secrets and model cache. A separate Unix user is not a sandbox.

## Connect a separate terminal

1. Deploy a second pod (CPU is enough) from `ghcr.io/open-webui/open-terminal:slim@sha256:37916cb37534317f7730a5c5fa4f059e224d13e635a6e097a7fa8a1eedf121b9`, with `OPEN_TERMINAL_API_KEY={{ RUNPOD_SECRET_OPEN_TERMINAL_API_KEY }}`, `OPEN_TERMINAL_ENABLE_AGENTS=false` and HTTP port 8000. Give it no other secrets and no shared volume.
2. On the Open WebUI pod set `OPEN_TERMINAL_URL=https://<terminal-pod-id>-8000.proxy.runpod.net` and `OPEN_TERMINAL_API_KEY` to the same secret.

The URL and key stay server-side. The proxy URL is reachable from the internet, so the key is the only protection: make it long and random. This path has not been tested on Runpod.

## Compose

`compose.yaml` runs it as its own container: all capabilities dropped, no new privileges, process, memory and CPU limits, its own volume, and an internal network with no internet access. No Docker socket or host mounts.

## Acceptance gate 8

Incomplete: no native tool call has been made through Granite, and the all-in-one profile has no terminal.
