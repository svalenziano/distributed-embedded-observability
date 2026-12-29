# Runs on a Yocto board. Makes the system logger send a copy of every line to
# the hub. The local log files carry on as before.
# site.yml sets NAME, and HUB as address:port. An empty HUB undoes the change.

mark='# added by fleet-logs-poc'
new=/tmp/fleetlogs.conf

find_logger() {
  for p in /proc/[0-9]*; do
    case $(cat "$p/comm" 2>/dev/null) in syslogd | rsyslogd) pid=${p#/proc/} program=$(readlink "$p/exe") ;; esac
  done
}

find_logger
old_pid=$pid
case $program in
  *busybox*)
    # The init script reads this file as shell code, so the last lines win.
    conf=/etc/syslog-startup.conf
    sed "/^$mark/,\$d" $conf >$new || exit 1
    [ -z "$(tail -c 1 $new)" ] || echo >>$new # the last line may lack a line break
    if [ -n "$HUB" ]; then
      local_targets=$(. $new; echo "$DESTINATION")
      printf '%s\n' "$mark" "DESTINATION=\"$local_targets remote\"" "REMOTE=$HUB" >>$new
    fi
    ;;
  *rsyslogd)
    conf=/etc/rsyslog.d/90-fleetlogs.conf
    mkdir -p /etc/rsyslog.d
    : >$new
    if [ -n "$HUB" ]; then
      printf '%s\n' "$mark" \
        "\$template FleetLogs,\"<%PRI%>1 %TIMESTAMP:::date-rfc3339% $NAME %APP-NAME% %PROCID% - -%msg:::sp-if-no-1st-sp%%msg%\"" \
        "*.* @$HUB;FleetLogs" >>$new
    fi
    ;;
  *)
    echo "The system logger is '$program'. This playbook only knows BusyBox and rsyslog."
    exit 1
    ;;
esac

if [ "$(cat $conf 2>/dev/null)" = "$(cat $new)" ]; then
  rm $new
  echo "Already set up."
  exit 0
fi

if [ -s $new ]; then cat $new >$conf; else rm $conf; fi
rm $new
/etc/init.d/syslog stop >/dev/null 2>&1
kill "$old_pid" 2>/dev/null # in case the init script lost track of it
sleep 1
/etc/init.d/syslog start >/dev/null 2>&1
sleep 1
find_logger
if [ "$pid" = "$old_pid" ]; then
  echo "The system logger did not start again."
  exit 1
fi
echo CHANGED
