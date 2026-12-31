"""UI and UX reviewers through T3 Code: their own port and browser session, a port that is taken, no browser, a page
nobody looked at, cancel and retry, and `job t3 cleanup`, which stops only the server its attempt left and never
another job's. Real local servers on ports of this suite's own; a stand-in `agent-browser` that logs its calls."""
import json, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from t3_support import COORD, T3Factory, attempt, gated, launch, write_output

check = Checks()
tools = workdir("fake-browser"); calls = tools / "calls.log"
(tools / "agent-browser").write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\n', encoding="utf-8"); (tools / "agent-browser").chmod(0o755)
calls.write_text("", encoding="utf-8")
BASE = 47100
f = T3Factory("t3-browser", range(1, 20), lambda c: c.update(ports={"base": BASE, "step": 10}, t3_max_tasks=30))
f.env["PATH"] = f"{tools}{os.pathsep}{f.env['PATH']}"
said = lambda r: (r.returncode, r.stdout, r.stderr)
servers = []


def serve(port):
    p = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=tools,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    servers.append(p)
    end = time.monotonic() + 10
    while not listening(port) and time.monotonic() < end:
        time.sleep(0.05)
    return p


def listening(port):
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def next_(jid):
    r = f.act(COORD, "t3", "next", jid)
    return r.stdout.splitlines() if r.returncode == 0 else [r.stderr]


def finish(jid, child, r, word="PASS", access=None, status="completed"):
    if access is not None:
        write_output(f, jid, child, "access.json", json.dumps(access))
    write_output(f, jid, child, f"review-{r}.md", f"VERDICT: {word}\n\n## Summary\n- x\n")
    return f.act(COORD, "t3", "update", jid, child.id, stdin=child.result(status, child.args["target"]["model"], f"VERDICT: {word}"))


