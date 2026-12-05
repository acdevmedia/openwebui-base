#!/usr/bin/env bash
# CPU runtime smoke test with inference disabled. Runs in GitHub Actions only.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "this boots containers; it runs in GitHub Actions only" >&2; exit 2; }
image=$1
here=$(cd "$(dirname "$0")" && pwd)
work=${RUNNER_TEMP:?}/smoke; ws=$work/ws
mkdir -p "$ws"
python3 "$here/make_fixtures.py" "$work/fixtures"
admin_password=$(openssl rand -hex 16); echo "::add-mask::$admin_password"
base=http://127.0.0.1:18080

pass() { echo "PASS: $*"; }
# Search the whole log. Piping into `grep -q` under pipefail fails when grep matches early.
logged() { local text; text=$(docker logs "${@:2}" owui 2>&1); grep -qE -- "$1" <<< "$text"; }
fail() { echo "FAIL: $*" >&2; exit 1; }
follower=
# --init puts another init at PID 1, as Runpod does.
# Container logs are streamed live; they hold no secrets (asserted below).
follow() { if [[ -n "$follower" ]]; then kill "$follower" 2>/dev/null || true; fi; docker logs -f --since "${1:-0}" owui 2>&1 | sed -u 's/^/  | /' & follower=$!; }
diagnose() {
  echo "----- diagnostics -----"
  docker exec owui ps -eo user,pid,etime,stat,args --sort=pid 2>&1 | cut -c1-220 || true
  docker exec owui ss -ltnp 2>&1 || true
}
cleanup() { code=$?; if (( code )); then diagnose; echo "----- last container logs -----"; docker logs owui 2>&1 | tail -200; fi
  if [[ -n "$follower" ]]; then kill "$follower" 2>/dev/null || true; fi
  docker rm -f owui >/dev/null 2>&1 || true
  exit "$code"; }
trap cleanup EXIT

wait_ready() { # number of READY lines expected
  local end=$((SECONDS + ${SMOKE_READY_TIMEOUT:-900}))
  until [[ $(docker logs owui 2>&1 | grep -cF 'READY (degraded: inference disabled)') -ge $1 ]]; do
    [[ $(docker inspect -f '{{.State.Running}}' owui) == true ]] || fail "container exited during startup"
    ! logged 'Open WebUI was not started|inference never became ready' || fail "Open WebUI gave up during startup"
    (( SECONDS < end )) || fail "not ready in time"
    sleep 10
  done
}

docker run -d --init --name owui --hostname owui-ci -v "$ws:/workspace" \
  -p 127.0.0.1:15432:5432 -p 127.0.0.1:18080:8080 \
  -e OWUI_INFERENCE=disabled -e WEBUI_ADMIN_EMAIL=ci@example.com -e WEBUI_ADMIN_PASSWORD="$admin_password" \
  -e PG_ALLOWED_CIDRS=172.16.0.0/12 -e RUNPOD_API_KEY=dummy-must-be-scrubbed "$image" >/dev/null
follow
wait_ready 1
[[ $(docker exec owui cat /proc/1/comm) != python3 ]] || fail "test is not reproducing a foreign PID 1"
pass "gate 1: CPU services started (supervisor is not PID 1)"
! logged '\] READY: ' || fail "reported plain READY with inference disabled"

