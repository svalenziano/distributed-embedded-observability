#!/usr/bin/env python3
"""Send this machine's systemd journal to VictoriaLogs.

usage: journal-shipper.py HUB_URL NAME POSITION_FILE

New journal entries are posted in small batches. The position is saved only
after the hub has accepted a batch, so nothing is lost while the hub is down:
the journal itself is the buffer.
"""
import http.client
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request

HUB, NAME, POSITION_FILE = sys.argv[1:4]
URL = HUB + "/insert/jsonline?_stream_fields=hostname,app_name"
FIELDS = "MESSAGE,PRIORITY,SYSLOG_IDENTIFIER,_COMM,_PID,_SYSTEMD_UNIT"
LEVELS = ["emerg", "alert", "critical", "error", "warning", "notice", "info", "debug"]
BATCH = 1000

# The hub is on the local network, so ignore any proxy settings.
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def text(value):
    """journalctl prints text that is not valid UTF-8 as a list of byte values."""
    if isinstance(value, list):
        if all(isinstance(item, int) for item in value):
            return bytes(value).decode("utf-8", "replace")
        return " ".join(text(item) for item in value)
    return value or ""


def convert(entry):
    """Use the same field names as the syslog lines from the Yocto boards."""
    return {
        "_time": entry["__REALTIME_TIMESTAMP"],
        "_msg": text(entry.get("MESSAGE")).rstrip(),
        "hostname": NAME,
        "app_name": text(entry.get("SYSLOG_IDENTIFIER") or entry.get("_COMM")) or "unknown",
        "level": LEVELS[int(entry.get("PRIORITY") or 6)],
        "proc_id": text(entry.get("_PID")),
        "unit": text(entry.get("_SYSTEMD_UNIT")),
    }


def follow_journal(lines):
    command = ["journalctl", "--follow", "--no-tail", "--all", "--output=json",
               "--output-fields=" + FIELDS]
    try:
        with open(POSITION_FILE) as file:
            command.append("--after-cursor=" + file.read().strip())
    except FileNotFoundError:
        command.append("--since=-24h")  # first run: start with the last day
    with subprocess.Popen(command, stdout=subprocess.PIPE) as journal:
        for line in journal.stdout:
            lines.put(line)
    lines.put(None)


def send(body):
    delay = 1
    while True:
        try:
            opener.open(urllib.request.Request(URL, data=body), timeout=30).close()
            break
        except (OSError, http.client.HTTPException) as error:
            if delay == 1:
                print("cannot reach the hub, will keep trying:", error, flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 30)
    if delay > 1:
        print("the hub is back, catching up", flush=True)


def save_position(cursor):
    with open(POSITION_FILE + ".new", "w") as file:
        file.write(cursor)
    os.replace(POSITION_FILE + ".new", POSITION_FILE)


def main():
    lines = queue.Queue(maxsize=BATCH)
    threading.Thread(target=follow_journal, args=(lines,), daemon=True).start()
    while True:
        batch = [lines.get()]
        deadline = time.monotonic() + 1
        while len(batch) < BATCH and batch[-1] is not None:
            try:
                batch.append(lines.get(timeout=max(0, deadline - time.monotonic())))
            except queue.Empty:
                break
        entries = [json.loads(line) for line in batch if line]
        records = [record for record in map(convert, entries) if record["_msg"]]
        if records:
            send("\n".join(map(json.dumps, records)).encode())
        if entries:
            save_position(entries[-1]["__CURSOR"])
        if batch[-1] is None:
            sys.exit("journalctl stopped")


main()
