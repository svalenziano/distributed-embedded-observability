"""Runs on the hub. Waits until the test line has arrived from every device,
or two minutes have passed, then prints who arrived."""
import json
import sys
import time
import urllib.parse
import urllib.request

port, number, expected = sys.argv[1], sys.argv[2], int(sys.argv[3])
query = f'app_name:="fleetlogs-test" "test {number}" | extract "from <device>" | uniq by (device, hostname)'
url = f"http://127.0.0.1:{port}/select/logsql/query?" + urllib.parse.urlencode({"query": query})
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

arrived = []
deadline = time.monotonic() + 120
while len(arrived) < expected and time.monotonic() < deadline:
    time.sleep(2)
    try:
        with opener.open(url, timeout=10) as reply:
            arrived = [json.loads(line) for line in reply]
    except OSError:
        pass  # VictoriaLogs is still starting
print(json.dumps({item["device"]: item["hostname"] for item in arrived}))
