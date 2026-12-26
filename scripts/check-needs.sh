#!/bin/sh
# Checks spec.requires in app.yaml against the cpecontainers feature names,
# and points at code that seems to use something not listed. Run it in the
# app's directory. Exits 1 if any check failed.
set -u

[ -f app.yaml ] || {
    echo "FAIL  run this inside the app, where app.yaml is"
    echo "RESULT: FAIL"
    exit 1
}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sh "$(dirname "$0")/features.sh" > "$work/features" || {
    echo "FAIL  the feature names could not be read, so nothing was checked"
    echo "RESULT: FAIL"
    exit 1
}
cut -d: -f1 "$work/features" > "$work/names"

# One line an entry: feature|level|without
awk '
    function flush() { if (open) print feature "|" level "|" without; open = 0 }
    /^  requires:/ { inside = 1; seen = 1; next }
    inside && /^ {0,2}[^ #-]/ { flush(); inside = 0 }
    !inside || /^ *#/ { next }
    /^ *- / { flush(); open = 1; feature = level = without = ""; sub(/- /, "  ") }
    { line = $0; sub(/^ */, "", line); value = line; sub(/^[a-z]*: */, "", value); sub(/ +#.*$/, "", value) }
    line ~ /^feature:/ { feature = value }
    line ~ /^level:/ { level = value }
    line ~ /^without:/ { without = value }
    END { flush(); if (!seen) print "||" }' app.yaml > "$work/needs"

failed=0
fail() { failed=1; echo "FAIL  $*"; }
while IFS='|' read -r feature level without; do
    if [ -z "$feature" ]; then
        fail "app.yaml: spec.requires is missing, or an entry has no feature"
        continue
    fi
    grep -qxF -- "$feature" "$work/names" || fail "$feature: not a feature name. Run scripts/features.sh and use a name it prints"
    case $level in
    required) [ -z "$without" ] || fail "$feature: a required need has no 'without'. Remove it, or make the level optional" ;;
    optional) [ -n "$without" ] || fail "$feature: add 'without', one sentence saying what is lost" ;;
    *) fail "$feature: level is '$level'. It must be required or optional" ;;
    esac
done < "$work/needs"
cut -d'|' -f1 "$work/needs" | sort | uniq -d > "$work/twice"
while read -r feature; do
    [ -z "$feature" ] || fail "$feature: listed more than once"
done < "$work/twice"

# The code that ships, as file:line:text: no comments, and nothing from the
# test module on.
awk 'FNR == 1 { test = 0 } /#\[cfg\(test\)\]/ { test = 1 }
    !test && !/^ *\/\// { print FILENAME ":" FNR ":" $0 }' src/*.rs > "$work/code"

# A comment in app.yaml, "# not needed: <feature>, <reason>", answers a hint too.
sed -n 's/^ *# not needed: *\([a-z0-9-]*\), *[^ ].*/\1|/p' app.yaml >> "$work/needs"

# hint <pattern in the code> <feature...>: any one of the features answers it.
# A pattern is matched against file:line:text, so it can name a file.
hint() {
    pattern=$1
    shift
    for feature in "$@"; do
        cut -d'|' -f1 "$work/needs" | grep -qxF -- "$feature" && return
    done
    where=$(grep -E -- "$pattern" "$work/code" | head -n 1 | cut -c1-140)
    [ -z "$where" ] || fail "$(echo "$*" | sed 's/ / or /g'): not in app.yaml, and the code seems to need it at $where
      Add it to spec.requires. If it is not a need, add the comment: # not needed: $1, <reason>"
}
hint 'TcpStream::connect|UdpSocket::bind|TcpListener::bind' network host-network
hint 'to_socket_addrs|resolv\.conf' resolver
hint '^src/([^r]|r[^e]|re[^p]).*TcpStream::connect' wan-egress-tcp
hint 'report::post' wan-egress-http
hint 'UdpSocket::bind' wan-egress-udp resolver
hint 'TcpListener::bind' lan-listen
hint 'IPPROTO_ICMP' ping-socket
hint 'AF_PACKET' packet-socket
hint '"/proc/(stat|meminfo|loadavg|uptime|cpuinfo)' host-proc
hint '"/proc/net|"/sys/class/net' host-network
hint 'usp::([a-rt-z]|s[a-su-z])|broker_agent_path|broker_controller_path' usp-broker usp-broker-agent-socket
hint 'Device\.Hosts\.Host' hosts-table
hint 'Device\.Hosts\.AccessControl' tr181-hosts-accesscontrol
hint 'Device\.DHCPv4\.Server' dhcp-leases
hint 'Device\.WiFi' wifi-data-model
hint 'Device\.Firewall' firewall-rules
hint 'Device\.DNS\.Relay' dns-forwarding
hint 'Device\.IP\.Diagnostics' ip-diagnostics
hint 'File::create|fs::write|OpenOptions' persistent-storage
hint '/dev/net/tun' tun
hint '/dev/log' system-log

if [ $failed -eq 0 ]; then
    echo "RESULT: PASS"
else
    echo "RESULT: FAIL"
    exit 1
fi
