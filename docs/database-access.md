# Remote database access

One PostgreSQL 18 server, two databases: `openwebui` (role `owui_app`) and `openwebui_vectors` (role `owui_vector`, with the `vector` extension). No role is a superuser; `postgres` only works from inside the pod.

## Find the address

Runpod maps TCP 5432 to a different public port, and the mapping changes whenever the pod resets. Use **Connect → Direct TCP Ports** (or `/opt/owui/bin/connection-info.sh` in the pod). Never use the HTTP proxy for PostgreSQL. On Community Cloud the public IP can also change; Secure Cloud keeps it.

## Networks

By default only private ranges are accepted (`10/8`, `172.16/12`, `192.168/16`, `100.64/10`). To connect directly over the internet set `PG_PUBLIC_ACCESS=true` and `PG_PUBLIC_CIDRS=<your.ip>/32`. `0.0.0.0/0` is refused and the databases do not start. Remote connections require TLS.

**Untested:** whether Runpod's TCP forwarding keeps your source IP. If a connection is refused with `no pg_hba.conf entry for host "x.x.x.x"`, that address is what the server sees; allow it.

## Connect with certificate verification

Copy `/workspace/config/postgres-ca.crt` from the pod (it is also printed in the log) and check its SHA-256 fingerprint.

```bash
psql "host=<ip> port=<port> dbname=openwebui user=owui_app sslmode=verify-ca sslrootcert=postgres-ca.crt"
```

```bash
psql "host=<ip> port=<port> dbname=openwebui_vectors user=owui_vector sslmode=verify-ca sslrootcert=postgres-ca.crt"
```

`verify-full` also checks the host name: the certificate includes the pod's public IP and anything in `PG_TLS_EXTRA_SANS`.

## SSH forwarding (no public database access needed)

Set `PUBLIC_KEY` and expose TCP 22, then:

```bash
ssh -N -L 5432:127.0.0.1:5432 root@<ip> -p <mapped-ssh-port>
```

Connect to `127.0.0.1:5432`. A VPN or Runpod private networking works too if its range is in `PG_ALLOWED_CIDRS`.

## Backup, restore, upgrades

`/opt/owui/bin/backup.sh` dumps each database. `restore.sh <file> <database> --yes` replaces objects in that database. The extension is upgraded with `ALTER EXTENSION vector UPDATE` at start. A data directory from another PostgreSQL major version is refused: dump and restore.

## Where the data lives

On volumes that ignore file permissions (Runpod's shared `/workspace`), PostgreSQL runs on local disk and is backed up to `/workspace/db-backups/`; see the main README. Passwords you did not set are then in `/var/lib/owui/secrets/`.

## One pod per volume

A lease file in `/workspace/postgres/` stops a second pod from opening the same data directory. Stale leases expire after 2 minutes. It is a safeguard, not a distributed lock; do not attach one volume to two pods.

## Sharing an external database between models

Only do this deliberately: same Open WebUI version, same embedding model, same `WEBUI_SECRET_KEY`.
