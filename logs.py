#!/usr/bin/env python3
"""Talk to the hub from your laptop.

Mark a deployment, so it can be found next to the errors:
    python3 logs.py mark doorctl 1.1.0

Save logs as a text file that opens in lnav:
    python3 logs.py export 2h > all.log
    python3 logs.py export 1d 'level:error' > errors.log
    python3 logs.py export 30m 'hostname:"10.0.0.21"' > board-1.log

The hub is taken from inventory.yml. Through an SSH tunnel, use HUB=localhost.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import urllib.parse
import urllib.request


def hub():
    if "HUB" in os.environ:
        return os.environ["HUB"]
    # Python can't read YAML without an extra package, so let Ansible do it.
    path = pathlib.Path(__file__).with_name("inventory.yml")
    try:
        output = subprocess.check_output(["ansible-inventory", "-i", str(path), "--list"])
        inventory = json.loads(output)
        return inventory["_meta"]["hostvars"][inventory["hub"]["hosts"][0]]["ansible_host"]
    except FileNotFoundError:
        sys.exit("Can't find ansible-inventory, which comes with Ansible. Install Ansible, or set HUB=<address>.")
    except (OSError, subprocess.CalledProcessError, LookupError) as error:
        sys.exit(f"Can't read the hub's address from {path.name}: {error!r}")


def post(path, body):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(f"http://{hub()}:9428{path}", data=body.encode(), timeout=300)


def mark(app, version):
    record = {"_msg": f"app={app} version={version}", "app_name": "deploy", "hostname": "laptop", "level": "notice"}
    post("/insert/jsonline?_stream_fields=hostname,app_name", json.dumps(record)).close()
    print("Marked. Search for app_name:deploy to find it.")


def export(since, search="*"):
    fields = "_time, hostname, app_name, proc_id, level, _msg"
    query = f"_time:{since} ({search}) | fields {fields}"
    lines = []
    with post("/select/logsql/query", urllib.parse.urlencode({"query": query})) as reply:
        for line in reply:
            entry = json.loads(line)
            app = entry.get("app_name", "-")
            if entry.get("proc_id"):
                app += f"[{entry['proc_id']}]"
            text = f"{entry['_time']} {entry.get('hostname', '-')} {app}: {entry.get('level', 'info')}: {entry['_msg']}"
            lines.append((entry["_time"].rstrip("Z"), text))
    for _, text in sorted(lines, key=lambda line: line[0]):
        print(text)
    print(f"{len(lines)} lines", file=sys.stderr)


if hasattr(signal, "SIGPIPE"):  # stay quiet when the output is piped into head or less
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

commands = {"mark": (mark, 2, 2), "export": (export, 1, 2)}
name, args = (sys.argv + [""])[1], sys.argv[2:]
if name not in commands or not commands[name][1] <= len(args) <= commands[name][2]:
    sys.exit(__doc__)
try:
    commands[name][0](*args)
except OSError as error:
    detail = error.read().decode() if hasattr(error, "read") else error
    sys.exit(f"The hub at {hub()} said: {detail}")
