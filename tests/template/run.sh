#!/bin/sh
# Tests the scripts on an app made from this template: that a finished app
# passes, and that each mistake is caught. Needs cargo and python3.
#
#   run.sh [rename|files|behaviour|needs|records]   one part, or all of
#                                           them. The parts share nothing
#                                           and can run at the same time.
set -u

part=${1:-all}
case $part in all | rename | files | behaviour | needs | records) ;; *) echo "run.sh: no part named $part" >&2; exit 2 ;; esac
wanted() { [ "$part" = all ] || [ "$part" = "$1" ]; }

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$work/target}"
failed=0
export FEATURES_FILE="$here/features.yaml"

# expect <what> <exit code> <text in the output> <command...>
expect() {
    what=$1 want=$2 text=$3
    shift 3
    "$@" > "$work/output" 2>&1
    got=$?
    if [ $got -eq "$want" ] && { [ -z "$text" ] || grep -qF -- "$text" "$work/output"; }; then
        echo "ok      $what"
    else
        failed=1
        echo "NOT OK  $what: exit $got, wanted $want with: $text"
        sed 's/^/        /' "$work/output"
    fi
}

# copy <directory>: the template as someone starting an app gets it.
copy() {
    mkdir "$1"
    (cd "$root" && git ls-files -z --cached --others --exclude-standard | tar -cf - --null -T -) | tar -xf - -C "$1"
}

copy "$work/app-connect-time"
cd "$work/app-connect-time" || exit 1
rename=scripts/rename.sh check=scripts/check-app.sh needs=scripts/check-needs.sh

if wanted rename; then
    expect "rename: refuses a bad name" 2 "must be lower case" sh $rename Bad "d"
    expect "rename: refuses the template's name" 2 "is taken" sh $rename app "d"
    expect "rename: refuses a quote in the description" 2 "no double quote" sh $rename good 'a "b"'
    expect "check: the untouched template fails" 1 "FAIL  name" sh $check
    cp $rename "$work/rename.sh"
fi
expect "rename: makes the app" 0 "CONNECT_TIME_" sh $rename connect-time "Reports load & uptime: a/b."
if wanted rename; then
    for file in tests .github/workflows/template.yml $rename; do
        expect "rename: removes $file" 1 "" test -e "$file"
    done
    cp "$work/rename.sh" $rename
    expect "rename: refuses a second time" 2 "not an unchanged copy" sh $rename other "d"
    rm $rename
    expect "rename: no template name is left" 1 "" \
        grep -rnE '/app([^a-z.]|$)|"app": ?"app"|"app: |title=app$| app-(rdkb|\*)' \
        Dockerfile .github rdkb src Cargo.toml Cargo.lock app.yaml
    expect "check: the renamed heartbeat fails" 1 "FAIL  written" sh $check
fi

# A finished app in place of the heartbeat.
cp "$here/connect-time.rs" src/main.rs
cargo fmt
sed -e 's/^TODO.*from.*/{"app":"connect-time","version":"0.0.0","time":1,"connect_us":1,"error":null}/' -e 's/TODO:*//' \
    -e 's/^| `CONNECT_TIME_INTERVAL.*/&\n| `CONNECT_TIME_HOST` | Host | none |\n| `CONNECT_TIME_PORT` | Port | 80 |/' README.md > "$work/readme"
cp "$work/readme" README.md
sed 's/category: example/category: diagnostics/' app.yaml > "$work/app.yaml"
printf '    - feature: wan-egress-tcp\n      level: required\n    # not needed: resolver, the host is an address\n' >> "$work/app.yaml"
cp "$work/app.yaml" app.yaml

# broken <what> <text> <file> <sed expression> <script>: breaks one thing, then puts it back.
broken() {
    cp "$3" "$work/saved"
    sed "$4" "$work/saved" > "$3"
    if cmp -s "$work/saved" "$3"; then
        failed=1
        echo "NOT OK  $1: the edit changed nothing, so this tests nothing"
        return
    fi
    expect "$1" 1 "$2" sh "$5"
    cp "$work/saved" "$3"
}

if wanted files; then
    expect "check: a finished app passes" 0 "RESULT: PASS" sh "$check"
    broken "check: the example category" "FAIL  category" app.yaml 's/category: .*/category: example/' "$check"
    broken "check: an undocumented setting" "FAIL  readme" README.md '/_COLLECTOR_URL/d' "$check"
    broken "check: a bundle setting nothing reads" "FAIL  bundle" rdkb/config.json 's/_INTERVAL_SECONDS=/_OTHER=/' "$check"
    broken "check: budgets that differ" "FAIL  budget" app.yaml 's/binaryBytesMax: .*/binaryBytesMax: 5/' "$check"
    broken "check: bad formatting" "FAIL  format" src/main.rs 's/^fn main() {/fn  main() {/' "$check"
    broken "check: a failing test" "FAIL  tests" src/main.rs 's/ends_with(r#"/ends_with(r#"no/' "$check"
    broken "check: a need left out" "FAIL  needs" app.yaml '/not needed/d' "$check"
    broken "check: running a command" "FAIL  commands" src/main.rs 's/^fn main() {/fn main() { let _ = std::process::Command::new("ping");/' "$check"
