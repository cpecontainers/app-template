#!/usr/bin/env python3
"""Runs a gateway app the ways a gateway would and checks what it reports.

  behaviour.py <binary> <app name> <setting name>... [SETTING=value ...]

check-app.sh runs this. Everything happens on 127.0.0.1. Prints a line a
check, and exits with the number that failed.
"""

import http.server
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time

binary, app, settings = sys.argv[1], sys.argv[2], [a for a in sys.argv[3:] if "=" not in a]
given = dict(a.split("=", 1) for a in sys.argv[3:] if "=" in a)
prefix = app.upper().replace("-", "_") + "_"
failed = 0


def ok(check):
    print(f"PASS  {check}")


def fail(check, advice, shown=""):
    global failed
    failed += 1
    print(f"FAIL  {check}: {advice}")
    for line in shown.strip().splitlines()[-8:]:
        print(f"      {line[:300]}")


def ending(*endings):
    return [s for s in settings if s.endswith(endings)]


def environment(**changes):
    clean = {k: v for k, v in os.environ.items() if not k.startswith(prefix)}
    return {**clean, **changes}


def once(changes, seconds=20):
    """One --once run: exit code or None, stdout, stderr."""
    try:
        run = subprocess.run([binary, "--once"], env=environment(**changes), capture_output=True, text=True, timeout=seconds)
        return run.returncode, run.stdout, run.stderr
    except subprocess.TimeoutExpired:
        return None, "", f"still running after {seconds} seconds"


def reports(text):
    found = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            return []
        if not isinstance(value, dict):
            return []
        found.append(value)
    return found