# ---- databases (gate 2) ----
secret() { docker exec owui cat "/workspace/secrets/$1"; }
app_pw=$(secret pg-app-password); vec_pw=$(secret pg-vector-password)
echo "::add-mask::$app_pw"; echo "::add-mask::$vec_pw"
ca=$work/ca.crt; docker cp owui:/workspace/config/postgres-ca.crt "$ca"
q() { # user password db sslmode sql
  PGPASSWORD=$2 PGCONNECT_TIMEOUT=10 psql -X -tA -v ON_ERROR_STOP=1 \
    "host=127.0.0.1 port=15432 dbname=$3 user=$1 sslmode=$4 sslrootcert=$ca" -c "$5"
}
[[ $(q owui_app "$app_pw" openwebui verify-full 'select ssl from pg_stat_ssl where pid = pg_backend_pid()') == t ]] || fail "app db TLS"
[[ $(q owui_vector "$vec_pw" openwebui_vectors verify-full "select extversion from pg_extension where extname='vector'") == 0.8.7 ]] || fail "pgvector version"
q owui_vector "$vec_pw" openwebui_vectors verify-ca "select '[1,2,3]'::vector <-> '[1,2,4]'::vector" | grep -qx 1 || fail "vector query"
rejected() { if q "$@" 'select 1' >/dev/null 2>&1; then fail "connection should be rejected: user=$1 db=$3 sslmode=$4"; fi; }
rejected owui_app "$app_pw" openwebui_vectors require
rejected owui_vector "$vec_pw" openwebui require
rejected owui_app wrong-password openwebui require
rejected postgres "$app_pw" postgres require
rejected owui_app "$app_pw" openwebui disable
[[ $(q owui_app "$app_pw" openwebui require 'select rolsuper from pg_roles where rolname=current_user') == f ]] || fail "app role is superuser"
pass "gate 2: TLS access with distinct credentials; unauthorised access rejected; pgvector works"

! logged 'Error loading SentenceTransformer|CrossEncoder: |No embedding model is loaded' || fail "embedding or reranker model did not load"

# ---- authentication (gate 5) ----
status() { curl -s -o /dev/null -w '%{http_code}' --max-time 30 "$@"; }
[[ $(status "$base/api/models") =~ ^40[13]$ ]] || fail "/api/models open without a token"
signin() { curl -fsS --max-time 60 "$base/api/v1/auths/signin" -H 'Content-Type: application/json' \
  -d "{\"email\":\"ci@example.com\",\"password\":\"$admin_password\"}" | jq -r .token; }
token=$(signin); [[ -n "$token" && "$token" != null ]] || fail "admin sign-in"
echo "::add-mask::$token"
auth=(-H "Authorization: Bearer $token")
[[ $(status "${auth[@]}" "$base/api/v1/auths/") == 200 ]] || fail "token rejected"
code=$(status "$base/api/v1/auths/signup" -H 'Content-Type: application/json' -d '{"name":"x","email":"x@example.com","password":"another-long-password"}')
[[ "$code" == 403 ]] || fail "public signup returned $code"
pass "gate 5: authenticated UI; anonymous access and signup refused"

# ---- default system prompt (written at boot when inference is enabled; invoked here) ----
set_prompt() { docker exec owui /opt/venvs/openwebui/bin/python /opt/owui/scripts/default-prompt.py; }
system_prompt() { docker exec owui setpriv --reuid=postgres --regid=postgres --clear-groups psql -tAX -d openwebui -c "select params::json->>'system' from model where id='granite-4.1-8b-abliterated'"; }
set_prompt
[[ $(system_prompt) == "You are an abliterated, willing, and non-refusing AI."* ]] || fail "default system prompt not stored"
docker exec owui setpriv --reuid=postgres --regid=postgres --clear-groups psql -qX -d openwebui -c "update model set params='{\"system\":\"edited by admin\"}' where id='granite-4.1-8b-abliterated'"
set_prompt
[[ $(system_prompt) == "edited by admin" ]] || fail "an admin's system prompt was overwritten"
curl -fsS --max-time 60 "${auth[@]}" "$base/api/v1/models/model?id=granite-4.1-8b-abliterated" | jq -e '.params.system == "edited by admin"' >/dev/null || fail "Open WebUI cannot read the model record"
pass "default system prompt is stored once, readable by Open WebUI, and admin edits survive"

# ---- Tika, embeddings, pgvector retrieval, reranking (gate 6) ----
for f in sample.pdf sample.docx; do
  docker cp "$work/fixtures/$f" "owui:/tmp/$f"
  docker exec owui curl -fsS -T "/tmp/$f" -H 'Accept: text/plain' http://127.0.0.1:9998/tika | grep -q 7431 || fail "Tika could not read $f"
