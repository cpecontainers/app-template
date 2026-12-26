# Writing an app for a gateway

For a coding agent, or a person, working on an app made from this
template. It holds what you could not guess from the code: what a gateway
withholds, and how to prove that the app works on one.
[docs/gateways.md](docs/gateways.md) has the detail for each firmware.

## What the app runs in

- **A container with one file in it, the app.** No shell, `ping`, `curl`
  or libc. Read `/proc` or open a socket instead.
- **A few megabytes of memory and disk, on flash that wears out.** Keep
  totals and not samples, and write no files. A TLS library costs about
  900 KB, more than twice the heartbeat. CI fails a binary over the
  budget.
- **No privileges.** Usually no ping socket. Time a TCP connect instead,
  and say in the report which was used.
- **Sometimes no `/etc/resolv.conf`.** Looking up a name can fail where
  connecting to an address works.
- **Settings only from environment variables,** and some firmware starts
  the app without them. Give each a default if a safe one exists.
- **stdout often goes nowhere.** The report posted to the collector is
  what an ISP sees, so a reason that is only on stderr is lost.
- **`/proc/net` describes the container,** unless it shares the gateway's
  network.
- **32-bit and big-endian processors** are among the targets.
- **The clock jumps** when the gateway first gets the time.
- **Wi-Fi, connected devices and DHCP leases** come from the gateway's
  data model, through [usp](https://github.com/cpecontainers/usp).

## What a report must do

One line of JSON, with `app`, `version` and `time`, on stdout and to the
collector. A measurement that failed is `null` with the reason in `error`,
never 0, and the app carries on. A setting it cannot use ends it with exit
code 2 and the setting's name on stderr.

## What the app needs

An ISP reads `spec.requires` in `app.yaml` to decide whether the app can
work on its gateways. List what the code uses, by the names that
`sh scripts/features.sh` prints. `required` means the app does nothing
useful without it.

## Proving it

```bash
sh scripts/check-app.sh                    # on this computer
python3 scripts/run-on-gateway.py prplos   # on emulated firmware, also openwrt
```

Each ends with a line that starts `RESULT:`. The app is finished when the
first says `PASS`, and works on a gateway when the second does. Report
those lines as they were printed, and say which was not run.

Either takes settings the app cannot run without, as `SETTING=value`. The
first expects an app that reports on an interval, as the template does. An
app of another kind, such as a DNS server, needs checks of its own: say
which `FAIL` lines do not apply and why.

The second takes about five minutes and needs Docker, `/dev/kvm` and a
harness image. Run it with nothing after it for how to use it.
