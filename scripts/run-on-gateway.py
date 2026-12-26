#!/usr/bin/env python3
"""Installs a gateway app on emulated gateway firmware and checks that it
works, seen from outside the gateway. Run it in the app's directory.

  run-on-gateway.py <prplos|openwrt> [SETTING=value ...]   start a test
  run-on-gateway.py <prplos|openwrt> --wait                see how it is going

In a value, @collector is the address of a server that answers HTTP on
port 80. The interval and the collector are set for you.

The test runs in the background and takes about five minutes. Each command
returns within 90 seconds. Everything it starts is its own and is removed at
the end. Needs Docker, and a harness image built from
https://github.com/ispx-limited/cpe-labs: prplos-harness or openwrt-harness.
PRPLOS_IMAGE and OPENWRT_IMAGE name another.
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid

TARGET = "x86_64-unknown-linux-musl"
INTERVAL = 5
SETTLE = 60
GATEWAYS = {
    "prplos": {"image": "prplos-harness", "ctl": "prplctl", "folder": "prplos"},
    "openwrt": {"image": "openwrt-harness", "ctl": "owrtctl", "folder": "openwrt"},
}
COLLECTOR = """
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def answer(self):
        self.send_response(204); self.end_headers()
    def do_POST(self):
        print(self.rfile.read(int(self.headers["Content-Length"])).decode(), flush=True)
        self.answer()
    do_GET = answer
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("0.0.0.0", 80), H).serve_forever()
"""


class Failed(Exception):
    pass


def say(text):
    print(text, flush=True)


def sh(*command, timeout=120, check=True):
    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Failed(f"{' '.join(command[:3])} took longer than {timeout} seconds") from None
    if check and run.returncode != 0:
        raise Failed(f"{' '.join(command[:3])} failed:\n{(run.stderr or run.stdout).strip()[-1500:]}")
    return run.stdout


def first(pattern, path):
    with open(path, encoding="utf-8") as handle:
        found = re.search(pattern, handle.read(), re.M)
    return found.group(1) if found else None


def app_name():
    if not (os.path.exists("Cargo.toml") and os.path.exists("app.yaml")):
        sys.exit("FAIL  run this inside the app, where Cargo.toml and app.yaml are")
    return first(r'^name = "(.+)"', "Cargo.toml")


def harness(kind):
    """The harness image to use: the one named, or the newest one built here."""
    named = os.environ.get(f"{kind.upper()}_IMAGE")
    if named:
        return named
    repository = GATEWAYS[kind]["image"]
    tags = sh("docker", "images", repository, "--format", "{{.Repository}}:{{.Tag}}").split()
    tags = [t for t in tags if not t.endswith("<none>")]
    if not tags:
        folder = GATEWAYS[kind]["folder"]
        sys.exit(
            f"FAIL  there is no {repository} image. Build it once, which takes a while:\n"
            f"      git clone https://github.com/ispx-limited/cpe-labs\n"
            f"      docker build -t {repository} cpe-labs/harness/{folder}/"
        )
    return tags[0]


class Lab:
    def __init__(self, kind, image, app, settings):
        self.kind, self.image, self.app, self.settings = kind, image, app, settings
        self.id = f"gwtest-{os.getpid()}"
        self.gateway, self.registry, self.collector = (f"{self.id}-{n}" for n in ("gateway", "registry", "collector"))

    def device(self, command, timeout=60, check=False):
        return sh("docker", "exec", self.gateway, GATEWAYS[self.kind]["ctl"], "run", command, str(timeout), timeout=timeout + 15, check=check)

    def until(self, what, seconds, ready):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if ready():
                    return
            except Failed:
                pass  # the console does not answer while the gateway boots
            time.sleep(2)
        raise Failed(f"{what} did not happen in {seconds} seconds")

    def console(self):
        run = subprocess.run(["docker", "logs", self.gateway], capture_output=True, timeout=30, check=False)
        return (run.stdout + run.stderr).decode("utf-8", "replace")

    def reboot(self):
        self.device("(sleep 3; reboot) > /dev/null 2>&1 &", 20)
        time.sleep(40)  # past the boot loader
        # The console asks for Enter before it takes a command again.
        sh("docker", "exec", self.gateway, GATEWAYS[self.kind]["ctl"], "wait", "60", timeout=75, check=False)

    def reports(self):
        return [line for line in sh("docker", "logs", self.collector).splitlines() if line.strip()]

    def build(self, work):
        installed = sh("rustup", "target", "list", "--installed")
        if TARGET not in installed.split():
            raise Failed(f"the Rust target is not installed. Run: rustup target add {TARGET}")
        sh("cargo", "build", "-q", "--release", "--target", TARGET, timeout=600)
        binary = os.path.join(os.environ.get("CARGO_TARGET_DIR", "target"), TARGET, "release", self.app)
        context = os.path.join(work, "image")
        os.mkdir(context)
        sh("cp", binary, os.path.join(context, "app"))
        with open(os.path.join(context, "Dockerfile"), "w", encoding="utf-8") as handle:
            handle.write(f'FROM scratch\nCOPY app /usr/bin/{self.app}\nENTRYPOINT ["/usr/bin/{self.app}"]\n')
        say(f"PASS  build: a static binary of {os.path.getsize(binary)} bytes in an empty image")
        return context

    def start(self, work):
        certs = os.path.join(work, "certs")
        os.mkdir(certs)
        sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=registry.lab",
           "-addext", "subjectAltName=DNS:registry.lab", "-keyout", f"{certs}/key.pem", "-out", f"{certs}/cert.pem")
        sh("docker", "network", "create", self.id)
        sh("docker", "run", "-d", "--name", self.gateway, "--network", self.id, "--device", "/dev/kvm",
           "-e", "REGISTRY_INSECURE=1", self.image)
        sh("docker", "create", "--name", self.registry, "--network", self.id, "--network-alias", "registry.lab",
           "-p", "127.0.0.1::443", "-e", "REGISTRY_HTTP_ADDR=0.0.0.0:443", "-e", "REGISTRY_HTTP_TLS_CERTIFICATE=/certs/cert.pem",
           "-e", "REGISTRY_HTTP_TLS_KEY=/certs/key.pem", os.environ.get("REGISTRY_IMAGE", "registry:2.8.3"), timeout=300)
        sh("docker", "cp", certs, f"{self.registry}:/certs")
        sh("docker", "start", self.registry)
        sh("docker", "run", "-d", "--name", self.collector, "--network", self.id,
           os.environ.get("PYTHON_IMAGE", "python:3-alpine"), "python", "-c", COLLECTOR, timeout=300)
        self.address = sh("docker", "inspect", self.collector, "--format",
                          "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}").strip()

    def push(self, context):
        port = sh("docker", "port", self.registry, "443").split(":")[-1].strip()
        self.tag = f"127.0.0.1:{port}/{self.app}:test"
        # One architecture and no attestation: prplOS cannot pull an index.
        sh("docker", "build", "-q", "--provenance=false", "--platform", "linux/amd64", "-t", self.tag, context, timeout=300)
        self.until("a push to the test registry", 30, lambda: sh("docker", "push", "-q", self.tag))

    def execution_environment(self):
        ask = {"prplos": "ubus-cli 'SoftwareModules.ExecEnv.1.Status?'",
               "openwrt": "obuspa -c get Device.SoftwareModules.ExecEnv.1.Status"}[self.kind]
        up = {"prplos": '"Up"', "openwrt": "=> Up"}[self.kind]
        # The console belongs to the boot loader first, and a command typed
        # into that stops the boot. So nothing is typed until the harness
        # has said that the gateway is ready.
        ready = f"{GATEWAYS[self.kind]['image']}: ready"
        self.until("the gateway being ready", 300, lambda: ready in self.console())
        say("INFO  the gateway is up")
        try:
            self.until("the execution environment coming up", 120, lambda: up in self.device(ask, 20))
        except Failed:
            # prplOS sometimes has none on its first boot, until a reboot.
            say("INFO  no execution environment after the first boot, so the gateway is rebooted once")
            self.reboot()
            self.until("the execution environment coming up", 180, lambda: up in self.device(ask, 20))

    def install(self):
        prefix = self.app.upper().replace("-", "_") + "_"
        values = {f"{prefix}INTERVAL_SECONDS": str(INTERVAL), f"{prefix}COLLECTOR_URL": "http://@collector/reports", **self.settings}
        values = {k: v.replace("@collector", self.address) for k, v in values.items()}
        url = f"docker://registry.lab/{self.app}:test"
        unit = uuid.uuid5(uuid.NAMESPACE_DNS, f"{self.app}.example")
        if self.kind == "prplos":
            env = ",".join("{Key='%s',Value='%s'}" % kv for kv in values.items())
            command = (f"ubus-cli \"SoftwareModules.InstallDU(URL='{url}', UUID='{unit}', ExecutionEnvRef='generic', "
                       "NetworkConfig={AccessInterfaces=[{Reference='Lan'},{Reference='Wan'}]}, "
                       f"EnvVariable=[{env}])\"")
        else:
            env = "".join(f",EnvVariable.{i}.Key={k},EnvVariable.{i}.Value={v}" for i, (k, v) in enumerate(values.items(), 1))
            command = (f"obuspa -c operate 'Device.SoftwareModules.InstallDU(URL={url},UUID={unit},"
                       f"ExecutionEnvRef=Device.SoftwareModules.ExecEnv.1{env})'")
        return self.device(command, 90)

    def uninstall(self):
        if self.kind == "prplos":
            return self.device("ubus-cli 'SoftwareModules.DeploymentUnit.1.Uninstall()'", 60)
        return self.device("obuspa -c operate 'Device.SoftwareModules.DeploymentUnit.1.Uninstall()'", 60)

    def state(self):
        if self.kind == "prplos":
            return self.device("ubus-cli 'SoftwareModules.DeploymentUnit.*.Status?'; ubus-cli 'SoftwareModules.ExecutionUnit.*.Status?'; "
                               "logread | grep -E 'rlyeh|cthulhu|timingila' | tail -8", 30)
        return self.device("obuspa -c get 'Device.SoftwareModules.DeploymentUnit.*.Status'; "
                           "obuspa -c get 'Device.SoftwareModules.ExecutionUnit.*.Status'; logread | grep -iE 'swmod|crun' | tail -8", 30)

    def settings_lost(self):
        """Whether the app is running on OpenWrt without the settings of its install."""
        seen = self.device(f"P=$(pidof {self.app}) && echo running && tr '\\0' '\\n' < /proc/$P/environ", 20)
        return "running" in seen and "_COLLECTOR_URL=" not in seen

    def more_reports(self, count, seconds):
        before = len(self.reports())
        self.until("a report reaching the collector", seconds, lambda: len(self.reports()) >= before + count)
        return self.reports()[before:]

    def test(self, work):
        context = self.build(work)
        self.start(work)
        say(f"INFO  the {self.kind} gateway is booting ({self.image})")
        self.push(context)
        self.execution_environment()
        release = self.device("cat /etc/openwrt_release", 20)
        say("INFO  firmware: " + ", ".join(re.findall(r"DISTRIB_(?:ID|RELEASE|REVISION)='([^']+)'", release)))

        # prplOS can take minutes after a boot to resolve a name, and an
        # install before then fails to pull the image.
        self.until("the gateway resolving registry.lab", 300,
                   lambda: "rc=0" in self.device("nslookup registry.lab > /dev/null 2>&1; echo rc=$?", 20))
        answer = self.install()
        try:
            got = self.more_reports(3, 90)
        except Failed as error:
            if self.kind == "openwrt" and self.settings_lost():
                raise Failed(
                    f"the app runs and the gateway did not pass it its settings. That is the harness image, not the app: "
                    f"{self.image} is older than the fix.\nBuild a new one from the main branch of "
                    f"https://github.com/ispx-limited/cpe-labs: docker build -t openwrt-harness harness/openwrt/"
                ) from None
            raise Failed(f"installed, but {error}.\nThe install answered:\n{answer.strip()[-800:]}\n"
                         f"The gateway says:\n{self.state().strip()[-1500:]}") from None
        say("PASS  install: reports reach a collector outside the gateway")
        say(f"      {got[-1][:300]}")
        parsed = []
        for line in got:
            try:
                parsed.append(json.loads(line))
            except ValueError:
                raise Failed(f"a report is not JSON: {line[:300]}") from None
        errors = {str(r["error"]) for r in parsed if isinstance(r, dict) and r.get("error")}
        if errors and all(r.get("error") for r in parsed):
            raise Failed("the app runs and every measurement in it failed: " + "; ".join(sorted(errors))
                         + ".\nGive its settings a target the gateway can reach, such as SETTING_HOST=@collector and port 80")
        say("PASS  measurement: the app measures from inside the gateway")

        # prplOS 5.2.1 forgot an app when it was rebooted within half a minute
        # of the install, and kept it when it was left for 50 seconds.
        time.sleep(SETTLE)
        started = time.monotonic()
        self.reboot()
        try:
            self.more_reports(2, 240)
        except Failed:
            raise Failed("after a reboot, no report came for 240 seconds") from None
        back = int(time.monotonic() - started)
        uptime = []

        def read_uptime():
            found = re.search(r"^(\d+)\.\d+ ", self.device("cat /proc/uptime", 20), re.M)
            if found:
                uptime.append(int(found.group(1)))
            return bool(found)

        self.until("the console answering after the reboot", 90, read_uptime)
        if uptime[-1] > time.monotonic() - started:
            raise Failed("the gateway did not reboot, so a restart was not tested")
        say(f"PASS  reboot: reports came back by themselves within {back} seconds")

        self.uninstall()
        time.sleep(INTERVAL * 3)
        count = len(self.reports())
        time.sleep(INTERVAL * 3)
        if len(self.reports()) != count:
            raise Failed("reports kept coming after the app was uninstalled")
        say("PASS  uninstall: reports stopped")

    def remove(self):
        for name in (self.gateway, self.registry, self.collector):
            sh("docker", "rm", "-f", "-v", name, check=False)
        sh("docker", "network", "rm", self.id, check=False)
        if hasattr(self, "tag"):
            sh("docker", "rmi", self.tag, check=False)


def worker(kind, image, app, settings):
    def stop(*_):
        raise Failed("the test was stopped")

    signal.signal(signal.SIGTERM, stop)
    lab = Lab(kind, image, app, settings)
    result = f"RESULT: PASS on {kind}, emulated x86-64. NOT TESTED ON HARDWARE."
    with tempfile.TemporaryDirectory() as work:
        try:
            lab.test(work)
        except Exception as error:  # whatever went wrong, say so and clean up
            say("FAIL  " + str(error).replace("\n", "\n      "))
            result = f"RESULT: FAIL on {kind}"
        finally:
            lab.remove()
    say(result)


def follow(log, seconds):
    """Prints the log as it grows, until the result or the time is up."""
    deadline = time.monotonic() + seconds
    shown = 0
    while True:
        with open(log, encoding="utf-8") as handle:
            text = handle.read()
        sys.stdout.write(text[shown:])
        sys.stdout.flush()
        shown = len(text)
        result = re.search(r"^RESULT: (PASS|FAIL)", text, re.M)
        if result:
            return 0 if result.group(1) == "PASS" else 1
        if time.monotonic() > deadline:
            return 3
        time.sleep(1)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in GATEWAYS:
        sys.exit(__doc__.strip())
    kind, rest = sys.argv[1], sys.argv[2:]
    app = app_name()
    directory = os.path.join("target", "gateway-test")
    log, pidfile = os.path.join(directory, f"{kind}.log"), os.path.join(directory, f"{kind}.pid")

    running = False
    if os.path.exists(pidfile):
        with open(pidfile, encoding="utf-8") as handle:
            try:
                with open(f"/proc/{int(handle.read())}/cmdline", "rb") as process:
                    running = b"run-on-gateway" in process.read()
            except (OSError, ValueError):
                pass

    if rest != ["--wait"]:
        settings = {}
        for argument in rest:
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*=[^'\",{}()\s]*", argument):
                sys.exit(f"FAIL  {argument!r} is not SETTING=value, or holds a quote, comma, bracket or space")
            name, value = argument.split("=", 1)
            settings[name] = value
        if running:
            sys.exit(f"FAIL  a {kind} test is already running. See it with: --wait")
        if not os.path.exists("/dev/kvm"):
            sys.exit("FAIL  there is no /dev/kvm on this computer, and without it the gateway is too slow to test on")
        image = harness(kind)
        os.makedirs(directory, exist_ok=True)
        with open(log, "w", encoding="utf-8") as output:
            pid = os.fork()
            if pid == 0:
                os.setsid()
                os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
                os.dup2(output.fileno(), 1)
                os.dup2(output.fileno(), 2)
                worker(kind, image, app, settings)
                sys.stdout.flush()
                os._exit(0)
        with open(pidfile, "w", encoding="utf-8") as handle:
            handle.write(str(pid))
    elif not os.path.exists(log):
        sys.exit(f"FAIL  no {kind} test has been started in this app")

    code = follow(log, 85)
    if code == 3:
        if rest == ["--wait"] and not running:
            sys.exit("FAIL  the test ended without a result. Start it again")
        print(f"STILL RUNNING. Now run: python3 {os.path.abspath(sys.argv[0])} {kind} --wait")
    sys.exit(code)


if __name__ == "__main__":
    main()