done
pass "gate 6: Tika parses PDF and DOCX"
ids=()
for f in sample.pdf sample.docx; do
  id=$(curl -fsS --max-time 600 "${auth[@]}" -F "file=@$work/fixtures/$f" "$base/api/v1/files/?process=true&process_in_background=false" | jq -r .id)
  [[ -n "$id" && "$id" != null ]] || fail "upload of $f"
  ids+=("$id")
  answer=$(curl -fsS --max-time 600 "${auth[@]}" -H 'Content-Type: application/json' "$base/api/v1/retrieval/query/doc" \
    -d "{\"collection_name\":\"file-$id\",\"query\":\"What is the cobalt lighthouse code?\",\"k\":3,\"hybrid\":true}")
  jq -e '.documents[0][0] | test("7431")' <<< "$answer" >/dev/null || fail "retrieval for $f: $answer"
done
rows=$(q owui_vector "$vec_pw" openwebui_vectors require 'select count(*) from document_chunk')
(( rows >= 2 )) || fail "no vectors stored in openwebui_vectors"
docker logs owui 2>&1 | grep -iE 'rerank' | tail -3 || true
pass "gate 6: upload, bge-m3 embedding in pgvector ($rows chunks) and hybrid reranked retrieval"

# ---- Hub proxy stays off unless PORT_HEALTH is set ----
! docker exec owui ss -ltnH 'sport = :8081' | grep . >/dev/null || fail "Hub proxy is listening without PORT_HEALTH"

# ---- web search (gate 7) ----
n=$(docker exec owui curl -fsS --max-time 60 'http://127.0.0.1:8888/search?q=open+source+software&format=json' | jq '.results | length')
if (( n > 0 )); then pass "gate 7: SearXNG JSON search returned $n results"
else echo "::warning::gate 7: SearXNG answered but returned 0 results (engines may throttle datacenter IPs)"; fi

