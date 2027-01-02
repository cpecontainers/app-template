# What a gateway gives an app

An app is installed into an execution environment the gateway's
firmware provides: usually an unprivileged Linux container with its own
root filesystem and little else. What follows is what to expect from
one and what to check, written from installs on three open gateway
firmwares. They agree on less than the standard suggests: the same app
needed a different install on each.

The [guides](https://cpecontainers.io/guides/ecosystems/) compare the three
in full, and say what the cpe-labs harnesses fix in each, which a real
gateway may not have.

Two rules first.

**What an app can do is a property of a firmware build, not of a
model.** The same hardware with another operator's firmware may have a
different execution environment or none. Say which build something was
run on, and promise nothing about another.

**Check by what the app does, not by what the gateway's tables say.**
The software modules tables report that a container exists and a
process is running. They do not report that it has a network, can reach
anything, or is doing its job. Most of the failures below leave the
deployment unit `Installed` and the execution unit `Active`.

## What to expect

- **Its own root filesystem and nothing of the host's.** No shell, no
  `ping`, no resolver library, often no `/etc/resolv.conf`. What the
  app needs, it carries.
- **No privileges.** No `CAP_NET_RAW`, so no raw sockets and usually no
  ping socket. Time a TCP connect instead and report which was used.
- **A few megabytes.** Memory and disk limits are set by the firmware.
  Read `Device.SoftwareModules.ExecEnv.{i}.AvailableMemory` and
  `AvailableDiskSpace` before choosing what to install.
- **The limit is enforced by killing the app.** The kernel ends the
  process when the container passes its memory limit, and the execution
  unit can go on reading `Active` with nothing running. Bound anything
  kept between reports by bytes, not by a count of entries whose size
  depends on the home, and have whatever starts the app start it again.
- **Output may go nowhere.** stdout and stderr are discarded on some
  runtimes and logged on others. An
  app that only prints cannot be seen from outside the gateway.
- **A network only if the install asks for one,** and then usually on a
  bridge behind the gateway, with a private address. An app measuring
  from there measures from inside the home, not from the line.
- **The gateway's firewall applies.** What leaves the container's
  bridge for the WAN is the firmware's decision.

## prplOS 5.2.1

Observed on the prpl Foundation's x86-64 image, execution environment
`generic` (`lxc:5.0.3`).

- **Wait for the execution environment before installing.** After a
  boot, `Device.SoftwareModules.ExecEnv.1.Status` takes about a minute
  to read `Up`, and an `InstallDU()` sent before then times out. On
  some first boots of a new gateway the execution environment never
  appears at all, and installs fail with fault 7223 until the gateway
  is rebooted.
- **It cannot pull a multi-architecture image.** Asked for one at
  `ghcr.io`, its puller is answered 404 for the manifest and the
  install fails with fault 7002: that registry serves an image index
  only to a client that asks for one. A tag that names one
  architecture's image by itself installs. The release workflow here
  publishes such tags beside the main one, as `<version>-amd64`,
  `<version>-arm64` and `<version>-armv7`. A reference by digest
  (`@sha256:`) failed the same way and is best avoided.
- **The UUID must be version 5.** A random one is refused with fault
  7002. This is the one failure that reports itself.
- **Without `NetworkConfig` the container has a loopback interface
  only.** The app starts and every measurement fails.
- **`NetworkConfig` is one table, not a list.** Written as
  `[{AccessInterfaces=[...]}]` the install succeeds and the setting is
  dropped. Read `ExecutionUnit.{i}.NetworkConfig.` back to see it took.
- **`Lan` alone reaches the gateway and nothing beyond it.** The
  gateway's resolver answers, so DNS measures, while everything bound
  for the WAN is dropped. Add `Wan`.
- **`EnvVariable` is a list of `Key` and `Value`,** and is how settings
  reach the app.
- **A USP Service needs the Broker's sockets asked for:**
  `HostObject=[{Source="/var/run/usp", Destination="/run/usp", Options="type=mount,bind,create=dir"}]`.
- An uninstall stops the process, an app comes back by itself after a
  reboot, and two apps run side by side.

## OpenWrt 24.10.8 with the iopsys TR-181 stack

Observed on OpenWrt 24.10.8 for x86-64 with swmodd and crun, execution
environment `oci`.

- **The install names the execution environment by path:**
  `ExecutionEnvRef="Device.SoftwareModules.ExecEnv.1"`. The image is
  pulled with skopeo, from a public registry as readily as a local one.
- **A network without asking.** Each container gets an interface on the
  LAN bridge, a lease from the gateway and a route out. There is no
  `NetworkConfig` to forget.
- **No `/etc/resolv.conf`.** An image that holds only a binary has no
  `/etc`, and nothing is mounted there. Use the default gateway as the
  resolver: it is the gateway's DNS forwarder.
- **A bundle tar gets more than an image.** `InstallDU()` also takes a tar
  of an OCI bundle over HTTP, and runs it as its `config.json` says. With no
  network namespace there, the app is on the gateway's network. The tar
  `rdkb/bundle.sh` makes installs here too.
- **The Broker's sockets are not there as shipped.** cpe-labs adds them to
  every container. Elsewhere the Broker has to be given them, and a bundle
  has to mount them.
- **`EnvVariable` is not applied on a first install, as shipped.** It is
  accepted and stored, and the container starts without it, so an app whose
  collector comes from a setting reports nowhere. cpe-labs fixes this.
- **stdout reaches the system log,** unlike on prplOS.
- **The gateway runs `grep`, `df` and `uname` inside the container** to
  fill in the execution unit's figures. In an image without them it
  logs an error each time and the figures stay empty. The app is not
  affected.
- An app comes back by itself after a reboot. An uninstall fails as
  shipped. cpe-labs fixes it, and gives the app 30 seconds to clean up.

## RDK-B 2026Q1

Observed on the RDK-B reference image for 64-bit Arm with dsm and
Dobby, execution environments `default`, `test` and `user`.

- **No image, and no registry.** The install URL is an `http://`
  address of a tar holding an OCI bundle: `config.json` and `rootfs/`
  at its top level. An app ships to this gateway as its own package
  around the same static binary. The URL's host needs a dot in it.
- **No install-time settings.** They are the `env` in the bundle's
  `config.json`, so a different setting is a different bundle.
  `rdkb/config.json` is the bundle's configuration and
  `rdkb/bundle.sh` makes one, with any settings given to it.
- **The bundle decides its own isolation.** With no network namespace
  in `config.json` the app shares the gateway's network: it measures
  from the gateway itself, and it could open a ping socket.
- **An install from the same URL uses the package it already has.** Give a
  new build a new URL. A download that fails is still reported `Installed`.
- **An app has half a second to stop,** as shipped. Undo what it did on the
  gateway in one message, prepared beforehand.
- **Bind-mount `/etc/resolv.conf`** from the gateway in `config.json`
  to give the app the gateway's resolver.
- **A 32-bit app runs on the 64-bit image.** Its kernel runs 32-bit
  Arm binaries, so the armv7 bundle ran there too, as a 32-bit process.
- **An app did not start after a reboot.** The deployment unit stayed
  `Installed` and the execution unit `Idle` until
  `SetRequestedState(RequestedState=Active)`. An uninstall stops the
  process.

## An app that cannot be reached by the Controller

On a gateway with a USP Broker, an app can register its own objects and
a Controller reads, configures and commands it through the gateway's
agent. Without one, the app needs three things of its own: somewhere to
report to, an identity the receiver can check, and a way to be given
settings. The heartbeat in this template has the first only. Design
the other two before putting an app on a fleet.