SEEN = lambda port: {"cli": {"agent-browser": True}, "looked_at": f"http://127.0.0.1:{port}/"}
state = lambda jid, c: attempt(f, jid, c)["state"]
try:
    f.start()
    # ---- Two lenses at once, each with its own port and session ----------------------------
    j = gated(f, "1", "low", "ui"); ux_port, ui_port = BASE + 11, BASE + 12
    check("ui jobs route code, ux and ui, and all may start", next_(j) == ["DISPATCH reviewer-code", "DISPATCH reviewer-ux", "DISPATCH reviewer-ui"], next_(j))
    ux, ui = launch(f, j, "reviewer-ux"), launch(f, j, "reviewer-ui")
    text = lambda c: (f.dir(j) / "attempts" / c.id / "brief.md").read_text(encoding="utf-8")
    check("each has the job's session and port for its lens, on one gated commit",
          f"`{j}-ux` and port {ux_port} only" in text(ux) and f"`{j}-ui` and port {ui_port} only" in text(ui)
          and attempt(f, j, ux)["commit"] == attempt(f, j, ui)["commit"] == f.gated(j))
    check("and is told to keep each browser command plain, so a sandbox's rule knows it",
          all("Run each `agent-browser` command by itself" in text(c) for c in (ux, ui)))
    ux_server = serve(ux_port)
    code = launch(f, j, "reviewer-code")
    check("a lens at work on its port doesn't hold up another", state(j, code) == "launched")
    r = finish(j, ui, "ui", access=SEEN(ui_port))
    check("a lens that looked at the page is taken", state(j, ui) == "completed" and f.state(j)["reviews"]["ui"] == "PASS", said(r))

    # ---- A server left behind -------------------------------------------------------------------
    other = serve(BASE + 91)  # another job's, on its own port
    r = f.act(COORD, "t3", "cleanup", j, ux.id)
    check("a running attempt's server isn't touched", r.returncode == 1 and listening(ux_port), said(r))
    f.act(COORD, "t3", "cancel", j, ux.id)
    f.act(COORD, "t3", "update", j, ux.id, stdin=ux.result("interrupted"))
    want = f"RUN factory/bin/job t3 cleanup {j} {ux.id}"
    check("a cancelled lens that left its server is cleaned up first", state(j, ux) == "cancelled" and want in next_(j), next_(j))
    r = f.act(COORD, "t3", "dispatch", j, "reviewer-ux")
    check("its retry doesn't start on the port before that", r.returncode == 1 and f"needs port {ux_port}" in r.stderr, said(r))
    calls.write_text("", encoding="utf-8")
    r = f.act(COORD, "t3", "cleanup", j, ux.id)
    ux_server.wait(10)
    check("cleanup stops that server and closes that session, and no other", r.returncode == 0 and not listening(ux_port) and listening(BASE + 91)
          and calls.read_text(encoding="utf-8") == f"--session {j}-ux close\n", (said(r), calls.read_text(encoding="utf-8")))
    check("then the lens runs again", "DISPATCH reviewer-ux" in next_(j), next_(j))
    ux = launch(f, j, "reviewer-ux")

    # ---- A verdict nobody looked for ------------------------------------------------------------
    r = finish(j, ux, "ux", access={"cli": {"agent-browser": True}})
    check("a PASS from a lens that names no page doesn't count", state(j, ux) == "failed" and "which page it looked at" in r.stdout
          and f.state(j)["reviews"]["ux"] == "pending", said(r))
    ux = launch(f, j, "reviewer-ux")
    r = finish(j, ux, "ux", access={"cli": {"agent-browser": "command not found"}, "looked_at": "none"})
    check("nor one from a session with no browser, which is named", state(j, ux) == "blocked" and "cli agent-browser: command not found" in r.stdout, said(r))
    ux = launch(f, j, "reviewer-ux")
    r = finish(j, ux, "ux", "CHANGES", access={"cli": {"agent-browser": True}, "looked_at": "none: the branch changes only a script"})
    check("a change that shows on no page may be judged without one, if it says why", state(j, ux) == "completed", said(r))
    finish(j, code, "code")
    check("a blocking lens sends the job back", next_(j) == [f"RUN factory/bin/job advance {j} build"], next_(j))

    # ---- A port that isn't ours --------------------------------------------------------------------
    j2 = gated(f, "3", "low", "ui"); port = BASE + 10 * int(j2[:3]) + 2
    stranger = serve(port)
    time.sleep(3.2)  # it began well before any attempt here
    r = f.act(COORD, "t3", "dispatch", j2, "reviewer-code")
    check("a round doesn't start while a lens's port is taken, and says which", r.returncode == 1 and f"reviewer-ui needs port {port}" in r.stderr
          and "attempts" not in f.state(j2), said(r))
    stranger.terminate(); stranger.wait(10)
    ui = launch(f, j2, "reviewer-ui")
    r = finish(j2, ui, "ui", access=SEEN(port)); time.sleep(3.2)
    stranger = serve(port)  # someone starts one there after the attempt ended
    r = f.act(COORD, "t3", "cleanup", j2, ui.id)
    check("cleanup leaves a process that didn't start during the attempt", r.returncode == 1 and "ask the user" in r.stderr and listening(port), said(r))
    stranger.terminate(); stranger.wait(10)

    # ---- Advisory ------------------------------------------------------------------------------------
    f.set_config(lambda c: c.update(advisory_reviewers=["ux"]))
    j3 = gated(f, "4", "low", "ui"); kids = {r: launch(f, j3, f"reviewer-{r}") for r in ("code", "ux", "ui")}
    p = BASE + 10 * int(j3[:3])
    finish(j3, kids["code"], "code"); finish(j3, kids["ux"], "ux", "CHANGES", SEEN(p + 1)); finish(j3, kids["ui"], "ui", "PASS", SEEN(p + 2))
    check("an advisory lens's CHANGES don't hold the job", next_(j3) == [f"RUN factory/bin/job advance {j3} approve"], next_(j3))
    check("another job's server ran through all of it", other.poll() is None and listening(BASE + 91))
finally:
    for p in servers:
        p.kill()
check.finish()
