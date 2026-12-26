#!/bin/sh
# Checks an app made from this template: that nothing is left over from the
# template, and that the app behaves as a gateway needs. Run it in the app's
# directory. Prints one line a check, and exits 1 if any failed.
#
#   check-app.sh [SETTING=value ...]   settings the app cannot run without
#
# It expects an app that reports on an interval, as the template does. For
# another kind, such as a DNS server, a FAIL on a report is not a defect.
set -u

for argument in "$@"; do
    case $argument in
    [A-Z]*=*) ;;
    *) echo "FAIL  '$argument' is not SETTING=value"; echo "RESULT: FAIL (1)"; exit 1 ;;
    esac
done

command -v python3 > /dev/null || { echo "FAIL  python3 is not installed"; echo "RESULT: FAIL (1)"; exit 1; }
[ -f Cargo.toml ] && [ -f app.yaml ] && [ -f src/main.rs ] || {
    echo "FAIL  directory: run this inside the app, where Cargo.toml and app.yaml are"
    echo "RESULT: FAIL (1)"
    exit 1
}

failed=0
log=$(mktemp)
trap 'rm -f "$log"' EXIT
here=$(dirname "$0")
pass() { echo "PASS  $1"; }
fail() { failed=$((failed + 1)); echo "FAIL  $1: $2"; }
show() { tail -n 25 "$1" | cut -c1-300 | sed 's/^/      /'; }

name=$(sed -n 's/^name = "\(.*\)"/\1/p' Cargo.toml | head -n 1)
prefix=$(printf '%s' "$name" | tr 'a-z-' 'A-Z_')

if [ "$name" = app ] || grep -q '"app":"app"' src/*.rs; then
    fail name "the app still has the template's name. Run scripts/rename.sh"
else
    pass name
fi

if grep -Eq 'fn heartbeat|smallest app worth installing' src/main.rs; then
    fail written "src/main.rs is still the template's heartbeat. Replace the heartbeat function, its test and the comment at the top"
else
    pass written
fi

if grep -n 'TODO' README.md app.yaml src/*.rs > "$log"; then
    fail todo "replace each TODO"
    show "$log"
else
    pass todo
fi

# A sample app says example and means it.
if ! head -n 1 NOTICE | grep -q '^app-sample-' && grep -Eq '^ *category: *example' app.yaml; then
    fail category "app.yaml still says category: example. Use one word for what the app is, such as diagnostics"
else
    pass category
fi

if grep -n 'Command::new' src/*.rs > "$log"; then
    fail commands "the container has no programs to run. Read /proc or open a socket instead"
    show "$log"
else
    pass commands
fi

# Each setting is a string literal passed to env() or a helper around it.
settings=$(grep -hoE "\"${prefix}_[A-Z0-9_]+\"" src/*.rs | tr -d '"' | sort -u)
missing=
for setting in $settings; do
    grep -qF "\`$setting\`" README.md || missing="$missing $setting"
done
if [ -n "$missing" ]; then
    fail readme "add to the settings table in README.md:$missing"
else
    pass readme
fi

unread=
for setting in $(grep -oE '"[A-Z][A-Z0-9_]*=' rdkb/config.json | tr -d '"=' | grep -vx PATH); do
    printf '%s\n' "$settings" | grep -qx "$setting" || unread="$unread $setting"
done
if [ -n "$unread" ]; then
    fail bundle "rdkb/config.json sets what the code does not read:$unread"
else
    pass bundle
fi

declared=$(sed -n 's/^ *binaryBytesMax: *\([0-9]*\).*/\1/p' app.yaml)
enforced=$(sed -n 's/^ *budget=\([0-9]*\).*/\1/p' .github/workflows/ci.yml)
if [ -z "$declared" ] || [ "$declared" != "$enforced" ]; then
    fail budget "binaryBytesMax in app.yaml is '$declared' and budget in .github/workflows/ci.yml is '$enforced'. Make them equal"
else
    pass budget
fi

if sh "$here/check-needs.sh" > "$log" 2>&1; then
    pass needs
else
    fail needs "spec.requires in app.yaml"
    show "$log"
fi

# run <check> <advice> <command...>
run() {
    check=$1 advice=$2
    shift 2
    if "$@" > "$log" 2>&1; then
        pass "$check"
    else
        fail "$check" "$advice"
        show "$log"
        return 1
    fi
}
run format "run: cargo fmt" cargo fmt --check
if run lint "fix the first error below" cargo clippy -q --all-targets -- -D warnings; then
    run tests "fix the code, not the test, unless the test is wrong" cargo test -q
    if cargo build -q > "$log" 2>&1; then
        # shellcheck disable=SC2086 # one argument a setting
        python3 "$here/behaviour.py" "${CARGO_TARGET_DIR:-target}/debug/$name" "$name" $settings "$@"
        failed=$((failed + $?))
    else
        fail build "cargo build failed"
        show "$log"
    fi
fi

if [ $failed -eq 0 ]; then
    echo "RESULT: PASS on this computer. NOT TESTED ON GATEWAY FIRMWARE."
else
    echo "RESULT: FAIL ($failed)"
    exit 1
fi