fi
if wanted behaviour; then
    broken "check: a report that is not JSON" "FAIL  once" src/main.rs 's/println!("{line}")/println!("up {line}")/' "$check"
    broken "check: a failure reported as 0" "is 0. Report null" src/main.rs '/Err(e) => (/,/)/s/"null"/"0"/' "$check"
    broken "check: a failure with no reason" "must say why" src/main.rs 's/format!("\\"{}\\"", e.replace.*/{ let _ = e; "null".to_string() },/' "$check"
    broken "check: a bad setting ignored" "FAIL  bad CONNECT_TIME_PORT" src/main.rs 's/number("CONNECT_TIME_PORT", 80)/env("CONNECT_TIME_PORT").and_then(|v| v.parse().ok()).unwrap_or(80)/' "$check"
    broken "check: a made-up sample" "FAIL  sample" README.md 's/"version":"0.0.0"/"version":"0.9.0"/' "$check"
    broken "check: an app that cannot be stopped" "FAIL  stop" src/main.rs 's/usp::stop::exit_on_signal();/unsafe { extern "C" { fn signal(a: i32, b: usize) -> usize; } signal(15, 1); }/' "$check"
    broken "check: a host name that crashes it" "FAIL  host name" src/main.rs 's/(host, port)$/format!("{host}:{port}").parse::<SocketAddr>().unwrap()/' "$check"
    broken "check: a crash with no settings" "FAIL  defaults" src/main.rs 's/unwrap_or_else(|| "192.0.2.1".to_string())/unwrap()/' "$check"
    broken "check: an unknown host that crashes it" "FAIL  unknown host name" src/main.rs 's/\.map_err(|e| e.to_string())?$/.unwrap()/' "$check"
    expect "check: a setting it is given is used" 1 "FAIL  once" sh "$check" CONNECT_TIME_PORT=none
    expect "check: refuses what is not a setting" 1 "is not SETTING=value" sh "$check" --help
fi
if wanted needs; then
    expect "needs: a complete list passes" 0 "RESULT: PASS" sh "$needs"
    broken "needs: a need left out" "FAIL  wan-egress-tcp" app.yaml '/wan-egress-tcp/,/required/d' "$needs"
    broken "needs: a comment with no reason" "FAIL  resolver" app.yaml 's/resolver, .*/resolver/' "$needs"
    expect "needs: tests in the code are not a need" 1 "" sh -c "sh '$needs' | grep lan-listen"
    broken "needs: a name that does not exist" "not a feature name" app.yaml 's/feature: network/feature: internet/' "$needs"
    broken "needs: a bad level" "must be required or optional" app.yaml 's/level: optional/level: maybe/' "$needs"
    broken "needs: optional without a reason" "add 'without'" app.yaml '/without:/d' "$needs"
    broken "needs: a need listed twice" "more than once" app.yaml 's/feature: wan-egress-http/feature: network/' "$needs"
    broken "needs: no list" "spec.requires is missing" app.yaml '/^  requires:/,$d' "$needs"
fi

if wanted records; then
    records="python3 scripts/check-compatibility.py"
    expect "records: none yet passes" 0 "PASS  no compatibility.yaml yet" $records
    # The example the testing guide gives, which has to be a good one.
    sed -n '/^apiVersion: cpecontainers.io/,/^```/p' docs/testing.md | sed '/^```/d' > "$work/records.yaml"
    # wrong <what> <text> <sed expression>: the example with one thing wrong.
    wrong() {
        sed "$3" "$work/records.yaml" > compatibility.yaml
        cmp -s "$work/records.yaml" compatibility.yaml && { failed=1; echo "NOT OK  $1: the edit changed nothing"; }
        expect "$1" 1 "$2" $records
    }
    cp "$work/records.yaml" compatibility.yaml
    expect "records: the guide's example passes" 0 "PASS  1 compatibility records" $records
    long=x$(printf '%0299d' 0)
    wrong "records: a note too long to show" "reboot.note: is 300 characters" "s/note: .*/note: $long/"
    wrong "records: a build too long to show" "firmware.build: is 300 characters" "s/build: [^ ]*/build: $long/"
    wrong "records: a result that is not one" "'ok' is not one of" 's/result: pass  .*/result: ok/'
    wrong "records: a run with no harness" "evidence.harness: is missing" '/harness:/d'
    wrong "records: a version read as a number" "is not text" 's/version: 5.2.1/version: 5.2/'
    rm compatibility.yaml
fi

[ $failed -eq 0 ] && echo "All passed." || { echo "Some failed."; exit 1; }
