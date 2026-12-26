#!/bin/sh
# Prints each feature a gateway app can need, as "name: description".
# FEATURES_FILE reads a local features.yaml instead of the index's.
set -eu

url=https://raw.githubusercontent.com/cpecontainers/index/main/features.yaml
if [ -n "${FEATURES_FILE:-}" ]; then
    yaml=$(cat "$FEATURES_FILE")
else
    yaml=$(curl -fsSL --max-time 20 "$url") || {
        echo "features.sh: could not fetch $url" >&2
        exit 1
    }
fi
printf '%s\n' "$yaml" | awk '
    /^  - name: / { name = $3 }
    /^    description: / {
        sub(/^    description: "?/, ""); sub(/"$/, "")
        print name ": " $0
        found = 1
    }
    END { if (!found) { print "features.sh: no features found" > "/dev/stderr"; exit 1 } }'
