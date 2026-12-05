#!/usr/bin/env bash
# Optional, for SSH port forwarding to PostgreSQL. Key authentication only.
SERVICE=sshd
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
key=$(env_value PUBLIC_KEY)
if [[ -z "$key" ]]; then
  log "PUBLIC_KEY not set; sshd not started"
  s6-svc -O . 2>/dev/null || true
  exit 0
fi
install -d -m 700 /root/.ssh "$SECRETS/ssh" /run/sshd
printf '%s\n' "$key" > /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys
[[ -s "$SECRETS/ssh/host_ed25519" ]] || ssh-keygen -q -t ed25519 -N '' -f "$SECRETS/ssh/host_ed25519"
exec env -i PATH=/usr/sbin:/usr/bin:/bin /usr/sbin/sshd -D -e -f /dev/null \
  -o Port=22 -o HostKey="$SECRETS/ssh/host_ed25519" -o PubkeyAuthentication=yes -o PasswordAuthentication=no \
  -o KbdInteractiveAuthentication=no -o PermitRootLogin=prohibit-password -o AuthorizedKeysFile=/root/.ssh/authorized_keys \
  -o AllowTcpForwarding=local -o X11Forwarding=no -o AllowAgentForwarding=no