def fields(value, name=""):
    """Every (name, value) in a report, at any depth."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from fields(inner, key)
    elif isinstance(value, list):
        for inner in value:
            yield from fields(inner, name)
    else:
        yield name, value


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


received = []


class Collector(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        received.append(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8", "replace"))
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_):
        pass


class IPv6Server(http.server.ThreadingHTTPServer):
    address_family = socket.AF_INET6


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Collector)
threading.Thread(target=server.serve_forever, daemon=True).start()
port = server.server_address[1]
try:  # localhost is ::1 first on some computers
    threading.Thread(target=IPv6Server(("::1", port), Collector).serve_forever, daemon=True).start()
except OSError:
    pass

hosts, ports = ending("_HOST", "_TARGET", "_SERVER", "_ADDRESS"), ending("_PORT")
collectors, intervals = ending("_COLLECTOR_URL"), ending("_INTERVAL_SECONDS")
# With a host setting, the app measures this script and not the internet.
answers = {**{h: "127.0.0.1" for h in hosts}, **{p: str(port) for p in ports}, **given}

# One report, from a run where everything works.
code, out, err = once(answers)
good = reports(out)
if code != 0:
    fail("once", f"--once must make one report and exit with code 0, and it gave {code}", err)
elif not good:
    fail("once", "--once must print only lines of JSON on stdout. Print anything else with eprintln!", out)
elif good[0].get("app") != app or "version" not in good[0] or "time" not in good[0]:
    fail("once", f'the report must hold "app":"{app}", "version" and "time"', out)
else:
    ok("once")
    print(f"      {out.strip()[:300]}")

# The sample in the README is a real one.
if good and os.path.exists("README.md"):
    with open("README.md", encoding="utf-8") as readme:
        samples = reports("\n".join(line for line in readme if line.startswith("{")))
    if not samples:
        fail("sample", "README.md needs a real report under Output. Copy the line that --once prints")
    elif {k for k, _ in fields(samples[0])} != {k for k, _ in fields(good[0])}:
        fail("sample", "the report in README.md does not have the app's fields. Copy the line that --once prints")
    elif [int(n) for n in re.findall(r"\d+", str(samples[0].get("version")))] > [
        int(n) for n in re.findall(r"\d+", str(good[0].get("version")))
    ]:
        fail("sample", "the report in README.md shows a version that does not exist. Copy the line that --once prints")
    else:
        ok("sample")

def refuses(code, err):
    """Whether the app ended by naming the setting it cannot work with."""
    return code == 2 and any(s in err for s in settings)


# As installed with no settings, which some firmware does whatever was asked.
# The network may be missing here, so a report of a failure is as good.
code, out, err = once({}, 60)
if (code == 0 and reports(out)) or refuses(code, err):
    ok("defaults")
else:
    fail("defaults", f"with no settings, --once must print a report and exit with code 0, or name the setting it needs on stderr and exit with code 2, and it gave {code}", out + err)

# A host given by name. An app that takes an address only can refuse a name.
if hosts:
    code, out, err = once({**answers, **{h: "localhost" for h in hosts}})
    named = reports(out)
    if refuses(code, err):
        ok("host name")
    elif code != 0 or not named:
        fail("host name", f"with localhost as the host, --once must print a report and exit with code 0, and it gave {code}", out + err)
    elif any("error" in k.lower() and v for r in named for k, v in fields(r)):
        fail("host name", "localhost answers, and the app reported a failure", out)
    else:
        ok("host name")
    code, out, err = once({**answers, **{h: "no-such-host.invalid" for h in hosts}}, 60)
    if (code == 0 and reports(out)) or refuses(code, err):
        ok("unknown host name")
    else:
        fail("unknown host name", f"with a name that does not resolve, --once must still print a report and exit with code 0, and it gave {code}", out + err)

# A measurement that fails.
if hosts and good:
    if ports:
        refused = {**given, **{h: "127.0.0.1" for h in hosts}, **{p: str(closed_port()) for p in ports}}
    else:
        refused = {**given, **{h: "192.0.2.1" for h in hosts}}  # reserved: nothing answers there
    code, out, err = once(refused)
    bad = reports(out)
    named = [(k, v) for r in bad for k, v in fields(r) if "error" in k.lower()]
    zeros = [k for r in bad for k, v in fields(r) if v == 0 and v is not False and re.search(r"_(ms|us|ns|seconds)$", k)]
    if code != 0 or not bad:
        fail("failure", f"with a host that does not answer, --once must still print a report and exit with code 0, and it gave {code}", out + err)
    elif zeros:
        fail("failure", f"with a host that does not answer, {', '.join(zeros)} is 0. Report null: zero is a measurement", out)
    elif not any(isinstance(v, str) and v for _, v in named):
        fail("failure", 'with a host that does not answer, the report must say why. Add an "error" field: the reason as text, or null when it worked', out)
    elif any("error" in k.lower() and v for r in good for k, v in fields(r)):
        fail("failure", "the error field must be null when the measurement worked", json.dumps(good[0]))
    else:
        ok("failure")

# Settings with a value they cannot take.
for setting in ending("_SECONDS", "_MS", "_PORT", "_COUNT", "_URL"):
    code, out, err = once({**answers, setting: "not-valid"})
    if code != 2 or setting not in err:
        fail(f"bad {setting}", f"set to not-valid, the app must print {setting} and the reason to stderr and exit with code 2, and it gave {code}", err)
    else:
        ok(f"bad {setting}")

# A collector that is down, then one that works, then a stop.
if collectors:
    code, out, err = once({**answers, collectors[0]: f"http://127.0.0.1:{closed_port()}/"})
    if code == 0 and reports(out):
        ok("collector down")
    else:
        fail("collector down", f"the app must print its report and carry on, and it gave {code}", err)

if collectors and intervals:
    changes = {**answers, collectors[0]: f"http://127.0.0.1:{port}/reports", intervals[0]: "1"}
    received.clear()
    process = subprocess.Popen([binary], env=environment(**changes), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 10
    while len(received) < 2 and time.monotonic() < deadline and process.poll() is None:
        time.sleep(0.05)
    if len(received) < 2:
        fail("collector", f"with an interval of 1 second, the collector had {len(received)} reports in 10 seconds")
    elif not all(reports(body) for body in received):
        fail("collector", "what reached the collector is not JSON", received[0])
    else:
        ok("collector")
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=3)
        ok("stop")
    except subprocess.TimeoutExpired:
        process.kill()
        fail("stop", "the app must end on SIGTERM. Keep usp::stop::exit_on_signal() first in main")
else:
    fail("collector", f"the app needs {prefix}COLLECTOR_URL and {prefix}INTERVAL_SECONDS, as in the template")

sys.exit(min(failed, 100))
