# Runs on every device and only reads. Works in Debian's shell and in BusyBox.
# check.yml sets ROLES, LAPTOP_TIME, DATA_PARENT, HTTP_PORT, SYSLOG_PORT and MIN_FREE.

line() { printf '%-9s%s\n' "$1" "$2"; }
note() { line NOTE "$1"; }
bad() { line PROBLEM "$1"; }
is() { case " $ROLES " in *" $1 "*) return 0 ;; esac; return 1; }

line system "$(. /etc/os-release; echo "$PRETTY_NAME"), $(uname -m), kernel $(uname -r), host name $(hostname)"
[ "$(id -u)" = 0 ] || bad "this is not running as root, see 'Logging in' in the README"

skew=$(($(date +%s) - LAPTOP_TIME))
line clock "$(date -u '+%Y-%m-%d %H:%M') UTC"
if [ "$skew" -gt 60 ] || [ "$skew" -lt -60 ]; then
  if is yocto; then
    note "the clock is $skew seconds off from your laptop. That's harmless, the hub stamps these logs on arrival"
  else
    note "the clock is $skew seconds off from your laptop. Its logs keep that time, so run sync-clocks.yml before site.yml"
  fi
fi

root=$(awk '$2 == "/" { type = $3 } END { print type }' /proc/mounts)
line root "$root"
[ "$root" != overlay ] || note "the root is an overlay, so a reboot or update may undo the setup. Rerun site.yml after one"
[ -w /etc ] || bad "/etc is read-only"

if is hub || is debian; then
  if [ ! -d "$DATA_PARENT" ]; then
    bad "$DATA_PARENT does not exist"
  elif [ "$(stat -L -c %d "$DATA_PARENT")" = "$(stat -c %d /)" ]; then
    bad "$DATA_PARENT is part of the root filesystem, so nothing in it would survive an update"
  else
    line data "$(df -h "$DATA_PARENT" | awk 'NR == 2 { print $4 " free of " $2 }')"
  fi
  line systemd "$(systemctl --version | head -n 1)"
  if command -v python3 >/dev/null; then line python "$(python3 --version)"
  else bad "python3 is missing, and Ansible needs it on the Debian nodes"; fi
fi

if is hub; then
  line memory "$(awk '/^MemAvailable/ { print int($2 / 1024) " MB available" }' /proc/meminfo)"
  [ "$(uname -m)" = x86_64 ] || bad "the bundled VictoriaLogs is for 64-bit Intel"
  mounted_at=$(df -P "$DATA_PARENT" 2>/dev/null | awk 'NR == 2 { print $6 }')
  if grep " $mounted_at [^ ]* [^ ]*noexec" /proc/mounts >/dev/null; then bad "$DATA_PARENT is mounted noexec, so programs on it cannot start"; fi
  free=$(df -Pk "$DATA_PARENT" 2>/dev/null | awk 'NR == 2 { print $4 }')
  [ "${free:-0}" -gt $((MIN_FREE / 1024)) ] || bad "$DATA_PARENT has less free space than min_free_disk in group_vars/all.yml, so the hub would refuse all logs"
  taken=$(ss -Hlntup 2>/dev/null | grep -E ":($HTTP_PORT|$SYSLOG_PORT) " | grep -v victoria-logs)
  [ -z "$taken" ] || bad "a port this needs is already in use: $taken"
fi

if is yocto; then
  logger=none
  for p in /proc/[0-9]*; do
    case $(cat "$p/comm" 2>/dev/null) in syslogd | rsyslogd | syslog-ng) logger=$(readlink "$p/exe") ;; esac
  done
  case $logger in
    *busybox*)
      line syslog "BusyBox"
      [ -f /etc/syslog-startup.conf ] || bad "/etc/syslog-startup.conf is missing, so I don't know how syslogd is started"
      ;;
    *rsyslogd) line syslog "rsyslog" ;;
    *) bad "the system logger is '$logger'. This playbook only knows BusyBox and rsyslog" ;;
  esac
  [ -x /etc/init.d/syslog ] || bad "/etc/init.d/syslog is missing, so I can't restart the logger"
fi
exit 0
