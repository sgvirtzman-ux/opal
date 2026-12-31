"""factory/bin/dashboard: serves factory/ on 127.0.0.1 only, reports one already
running, and refuses a port another program or another project's dashboard holds.
`--detach` leaves a server that outlives its starter."""
import http.server, importlib.machinery, importlib.util, os, shutil, signal, socket, subprocess, sys, threading, time, types, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, REPO, Checks, workdir

check = Checks()
DASH = str(REPO / "factory" / "bin" / "dashboard")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

def get(url):
    try:
        with OPENER.open(url, timeout=3) as r:
            return r.status, r.read()
    except OSError as e:
        return None, str(e).encode()

port = free_port()
server = subprocess.Popen([DASH, "--port", str(port)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=BASE_ENV)
try:
    line = server.stdout.readline().strip()
    check("prints its address", line == f"dashboard: http://127.0.0.1:{port}/dashboard.html", line)
    status, body = get(f"http://127.0.0.1:{port}/dashboard.html")
    check("serves the dashboard", status == 200 and b"<title>Opal</title>" in body, status)
    status, _ = get(f"http://127.0.0.1:{port}/config.json")
    check("serves the factory folder", status == 200, status)
    r = subprocess.run([DASH, "--port", str(port)], capture_output=True, text=True, env=BASE_ENV, timeout=20)
    check("a second start reports the running one", r.returncode == 0 and "already running" in r.stdout, r.stdout + r.stderr)
    try:  # an address other than loopback, if the machine has one
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.connect(("10.255.255.255", 1))
        ip = probe.getsockname()[0]; probe.close()
    except OSError:
        ip = None
    if ip and not ip.startswith("127."):
        status, _ = get(f"http://{ip}:{port}/dashboard.html")
        check(f"refuses connections on {ip} (localhost only)", status is None, status)
    else:
        print("SKIP localhost-only check: no non-loopback address on this machine")
finally:
    server.terminate(); server.wait()

other = http.server.ThreadingHTTPServer(("127.0.0.1", free_port()), http.server.SimpleHTTPRequestHandler)
threading.Thread(target=other.serve_forever, daemon=True).start()
r = subprocess.run([DASH, "--port", str(other.server_address[1])], capture_output=True, text=True, env=BASE_ENV, timeout=20)
check("a port held by another program: clear error", r.returncode == 1 and "taken by something else" in r.stderr, r.stderr)
r = subprocess.run([DASH, "--detach", "--port", str(other.server_address[1])], capture_output=True, text=True, env=BASE_ENV, timeout=30)
check("--detach says so too, and doesn't claim to serve", r.returncode == 1 and "taken by something else" in r.stderr and not r.stdout, r.stdout + r.stderr)
other.shutdown()

# ---- --detach: the server outlives whoever started it -----------------------------------------
port = free_port(); url = f"http://127.0.0.1:{port}/dashboard.html"
listeners = lambda: [int(p) for p in subprocess.run(["pgrep", "-f", f"dashboard --port {port} --stop-when-idle"],
                                                   capture_output=True, text=True).stdout.split()]
try:
    r = subprocess.run([DASH, "--detach", "--port", str(port)], capture_output=True, text=True, env=BASE_ENV, timeout=30)
    check("--detach prints the address and returns", r.returncode == 0 and r.stdout.strip() == f"dashboard: {url}", r.stdout + r.stderr)
    status, body = get(url)
    check("its server answers after the command ended", status == 200 and b"<title>Opal</title>" in body, status)
    pids = listeners()
    check("the server is one process in a session of its own", len(pids) == 1 and os.getsid(pids[0]) == pids[0] != os.getsid(0), pids)
    r = subprocess.run([DASH, "--detach", "--port", str(port)], capture_output=True, text=True, env=BASE_ENV, timeout=30)
    check("a second --detach reports the running one and starts none", r.returncode == 0 and "already running" in r.stdout and listeners() == pids, r.stdout + r.stderr)

    elsewhere = workdir("dashboard-other") / "factory"
    shutil.copytree(REPO / "factory", elsewhere, ignore=shutil.ignore_patterns("__pycache__", "jobs"))
    r = subprocess.run([str(elsewhere / "bin/dashboard"), "--detach", "--port", str(port)], capture_output=True, text=True, env=BASE_ENV, timeout=30)
    check("another project's dashboard on the port is named, not taken for this one",
          r.returncode == 1 and "another project" in r.stderr and (REPO / "factory").as_uri() in r.stderr, r.stdout + r.stderr)
finally:
    for pid in listeners():
        os.kill(pid, signal.SIGTERM)

# ---- It stops by itself once nobody has asked for a page for long ------------------------------
loader = importlib.machinery.SourceFileLoader("dashboard_script", DASH)
script = importlib.util.module_from_spec(importlib.util.spec_from_loader("dashboard_script", loader)); loader.exec_module(script)
class Stopped:
    calls = 0
    def shutdown(self): self.calls += 1
idle, script.time = Stopped(), types.SimpleNamespace(monotonic=time.monotonic, sleep=lambda s: naps.append(s))
naps = []
script.QuietHandler.last_request = time.monotonic() - script.IDLE_SECONDS - 1; script.stop_when_idle(idle)
check("idle for longer than the limit: it shuts down", idle.calls == 1 and not naps)
check.finish()
