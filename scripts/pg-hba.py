#!/usr/bin/env python3
"""Write pg_hba.conf. Fails closed on public or over-wide networks."""
import ipaddress
import os
import sys

PRIVATE = '10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10'
PRIVATE_NETS = [ipaddress.ip_network(n) for n in PRIVATE.split(',')] + [ipaddress.ip_network('fc00::/7')]


def parse(value):
    return [ipaddress.ip_network(v.strip(), strict=False) for v in value.split(',') if v.strip()]


def networks(env):
    if env.get('PG_REMOTE_ACCESS', 'true') != 'true':
        return []
    allowed = parse(env.get('PG_ALLOWED_CIDRS') or PRIVATE)
    public = []
    if env.get('PG_PUBLIC_ACCESS', 'false') == 'true':
        public = parse(env.get('PG_PUBLIC_CIDRS', ''))
        if not public:
            raise ValueError('PG_PUBLIC_ACCESS=true requires PG_PUBLIC_CIDRS')
    result = []
    for net in allowed + public:
        if net.prefixlen == 0:
            raise ValueError(f'{net} opens the database to everyone; list specific networks')
        private = any(net.version == p.version and net.subnet_of(p) for p in PRIVATE_NETS)
        if not private and net not in public:
            raise ValueError(f'{net} is not a private network; use PG_PUBLIC_ACCESS=true with PG_PUBLIC_CIDRS')
        narrowest = 8 if net.version == 4 else 32
        if not private and net.prefixlen < narrowest and env.get('PG_ALLOW_WIDE_CIDR') != 'true':
            raise ValueError(f'{net} is wider than /{narrowest}; set PG_ALLOW_WIDE_CIDR=true if intended')
        result.append(net)
    return result


def render(pairs, env):
    """pairs: [(database, role)] served by this server instance."""
    lines = ['# Generated at boot; edits are overwritten.',
             'local   all  postgres  peer',
             'local   all  all       reject']
    for db, role in pairs:
        lines += [f'host    {db}  {role}  127.0.0.1/32  scram-sha-256',
                  f'host    {db}  {role}  ::1/128       scram-sha-256']
    for net in networks(env):
        lines += [f'hostssl {db}  {role}  {net}  scram-sha-256' for db, role in pairs]
    lines += ['host    all  all  0.0.0.0/0  reject', 'host    all  all  ::/0       reject']
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    try:
        sys.stdout.write(render([tuple(a.split(':', 1)) for a in sys.argv[1:]], os.environ))
    except ValueError as e:
        print(f'[postgres] ERROR: {e}', file=sys.stderr)
        sys.exit(1)
