#!/bin/sh
# Turns a copy of app-template into a new app, once. Run it in the copy.
#
#   sh scripts/rename.sh <name> "<one sentence description>"
#
# Renames everything called app, starts a README for the new app, and
# removes itself and the template's own tests.
set -eu

die() { echo "rename.sh: $*" >&2; exit 2; }

[ $# -eq 2 ] || die 'usage: sh scripts/rename.sh <name> "<one sentence description>"'
name=$1
DESCRIPTION=$2
export DESCRIPTION

printf '%s\n' "$name" | LC_ALL=C grep -Eqx '[a-z][a-z0-9]*(-[a-z0-9]+)*' ||
    die "name '$name' must be lower case letters, digits and single hyphens, starting with a letter"
case $name in
app | template | test | core | std | alloc) die "name '$name' is taken, choose another" ;;
app-*) die "leave out 'app-': the name is '${name#app-}' and the directory can be '$name'" ;;
esac
[ -n "$DESCRIPTION" ] || die 'the description is empty'
case $DESCRIPTION in
*'"'* | *'\'* | *'
'*) die 'the description must be one line with no double quote or backslash' ;;
esac
cd "$(dirname "$0")/.."
grep -q '^name = "app"' Cargo.toml || die 'this is not an unchanged copy of app-template'
repo=$(basename "$PWD")
[ "$repo" != app-template ] || die 'this directory is still called app-template. Rename it first, for example to app-'"$name"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
prefix=$(printf '%s' "$name" | tr 'a-z-' 'A-Z_')
display=$(printf '%s' "$name" | awk -F- '{ $1 = toupper(substr($1,1,1)) substr($1,2); print }')

# edit <file> <sed arguments>: sed -i differs between systems.
edit() { file=$1; shift; sed "$@" "$file" > "$work/edited"; cat "$work/edited" > "$file"; }

# describe <file> <line prefix>: sets a quoted description without sed,
# so nothing in the sentence is read as a pattern.
describe() {
    awk -v start="$2" 'index($0, start) == 1 { print start "\"" ENVIRON["DESCRIPTION"] "\""; next } { print }' \
        "$1" > "$work/edited"
    cat "$work/edited" > "$1"
}

edit Cargo.toml -e "s/^name = \"app\"/name = \"$name\"/"
edit Cargo.lock -e "s/^name = \"app\"/name = \"$name\"/"
describe Cargo.toml 'description = '
edit app.yaml -e "s/^  name: app\$/  name: $name/" -e "s/^  displayName: App\$/  displayName: $display/"
describe app.yaml '  description: '
for file in Dockerfile .github/workflows/ci.yml .github/workflows/release-please.yml rdkb/config.json; do
    edit "$file" -e "s#/app\([^a-z.]\)#/$name\1#g" -e "s#/app\$#/$name#" \
        -e "s# app-rdkb# $name-rdkb#g" -e "s# app-\*# $name-*#g" -e "s#-t app \.#-t $name .#" \
        -e "s#title=app\$#title=$name#" -e "s#\"hostname\": \"app\"#\"hostname\": \"$name\"#"
done
edit rdkb/config.json -e "s/\"APP_/\"${prefix}_/g"
edit docs/testing.md -e "s/'APP_/'${prefix}_/g"
edit src/main.rs -e "s/\"app\":\"app\"/\"app\":\"$name\"/g" -e "s/\"app: /\"$name: /g" -e "s/APP_/${prefix}_/g"

cat > NOTICE <<END
$repo

Made from app-template, https://github.com/cpecontainers/app-template
Copyright 2026 ISPX LIMITED
END

cat > README.md <<END
# $repo

$DESCRIPTION

TODO: one paragraph on what it measures or does, and why an ISP wants it.

## Settings

Environment variables, set at install.

| Variable | Sets | Default |
|---|---|---|
| \`${prefix}_INTERVAL_SECONDS\` | Time between reports | 60 |
| \`${prefix}_COLLECTOR_URL\` | \`http://\` URL each report is posted to | none |

## Output

One line of JSON a report:

\`\`\`json
TODO: a real line, copied from \`cargo run -- --once\`
\`\`\`

## Build

\`\`\`bash
cargo run -- --once                         # one report, then exit
docker build --target binaries -o out .     # static binaries per architecture
\`\`\`

## Limitations

- Not yet run on gateway firmware. [docs/testing.md](docs/testing.md) is
  the procedure.
- TODO: what the app does not do.
END

# What is about the template and not about an app made from it.
rm -rf tests/template .github/workflows/template.yml scripts/rename.sh
rmdir tests 2> /dev/null || true

echo "This is now $name. Its settings start with ${prefix}_"
echo "Next: read AGENTS.md, then write the app in src/main.rs"