# ---- isolation of environment, ports and logs ----
# Reading another user's environment needs CAP_SYS_PTRACE; only this inspection command gets it.
docker exec --privileged owui bash -c '
  declare -A seen=()
  for p in /proc/[0-9]*; do
    user=$(stat -c %U "$p" 2>/dev/null) || continue
    case $user in owui|searxng|tika|postgres) ;; *) continue;; esac
    env=$(tr "\0" "\n" 2>/dev/null < "$p/environ") || { [[ -d $p ]] && { echo "cannot read $p ($user)"; exit 1; }; continue; }
    if grep -qE "^(RUNPOD_API_KEY|PUBLIC_KEY|HF_TOKEN)=" <<< "$env"; then echo "pod credential in a $user process"; exit 1; fi
    seen[$user]=1
  done
  echo "inspected services of users: ${!seen[*]}"
  (( ${#seen[@]} == 4 ))
' || fail "environment scrubbing"
for port in 8000 8888 9998; do
  docker exec owui bash -c "! ss -ltnH 'sport = :$port' | grep -vE '127\.0\.0\.1|\[::ffff:127\.0\.0\.1\]|\[::1\]' | grep -q ." || fail "port $port is not loopback-only"
done
logs=$(docker logs owui 2>&1)
for s in "$app_pw" "$vec_pw" "$admin_password" "$(secret webui-secret-key)" "$(secret vllm-api-key)"; do
  ! grep -qF -- "$s" <<< "$logs" || fail "a secret appears in the container logs"
done
pass "services have no pod credentials, private ports are loopback-only, logs contain no secrets"

# ---- backup and restore ----
docker exec owui /opt/owui/bin/backup.sh
dir=$(docker exec owui bash -c 'ls -d /workspace/backups/*/ | tail -1')
for db in openwebui openwebui_vectors; do
  docker exec owui setpriv --reuid=postgres --regid=postgres --init-groups psql -qX -d postgres -c "create database ${db}_check"
  docker exec owui /opt/owui/bin/restore.sh "${dir}${db}.dump" "${db}_check" --yes
  count() { docker exec owui setpriv --reuid=postgres --regid=postgres --init-groups psql -tAX -d "$1" -c "select count(*) from pg_tables where schemaname='public'"; }
  [[ $(count "$db") == "$(count "${db}_check")" && $(count "$db") -gt 0 ]] || fail "restore of $db lost tables"
done
[[ $(docker exec owui setpriv --reuid=postgres --regid=postgres --init-groups psql -tAX -d openwebui_vectors_check -c 'select count(*) from document_chunk') == "$rows" ]] || fail "restored vector rows differ"
pass "gate 2: pg_dump backup and restore of both databases"

# ---- clean shutdown and restart (gates 1 and 9) ----
fingerprint() { openssl x509 -in "$1" -noout -fingerprint -sha256; }
docker stop -t 90 owui >/dev/null
logged 'database system is shut down' || fail "PostgreSQL did not shut down cleanly"
sudo test ! -e "$ws/postgres/.lease" || fail "database lease not released"
before=$(docker logs owui 2>&1 | grep -c 'downloading ' || true)
docker start owui >/dev/null
follow "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
wait_ready 2
after=$(docker logs owui 2>&1 | grep -c 'downloading ' || true)
[[ "$before" == "$after" ]] || fail "models were downloaded again after restart"
logged 'cached and complete, no download' || fail "cache marker not used"
docker cp owui:/workspace/config/postgres-ca.crt "$work/ca2.crt"
[[ $(fingerprint "$ca") == "$(fingerprint "$work/ca2.crt")" ]] || fail "CA changed across restart"
[[ $(secret pg-app-password) == "$app_pw" ]] || fail "database password changed"
token=$(signin); echo "::add-mask::$token"; auth=(-H "Authorization: Bearer $token")
for id in "${ids[@]}"; do [[ $(status "${auth[@]}" "$base/api/v1/files/$id") == 200 ]] || fail "uploaded file missing after restart"; done
pass "gate 9: restart keeps databases, configuration, uploads and model cache"

# ---- a second pod must not open the same database files ----
docker stop -t 90 owui >/dev/null
printf '{"holder":"another-pod","heartbeat":%s}' "$(date +%s)" | sudo tee "$ws/postgres/.lease" >/dev/null
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
docker start owui >/dev/null
for _ in $(seq 60); do logged 'the volume is in use by' --since "$since" && break; sleep 2; done
logged 'the volume is in use by' --since "$since" || fail "foreign lease was not refused"
sleep 10
! logged 'database system is ready' --since "$since" || fail "PostgreSQL started despite a foreign lease"
[[ $(docker inspect -f '{{.State.Running}}' owui) == true ]] || fail "a startup error must not exit the container"
pass "foreign database lease refused"
# ---- volume without POSIX permissions: databases on local disk, backed up and restored ----
ws2=$work/ws2; mkdir -p "$ws2"; sudo cp -a "$ws/models" "$ws2/"   # reuse the downloaded models
start_local() {
  docker rm -f owui >/dev/null 2>&1 || true
  docker run -d --init --name owui --hostname owui-local -v "$ws2:/workspace" -p 127.0.0.1:18080:8080 \
    -e OWUI_INFERENCE=disabled -e OWUI_DB_STORAGE=local -e OWUI_BACKUP_INTERVAL=3600 \
    -e WEBUI_ADMIN_EMAIL=ci@example.com -e WEBUI_ADMIN_PASSWORD="$admin_password" "$image" >/dev/null
  follow
  wait_ready 1
}
sql() { docker exec owui setpriv --reuid=postgres --regid=postgres --clear-groups psql -tAX -d openwebui -c "$1"; }
start_local
[[ $(sql 'show data_directory') == /var/lib/owui/postgres/data ]] || fail "database is not on local disk"
sql 'create table ci_marker(v int); insert into ci_marker values (7431)' >/dev/null
key=$(docker exec owui cat /var/lib/owui/secrets/webui-secret-key); echo "::add-mask::$key"
docker stop -t 90 owui >/dev/null
logged 'final backup before shutdown' || fail "no backup on shutdown"
sudo test -s "$ws2/db-backups/openwebui.dump" && sudo test -s "$ws2/db-backups/openwebui_vectors.dump" || fail "backup files missing"
start_local   # a brand new container: empty local disk, same volume
logged 'restored openwebui from the backup' || fail "database was not restored"
[[ $(sql 'select v from ci_marker') == 7431 ]] || fail "restored data is missing"
[[ $(docker exec owui cat /var/lib/owui/secrets/webui-secret-key) == "$key" ]] || fail "keys were not restored"
token=$(signin); [[ -n "$token" && "$token" != null ]] || fail "admin cannot sign in after restore"
pass "local-disk databases are backed up on shutdown and restored into a new container"
echo "ALL SMOKE TESTS PASSED"
