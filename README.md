# Fleet logs, proof of concept

Collects the logs from your Debian nodes and Yocto boards on one Debian node, the hub. You search them all on one web page. It runs offline.

This is logs only. Metrics, Grafana and alerts can come later.

| Device | What this adds |
|---|---|
| Hub | [VictoriaLogs](https://docs.victoriametrics.com/victorialogs/) and the collected logs in `/data/fleetlogs`, plus one service |
| Debian nodes | A small script in `/data/fleetlogs` that sends the journal, plus one service |
| Yocto boards | Three lines at the end of `/etc/syslog-startup.conf`, or one file in `/etc/rsyslog.d` if the board uses rsyslog |

## What you need

- **Ansible 2.16 or newer on your laptop.** On Ubuntu 24.04 or later: `sudo apt install ansible`. On older versions: `pipx install ansible-core`.
- **SSH access to each device.**
- **Python 3 on the Debian nodes.** The boards don't need it.

On WSL, unzip this in your Linux home folder. Ansible ignores the settings here if they sit under `/mnt/c`.

## Set it up

1. Put your addresses and usernames in `inventory.yml`.
2. Look before you change anything:

   ```sh
   ansible-playbook check.yml
   ```

   It says "Ready" for each device, or marks what to fix with PROBLEM.
3. If `check.yml` says a clock is off, set them all from your laptop. See [Set the clocks](#set-the-clocks) first.

   ```sh
   ansible-playbook sync-clocks.yml
   ```

4. Set everything up:

   ```sh
   ansible-playbook site.yml
   ```

   It ends by logging a test line on every device and waiting for it on the hub.
5. Open the address it prints, `http://<hub>:9428/select/vmui/`.

### Logging in

- If `sudo` asks for a password on your devices, add `-K` to each command.
- If you log in with a password instead of a key, add `--ask-pass`. That needs `sudo apt install sshpass`.
- If you see `REMOTE HOST IDENTIFICATION HAS CHANGED`, or `Host Key checking is enabled` with `--ask-pass`, the device has a new SSH key. An update can cause that. If you expected it, run `ssh-keygen -R <ip>` and try again.
- If a board answers `sudo: not found`, use one of the two settings under `yocto` in `inventory.yml`.

## Searches to start with

| Search | Finds |
|---|---|
| `level:error` | Lines logged as errors |
| `level:error or i(error) or i(exception)` | Also errors that a program printed as plain text |
| `hostname:"10.0.0.21"` | One device. BusyBox boards show up as their IP address, the others by their name in `inventory.yml` |
| `app_name:doorctl` | One application |
| `app_name:deploy` | Your deployment markers |

Set the time range at the top right. "Group by" above the chart splits it by device or application.

## Set the clocks

Lines from the Yocto boards get the hub's time when they arrive. Lines from a Debian node keep that node's own time, so a wrong clock puts its errors at the wrong point on the chart. The hub drops lines that are more than 30 days old or 2 days ahead, without an error. The web page's time range goes by your laptop's clock.

`check.yml` shows how far each device is from your laptop. To set them all from your laptop:

```sh
ansible-playbook sync-clocks.yml
```

- It's accurate to a second or two. Clocks drift, so run it again before each test.
- If it says `NOT SAVED` for a device, run it again after that device reboots.
- The clocks jump, which can upset running apps. Run it when that's safe.
- If a device already gets its time from somewhere else, fix that source instead. It would overwrite this.

This is a stopgap. The lasting fix is NTP, with the hub as the server.

## Apps that write their own log files

Only lines that go through syslog on the boards, or the journal on the Debian nodes, reach the hub. An app that opens its own file, such as `/var/log/doorctl.log`, skips both. Check for this before you test a deployment.

### Find them

This lists every program that has a log file open right now:

```sh
ansible yocto:debian -m raw -a 'for f in /proc/[0-9]*/fd/*; do t=$(readlink -f "$f"); case $t in */log/*) echo "$(cat "${f%/fd/*}/comm") $t" ;; esac; done | sort -u'
```

Ignore `syslogd`, `rsyslogd`, `systemd-journal` and `journalctl`. Any other program in the list writes its own file. A program that opens its file only for a moment won't show up, so also look for files in `/var/log` that keep growing.

### Send them to the hub

For the trial, pass each new line on to the system logger. Run this as root on the device, with your own file and app name.

On a Yocto board with SysVinit:

```sh
echo 'fwd1:2345:respawn:/bin/sh -c "tail -n 0 -F /var/log/doorctl.log | logger -t doorctl"' >> /etc/inittab
telinit q
```

Use `fwd2` for a second file. To undo it, delete the line and run `telinit q` again.

On a Debian node:

```sh
systemd-run --unit=forward-doorctl -p Restart=always sh -c 'tail -n 0 -F /var/log/doorctl.log | logger -t doorctl'
```

This lasts until the next reboot. To undo it sooner, run `systemctl stop forward-doorctl`.

What to expect:

- Every line arrives with the level `notice`, so `level:error` misses these errors. Use the `i(error) or i(exception)` search instead.
- `site.yml` doesn't do this for you. If a reboot or an update removes it, run the commands again.
- On a board, the lines also go into `/var/log/messages`, which pushes older lines out of that file sooner.
- Don't follow a file that the system logger writes itself, such as `/var/log/messages` or `/var/log/syslog`. Its lines would be logged again and again.

In the long run, have the app log through syslog. Or build rsyslog into the image, because its `imfile` module follows files by itself.

## Try it on a bad deployment

Start with simulated errors, so you know what a spike looks like:

```sh
ansible yocto -m raw -a 'i=0; while [ $i -lt 200 ]; do logger -t doorctl -p user.err "simulated error $i"; i=$((i+1)); done'
```

Then do it for real:

1. Mark the moment: `python3 logs.py mark "deploy v1.1.0 of doorctl"`
2. Install the noisy build the way you normally do.
3. As soon as the device is back, run `ansible-playbook site.yml` again.
4. Search for `level:error or i(error) or i(exception)` and look for the jump after the marker.

Don't skip step 3. An update that replaces the root filesystem also removes this setup from the device. A Debian node then catches up on what it logged since it started. A Yocto board doesn't, so its errors from before step 3 stay on the board.

## After a reboot or an update

Run `ansible-playbook site.yml` again. It puts back whatever is missing and leaves the rest alone. The collected logs are on `/data`, so they stay.

To see which devices have gone quiet, run `ansible-playbook verify.yml`.

## Get logs onto your laptop

```sh
python3 logs.py export 2h > all.log
python3 logs.py export 1d 'level:error' > errors.log
```

The files open in `lnav`, with log levels recognised.

If you can only reach the hub over SSH, open a tunnel with `ssh -L 9428:localhost:9428 admin@<hub>`. Then browse to `http://localhost:9428/select/vmui/`, and put `HUB=localhost` in front of the `logs.py` commands.

## Remove it

```sh
ansible-playbook remove.yml                        # keeps the collected logs
ansible-playbook remove.yml -e delete_logs=true    # deletes them too
```

## Good to know

- **Limits.** The hub keeps 30 days or 5 GB of logs, whichever comes first, and uses at most 1 GB of memory. Change this in `group_vars/all.yml`.
- **Disk space.** The hub refuses all logs while `/data` has less than 1 GB free. `check.yml` warns you.
- **When the hub is down.** Debian nodes wait and then catch up. BusyBox boards don't, because they send each line once and don't keep track.
- **Long lines from boards.** With Yocto's default settings, BusyBox cuts messages at about 225 characters.
- **No password.** Anyone on the network can read the logs, so this is only for a closed network.

## Building it into your images later

- **Yocto:** set `DESTINATION="file remote"` and `REMOTE=<hub>:5514` in the image's `syslog-startup.conf`.
- **Debian:** ship `journal-shipper.py` and its service file. Or use Debian's own `systemd-journal-remote` package. This trial avoids it because the package has to match the exact systemd version on each node, which an image build takes care of. It names fields differently, for example `_HOSTNAME` instead of `hostname`.

## Tested with

Simulated devices, not your hardware:

- Nodes with systemd 257 (the version in Debian 13) and 255, a throwaway overlay root and a separate `/data`
- Boards with BusyBox 1.36, SysVinit and Yocto 5.0's own syslog script, and with rsyslog. No Python, `sudo` or SFTP
- Reboots, A/B updates, a hub outage, removal and setting up again
- Apps that write their own log file, including when the file is rotated or emptied
- Ansible 2.16 and 2.22

VictoriaLogs 1.57.0 is included as `files/victoria-logs-prod`, unchanged from its [GitHub release](https://github.com/VictoriaMetrics/VictoriaLogs/releases/tag/v1.57.0), under the Apache 2.0 licence.
