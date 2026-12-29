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
import re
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


def level(priority):
    """An entry can hold several priorities, or something that isn't one. Use the most serious."""
    valid = [int(word) for word in text(priority).split() if word in list("01234567")]
    return LEVELS[min(valid, default=6)]


def convert(entry):
    """Use the same field names as the syslog lines from the Yocto boards."""
    return {
        "_time": entry["__REALTIME_TIMESTAMP"],
        "_msg": text(entry.get("MESSAGE")).rstrip(),
        "hostname": NAME,
        "app_name": text(entry.get("SYSLOG_IDENTIFIER") or entry.get("_COMM")) or "unknown",
        "level": level(entry.get("PRIORITY")),
        "proc_id": text(entry.get("_PID")),
        "unit": text(entry.get("_SYSTEMD_UNIT")),
    }


def parse(line):
    """Returns the record to send and its position, or None for an unreadable entry."""
    try:
        entry = json.loads(line)
        return convert(entry), entry["__CURSOR"]
    except Exception as error:  # one bad entry must not stop the rest
        print("skipped a journal entry that can't be read:", repr(error), flush=True)
        return None


def where_to_start():
    try:
        with open(POSITION_FILE, errors="replace") as file:
            cursor = file.read().strip()
    except FileNotFoundError:
        cursor = ""
    boot = re.search(r"(?:^|;)b=([0-9a-f]{32});", cursor)
    if not boot:
        return ["--since=-24h"]  # first run, or a damaged file: start with the last day
    known = subprocess.run(["journalctl", "--quiet", "--lines=1", "--output=json", "--output-fields=_BOOT_ID",
                            "_BOOT_ID=" + boot[1]], stdout=subprocess.PIPE, check=True).stdout
    if known:
        return ["--after-cursor=" + cursor]
    # The journal was wiped since then, so everything in it is new. Don't search
    # by time here: if the clock was set back, that would skip the new entries.
    return []


def follow_journal(lines, start):
    command = ["journalctl", "--follow", "--no-tail", "--all", "--output=json",
               "--output-fields=" + FIELDS]
    with subprocess.Popen(command + start, stdout=subprocess.PIPE) as journal:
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
    threading.Thread(target=follow_journal, args=(lines, where_to_start()), daemon=True).start()
    while True:
        batch = [lines.get()]
        deadline = time.monotonic() + 1
        while len(batch) < BATCH and batch[-1] is not None:
            try:
                batch.append(lines.get(timeout=max(0, deadline - time.monotonic())))
            except queue.Empty:
                break
        entries = [entry for entry in map(parse, filter(None, batch)) if entry]
        records = [record for record, _ in entries if record["_msg"]]
        if records:
            send("\n".join(map(json.dumps, records)).encode())
        if entries:
            save_position(entries[-1][1])
        if batch[-1] is None:
            sys.exit("journalctl stopped")


main()
