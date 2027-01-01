"""Opal Works (factory/floor.html, factory/floor/): the floor page beside the board.

Served by factory/bin/dashboard under its own title; no network, no ES
modules, no markup built from job text; its tables agree with factory/bin/job,
factory/config.json and the board; no colors but the board's; every reviewer
has a lens station, a prop and a motion; the demo's scenarios cover every stage
and every case the world draws. Where `node` is on PATH, the page's data,
world-state and motion layers also run on their own, with no browser: every job
lands once, at its stage's district; unknown stages, done aging and repo colors
behave as on the board; events come from diffing one poll against the last; the
crew, the lens stations, the people and a product's facets follow from the jobs
alone; a reject slides down its own scrap flume, the one that lights, and no
other move uses one; the demo walks each scenario. Without node those checks
are skipped, and say so.

The scrap flumes bake dim and light only while a job slides down one, fading
like a district's lights and going down with the power.

The alarm (a job that needs a human) is held to its limits here, from the plain
numbers in tables.js: the accident, the siren and the rescue start in that
order and are over inside ten seconds; the settled beacon pulses once a second
at most; nothing flashes more than three times a second; no full-screen light
changes by more than a tenth in a frame; the hand-off never uses it.

So are sound (synthesized from the notes in tables.js, never a file; off until
turned on and silent until a click or a key; the siren quiet and six seconds
at most), the settings (the URL wins over what was remembered, and a
localStorage that throws breaks nothing), the kiosk, what the page gives up
when frames are short and in which order, the pools that are capped, and
accessibility: the HUD's text contrast, focus rings, the keys, less motion,
and an announcer that speaks no faster than once every three seconds.

The camera moved by hand (camera.js, and `free` in tables.js) is held to its
limits too: how close it goes against the Tour camera, a bake that is large
enough for it, and, with node, a view that never leaves the overview's frame."""
import ast, json, os, re, shutil, socket, subprocess, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, REPO, Checks

check = Checks()
FACTORY = REPO / "factory"
WORLD = FACTORY / "floor"
DASH = str(FACTORY / "bin" / "dashboard")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
read = lambda p: p.read_text(encoding="utf-8")

page = read(FACTORY / "floor.html")
board = read(FACTORY / "dashboard.html")
scripts = re.findall(r'<script src="([^"]+)"></script>', page)
sources = {"floor.html": page, **{p.relative_to(FACTORY).as_posix(): read(p) for p in sorted(WORLD.rglob("*"))
                                  if p.is_file() and "LICENSE" not in p.name}}

# ---- Served by the dashboard server, under its own title ---------------------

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
server = subprocess.Popen([DASH, "--port", str(port)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          encoding="utf-8", env=BASE_ENV)
try:
    server.stdout.readline()
    base = f"http://127.0.0.1:{port}/"
    status, body = get(base + "floor.html")
    check("the dashboard server serves floor.html", status == 200, status)
    check("its title is Opal Works", b"<title>Opal Works</title>" in body and b"<title>Opal</title>" not in body)
    status, body = get(base + "dashboard.html")
    check("the board keeps the title the server looks for", status == 200 and b"<title>Opal</title>" in body, status)
    missing = [s for s in scripts if get(base + s)[0] != 200]
    check("every script the page loads is served", scripts and not missing, missing or "no scripts found")
    r = subprocess.run([DASH, "--port", str(port)], capture_output=True, text=True, encoding="utf-8", env=BASE_ENV, timeout=20)
    check("a second start still reports the running one", r.returncode == 0 and "already running" in r.stdout, r.stdout + r.stderr)
finally:
    server.terminate(); server.wait()

# ---- No network, no modules, no markup from job text -------------------------

def code(text):
    """The text without its comments."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(^|\s)//.*$", "", text)

stripped = {name: code(text) for name, text in sources.items()}
found = lambda pattern: sorted(name for name, text in stripped.items() if re.search(pattern, text))
check("no http(s) URL outside comments", not found(r"(?i)https?://"), found(r"(?i)https?://"))
check("no protocol-relative URL", not found(r"""(?i)(src|href)\s*=\s*["']//|url\(\s*["']?//"""))
check("everything the page links is inside factory/",
      all(not u.startswith(("/", "..")) and ":" not in u for u in re.findall(r'(?:src|href)="([^"]+)"', page)))
check("the only reads are fetch() in main.js", found(r"\bfetch\(") == ["floor/main.js"], found(r"\bfetch\("))
other = r"XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|serviceWorker|new Worker"
check("no other way out to the network", not found(other), found(other))
module = r"""(?m)type\s*=\s*["']module["']|^\s*(import|export)\b|\bimport\s*\("""
check("no ES modules: classic scripts only", not found(module), found(module))
check("scripts load from factory/floor/, in the page", scripts and all(s.startswith("floor/") and s.endswith(".js") for s in scripts), scripts)
check("styles are in the page, not a stylesheet the OS could mislabel", 'rel="stylesheet"' not in page and "<style>" in page)
markup = r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|createContextualFragment"
check("job text is never written as markup", not found(markup), found(markup))

# ---- The tables agree with the factory and the board -------------------------

m = re.search(r"/\* tables:begin \*/(.*)/\* tables:end \*/", sources["floor/tables.js"], re.S)
tables = json.loads(m.group(1))
job_src = read(FACTORY / "bin" / "job")
transitions = ast.literal_eval(re.search(r"(?ms)^TRANSITIONS = (\{.*?^\})", job_src).group(1))
terminal = ast.literal_eval(re.search(r"(?m)^TERMINAL = (\{.*\})$", job_src).group(1))
check("transitions match factory/bin/job", {k: set(v) for k, v in tables["transitions"].items()} == transitions)
check("terminal stages match factory/bin/job", set(tables["terminal"]) == terminal)
stages = {s["stage"]: s for s in tables["stages"]}
every = set(transitions) | {t for ts in transitions.values() for t in ts} | terminal
check("every stage the factory has is a station", set(stages) == every, set(stages) ^ every)
districts = {d["id"] for d in tables["districts"]}
check("every station is in a district", all(s["district"] in districts for s in tables["stages"]) and tables["unknown"]["district"] in districts)
held, drafting = stages["needs-decision"], stages["spec"]
apart = lambda a, b: a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]
check("a spec held for a decision rests at the Drafting Table, clear of the spec being written, and isn't at work",
      held["district"] == drafting["district"] == "blueprint" and not held.get("live") and apart(held["area"], drafting["area"])
      and all(v >= 0 for v in held["area"]) and held["area"][0] + held["area"][2] <= 1 and held["area"][1] + held["area"][3] <= 1, held)
check("a belt takes it there and back, and a chute to the scrap heap",
      ["spec", "needs-decision", "belt"] in tables["edges"] and ["needs-decision", "rejected", "chute"] in tables["edges"])
shelf = stages["parked"]
check("a parked job rests at the Receiving Dock, clear of intake and needs-info, in Needs human, neither at work nor done",
      shelf["district"] == "receiving" and shelf["column"] == "Needs human" and not shelf.get("live") and not shelf.get("done")
      and apart(shelf["area"], stages["intake"]["area"]) and apart(shelf["area"], stages["needs-info"]["area"])
      and all(v >= 0 for v in shelf["area"]) and shelf["area"][0] + shelf["area"][2] <= 1 and shelf["area"][1] + shelf["area"][3] <= 1, shelf)
check("a belt joins it to intake, and a chute goes to the scrap heap",
      ["intake", "parked", "belt"] in tables["edges"] and ["parked", "rejected", "chute"] in tables["edges"])
bayed = [s for s in tables["stages"] if s.get("bays")]
check("the stations with bays are build and review, and each has a rack on the ground in front of its district",
      {s["stage"] for s in bayed} == {"build", "review"} and all(s["rack"][1] >= 1 and 0 <= s["rack"][0] and s["rack"][0] + s["rack"][2] <= 1 for s in bayed)
      and 0 < tables["product"]["rackScale"] < 1 and 0 < tables["product"]["rackPlain"] < 1, [s.get("rack") for s in bayed])

columns = {}
for label, listed in re.findall(r"\{ label: '([^']+)',[^}]*?stages: \[([^\]]*)\]", board):
    for stage in re.findall(r"'([^']+)'", listed):
        columns[stage] = label
check("each stage is in the board's column for it", columns and {s: t["column"] for s, t in stages.items()} == columns)
short = {k: v for _, k, v in re.findall(r"""('?)([\w-]+)\1: '([^']+)'""", re.search(r"const SHORT = \{([^}]*)\}", board).group(1))}
world_short = {r["name"]: r["short"] for r in tables["reviewers"]}
check("verdict chips use the board's labels", world_short == short, (world_short, short))
colors = re.findall(r"'([^']+)'", re.search(r"const REPO_COLORS = \[([^\]]*)\]", board).group(1))
check("repo colors are the board's list", tables["repoColors"] == colors)

config = json.loads(read(FACTORY / "cc-config.json"))
routed = {r for table in (config["review_routing"], config["surface_reviewers"]) for m in table.values() for r in m}
check("every reviewer cc-config.json routes is in the world's reviewer table", routed <= set(world_short), routed - set(world_short))

# Every reviewer has a lens station to stand at, a prop to hold and a motion to make; so does every other role.
ring = tables["crew"]["ring"]
check("a lens station for every reviewer in the table", len(ring["stands"]) >= len(tables["reviewers"]), (len(ring["stands"]), len(tables["reviewers"])))
check("every reviewer has a prop and a motion", all(r.get("prop") and r.get("motion") for r in tables["reviewers"]))
roles = {r["stage"]: r for r in tables["crew"]["roles"]}
check("a robot for each stage an agent works: intake, spec, build, approve; the reviewers take review",
      set(roles) == {"intake", "spec", "build", "approve"} and all(r["tier"] in tables["crew"]["tiers"] for r in roles.values()), sorted(roles))
check("the gem has a facet for each stage a job clears", tables["facets"] == ["intake", "spec", "build", "gate", "review", "approve", "merging"])

# ---- The look: no hue the board doesn't have ------------------------------------
# The board's tokens, the spec's ramps of them, black and white, the board's repo colors, and skin.
ramps = """#8cf6ff #00e5ff #0aa7bd #08616f #93bbfa #3b82f6 #2a5cb8 #1c3a74 #b79bfd #885cfc #6340b8 #3f2975
           #f59bc6 #ec4899 #b0336f #6e2045 #05070f #2a3350 #000000 #ffffff""".split()
skin = re.findall(r"#[0-9a-f]{6}", re.search(r"const SKIN = \[([^\]]*)\]", sources["floor/cast.js"]).group(1))
allowed = set(re.findall(r"#[0-9a-f]{6}", re.search(r":root \{(.*?)\n  \}", board, re.S).group(1).lower())) | set(ramps) | set(colors) | set(skin)
used = {c.lower() for name, text in stripped.items() if name.startswith("floor/") for c in re.findall(r"#[0-9a-fA-F]{6}\b", text)}
check("every color in the world is a board token, a ramp of one, a repo color or a skin tone", used <= allowed, sorted(used - allowed))
check("the skin tones are the only colors of their own, and only people wear them",
      len(skin) == 5 and all(c not in t for c in skin for n, t in stripped.items() if n != "floor/cast.js"), skin)
other = [name for name, text in stripped.items() if name.startswith("floor/") and name not in ("floor/art.js", "floor/data.js") and re.search(r"\b(rgba?|hsla?)\(", text)]
check("every other color is mixed from those by the art kit", not other, other)

# ---- The demo's scenarios: legal walks that cover every stage and every case ----
scenarios = tables["demo"]["scenarios"]
demo_cfg = tables["demo"]["config"]
def walk_of(sc): return [st["stage"] for st in sc["steps"]]
def legal_walk(sc):
    w = [st["stage"] for st in sc["steps"] if not st.get("unknown")]
    return w[0] == "intake" and w[-1] in terminal and all(b in transitions.get(a, ()) or (b == "merged" and a not in terminal) for a, b in zip(w, w[1:]))
bad = [sc["name"] for sc in scenarios if not legal_walk(sc)]
check("every demo scenario is a legal walk from intake to a finished stage", scenarios and not bad, bad)
check("the first scenario is the clean path: intake to merged with nothing sent back",
      walk_of(scenarios[0]) == ["intake", "spec", "build", "gate", "review", "approve", "merging", "merged"])
named = {st["stage"] for sc in scenarios for st in sc["steps"] if not st.get("unknown")}
check("the demo names every stage the factory has", named == every, every ^ named)
def routed_for(job):
    out = dict(demo_cfg["review_routing"][job["risk"]])
    for surface in job.get("surfaces", []) + demo_cfg["deliverable_surfaces"].get(job.get("deliverable", "code"), []):
        out.update(demo_cfg["surface_reviewers"][surface])
    return out
def has(pred): return any(pred(sc, sc["job"], sc["steps"], walk_of(sc)) for sc in scenarios)
after = lambda steps, i: steps[i + 1]["stage"] if i + 1 < len(steps) else None
advisory = set(demo_cfg["advisory_reviewers"])
cases = {
    "a question for the author, an answer, then accepted": lambda sc, j, st, w: any(x.get("decision") == "NEEDS-INFO" and w[i + 1:i + 4] == ["needs-info", "intake", "spec"] for i, x in enumerate(st)),
    "a reject": lambda sc, j, st, w: st[0].get("decision") == "REJECT" and w == ["intake", "rejected"],
    "a rescoped job": lambda sc, j, st, w: j.get("rescoped") is True,
    "a high-risk job with all six lens stations staffed, two on trial": lambda sc, j, st, w: j["risk"] == "high" and set(routed_for(j)) == {r["name"] for r in tables["reviewers"]} and len(advisory & set(routed_for(j))) == 2,
    "a failed gate, rework, a gate that passes": lambda sc, j, st, w: any(x.get("gate") == "FAIL" and w[i + 1:i + 3] == ["build", "gate"] and not st[i + 2].get("gate") for i, x in enumerate(st)),
    "a blocking reviewer's CHANGES, rework, a second round": lambda sc, j, st, w: any(set(x.get("verdicts", {})) - advisory and after(st, i) == "build" and w.count("review") == 2 for i, x in enumerate(st)),
    "an advisory reviewer's CHANGES that doesn't send the job back": lambda sc, j, st, w: any(x.get("verdicts") and set(x["verdicts"]) <= advisory & set(routed_for(j)) and after(st, i) == "approve" for i, x in enumerate(st)),
    "a files job: handed off, then delivered": lambda sc, j, st, w: j.get("deliverable") == "files" and w[-2:] == ["handoff", "delivered"],
    "a job of code and files": lambda sc, j, st, w: j.get("deliverable") == "both" and w[-2:] == ["handoff", "merged"],
    "a reopened ticket": lambda sc, j, st, w: j.get("reopen") is True,
    "an issue split across repos": lambda sc, j, st, w: j.get("splits", 0) >= 1,
    "a stage the page doesn't know": lambda sc, j, st, w: any(x.get("unknown") and x["stage"] not in every for x in st),
    "an escalation to a person": lambda sc, j, st, w: any(x.get("decision") == "ESCALATE" and after(st, i) == "needs-human" for i, x in enumerate(st)),
    "the builder blocked, with a key needed": lambda sc, j, st, w: any(x.get("blocked") and after(st, i) == "needs-human" and st[i + 1].get("cause") == "builder-blocked" for i, x in enumerate(st)),
    "the gate failed on the last round": lambda sc, j, st, w: any(x.get("cause") == "gate-failed" and st[i - 1].get("gate") == "FAIL" and w[:i].count("gate") == demo_cfg["max_rounds"] for i, x in enumerate(st)),
    "review rounds exhausted": lambda sc, j, st, w: any(x.get("cause") == "rounds-exhausted" and set(st[i - 1].get("verdicts", {})) - advisory and w[:i].count("review") == demo_cfg["max_rounds"] for i, x in enumerate(st)),
    "the approver escalated": lambda sc, j, st, w: any(x.get("cause") == "approver" and st[i - 1].get("decision") == "ESCALATE" for i, x in enumerate(st)),
    "the merge failed": lambda sc, j, st, w: any(x.get("cause") == "merge-failed" and w[i - 1] == "merging" for i, x in enumerate(st)),
    "an escalation resolved by feedback": lambda sc, j, st, w: any(a == "needs-human" and b == "build" for a, b in zip(w, w[1:])),
    "an escalation resolved by a reject": lambda sc, j, st, w: w[-2:] == ["needs-human", "rejected"],
    "an escalation resolved by a person's merge": lambda sc, j, st, w: w[-2:] == ["needs-human", "merged"],
    "git mode: a code job handed off, then merged by a person": lambda sc, j, st, w: j.get("git") is True and j.get("deliverable", "code") == "code" and w[-3:] == ["merging", "handoff", "merged"],
    "a spec held for a person's decision: sent back, held again, then approved and built": lambda sc, j, st, w: w == ["intake", "spec", "needs-decision", "spec", "needs-decision", "build", "gate", "review", "approve", "merging", "merged"],
    "a job parked mid-build, then built where it left off": lambda sc, j, st, w: w == ["intake", "spec", "build", "parked", "build", "gate", "review", "approve", "merging", "merged"]
        and st[3].get("reason") in ("ticket closed", "label removed"),
}
missing = [name for name, pred in cases.items() if not has(pred)]
check("the demo has a scenario for every case the world draws", not missing, missing)
causes_named = {st["cause"] for sc in scenarios for st in sc["steps"] if st["stage"] == "needs-human"}
check("every needs-human step in the demo names its cause, and the five are all there",
      all(st.get("cause") for sc in scenarios for st in sc["steps"] if st["stage"] == "needs-human") and causes_named == {c["kind"] for c in tables["alarm"]["causes"]} - {"unknown"}, causes_named)
check("the debug panel can force a job to any stage, for any cause, cut the power and hold the clock",
      all(x in sources["floor/debug.js"] for x in ("demo.force(", "app.power(", "demo.pause(", "demo.step(", "T.alarm.causes", "T.stages")) and "OW.debug.create" in sources["floor/main.js"])
check("and add a demo job of any scenario, and raise or lower the demo's concurrency",
      all(x in sources["floor/debug.js"] for x in ("demo.add(", "demo.concurrency(", "T.demo.scenarios", "T.demo.maxConcurrency", "T.demo.maxExtras"))
      and 1 <= tables["demo"]["maxExtras"] <= 40 and demo_cfg["concurrency"] < tables["demo"]["maxConcurrency"] <= 12)
check("the demo runs as a workspace of three repos", len(demo_cfg["repos"]) == 3)
check("every scenario says what it shows, under a name of its own",
      all(sc.get("what") and sc.get("titles") for sc in scenarios) and len({sc["name"] for sc in scenarios}) == len(scenarios))
check("demo jobs are plainly synthetic", all(t.startswith("Demo: ") for sc in scenarios for t in sc["titles"]))
check("the demo is tagged on the page", 'id="demo-tag"' in page and "createSource" in sources["floor/main.js"])
check("nothing flashes more than three times a second", 0 < tables["timing"]["flashHz"] <= 3, tables["timing"]["flashHz"])

# ---- The alarm: its timing, from the plain numbers (the page's alarm.js only reads these) ----
al, pw = tables["alarm"], tables["power"]
total = max(al["accidentMs"], al["sirenDelayMs"] + al["sirenMs"], al["rescueDelayMs"] + al["rescueMaxMs"])
check("an escalation plays the accident, then the siren, then the rescue",
      0 < al["sirenDelayMs"] <= al["rescueDelayMs"] and al["accidentMs"] <= al["rescueDelayMs"] and al["rescueMinMs"] <= al["rescueMaxMs"], al)
check("all three are over inside ten seconds", total <= 10000, total)
check("the product is on its way within two seconds of the poll that saw it", al["rescueDelayMs"] <= 2000 and al["operatorMs"] <= 2000)
check("the siren has its full effect for about six seconds, and eases in and out",
      5000 <= al["sirenMs"] <= 7000 and al["sirenRampMs"] >= 500 and al["sirenFadeMs"] >= 500 and al["sirenRampMs"] + al["sirenFadeMs"] < al["sirenMs"])
check("the settled alarm pulses once a second at most, one pulse per waiting job",
      al["settledPulseMs"] >= 1000 and al["settledGapMs"] >= al["settledPulseMs"] and al["maxPulses"] >= 3, al["settledPulseMs"])
check("the island is calm again within five seconds of the last escalation leaving", al["calmMs"] <= 5000 and al["calmMs"] >= 1000)
blinks = {"the siren's lamps": al["sirenBeaconHz"], "the settled beacon": 1000 / al["settledPulseMs"], "the cone of light": 1000 / al["coneRevMs"],
          "the key sign": al["keyBlinkHz"], "the gate's X and the short circuit": tables["timing"]["flashHz"]}
check("nothing in the alarm flashes more than three times a second", all(0 < hz <= 3 for hz in blinks.values()), blinks)
check("the cone of light turns slowly: no more than once in three seconds", al["coneRevMs"] >= 3000 and al["coneWidth"] < 1.6)
frame = 1000 / 30  # the slowest frame the page is allowed
steps = {"the shift toward magenta, coming up": al["ambientShift"] * frame / al["ambientRampMs"], "and draining away": al["ambientShift"] * frame / al["calmMs"],
         "the power going out": pw["veil"] * frame / pw["fadeMs"], "and coming back": pw["veil"] * frame / pw["riseMs"]}
check("no full-screen light changes by more than a tenth in one frame", al["slowestFrameMs"] >= frame and all(0 < v <= 0.10 for v in steps.values()), steps)
check("the island shifts toward magenta by a quarter, no more", al["ambientShift"] == 0.25)
check("the shake is at most 8 px and gone in 0.4 s", 0 < al["shakePx"] <= 8 and 0 < al["shakeMs"] <= 400)
check("a power outage leaves the lights at 15% and brings them back in about 1.5 s", pw["floor"] == 0.15 and 1000 <= pw["recoverMs"] <= 2000 and pw["riseMs"] < pw["recoverMs"])
kinds = [c["kind"] for c in al["causes"]]
data_kinds = set(re.findall(r"'([a-z-]+)': '", re.search(r"const CAUSES = \{(.*?)\n  \}", sources["floor/data.js"], re.S).group(1))) | {"approver"}
check("an accident for each cause the data layer can tell apart, and one for a cause it can't",
      set(kinds) == data_kinds | {"unknown"} and len(kinds) == len(set(kinds)), (kinds, sorted(data_kinds)))
check("the five causes have five different accidents, signs and shapes; the unreadable one a sixth",
      all(len({c[k] for c in al["causes"]}) == 6 for k in ("accident", "icon", "sign")), al["causes"])
accidents = set(re.findall(r"(?m)^    (\w+)\(pen, site", re.search(r"const ACCIDENTS = \{(.*?)\n  \}\n", sources["floor/props.js"], re.S).group(1)))
icons = set(re.findall(r"(?m)^    (\w+)\(g, s\)", sources["floor/art.js"]))
check("each accident is drawn, and each cause's shape is an icon", {c["accident"] for c in al["causes"]} <= accidents and {c["icon"] for c in al["causes"]} <= icons,
      ({c["accident"] for c in al["causes"]} - accidents, {c["icon"] for c in al["causes"]} - icons))
alarm_code = stripped["floor/render.js"] + stripped["floor/props.js"]
knows = sorted(name for name, text in stripped.items() if "needs-decision" in text)
check("a spec held for a decision has no alarm, siren, art or sound of its own: only the tables, the data, the state, the demo and the news know the stage",
      knows == ["floor/data.js", "floor/demo.js", "floor/news.js", "floor/state.js", "floor/tables.js"], knows)
knows = sorted(name for name, text in stripped.items() if re.search(r"""["']parked["']|\.parked\b""", text))
check("a parked job has no alarm, siren, art or sound of its own: only the tables, the data, the state, the paths, the demo and the news know the stage",
      knows == ["floor/data.js", "floor/demo.js", "floor/motion.js", "floor/news.js", "floor/state.js", "floor/tables.js"], knows)
check("the hand-off pad has no siren lamp, and its beacon is never magenta",
      "'handoff'" not in re.search(r"function sirenSpot\(.*?\n  \}", sources["floor/scene.js"], re.S).group(0).replace("Hand-off", "")
      and re.search(r"if \(F\.handoff\) \{.*?mix\(C\.amber, C\.cyan", stripped["floor/render.js"], re.S) is not None)
check("the siren is one cone and a wash, never a strobe: nothing fills the screen with magenta",
      not re.search(r"fillStyle = (alpha\()?C\.magenta[^\n]*\n\s*ctx\.fillRect\(0, 0, size\.w", alarm_code))

# ---- Sound: synthesized, quiet, off until asked for ---------------------------------
snd = tables["sound"]
sounds = snd["sounds"]
length = lambda voices: max(v.get("at", 0) + v["ms"] for v in voices)
audio_src, main_src = stripped["floor/audio.js"], stripped["floor/main.js"]
files = r"""(?i)\.(mp3|wav|ogg|m4a|aac|flac)\b|new Audio\(|<audio\b|decodeAudioData"""
check("every sound is synthesized: no audio file anywhere", not found(files), found(files))
check("the sounds the spec lists are all there: a stamp, the gate's chime, a merge chime, a jingle, the siren, a hum",
      {"thunk", "stamp", "seal", "chime", "buzz", "merge", "jingle"} <= set(sounds) and snd.get("siren") and snd.get("hum"), sorted(sounds))
check("the siren sounds for six seconds at most", al["sirenMs"] <= 6000 and "SIREN_MAX_MS = 6000" in audio_src and "Math.min(" in audio_src, al["sirenMs"])
check("an alarm that was already on gets two seconds of it at most", 0 < snd["shortSirenMs"] <= 2000, snd["shortSirenMs"])
peaks = {name: max(v["gain"] for v in voices) for name, voices in sounds.items()}
check("the siren is the quietest sound on the island but the hum", snd["hum"]["gain"] < snd["siren"]["gain"] < min(peaks.values()) and snd["siren"]["gain"] <= 0.1, (snd["siren"]["gain"], peaks))
hum = snd["hum"]
check("the hum is quiet", 0 < hum["gain"] <= 0.05)
# A pure tone under 100 Hz is silence on a laptop or a television: the hum's overtones must reach what those can play.
check("and can be heard on small speakers: low notes with their overtones, not a pure low tone",
      hum["wave"] in ("sawtooth", "square") and all(60 <= f <= 200 for f in hum["freqs"]) and 300 <= hum["lowpass"] <= 800
      and hum["lowpass"] >= 3 * min(hum["freqs"]) and "soft.frequency.value = h.lowpass" in audio_src, hum)
check("nothing is loud: every note's level and the master's are held down", all(0 < g <= 0.35 for g in peaks.values()) and 0 < snd["master"] <= 0.6, peaks)
check("the siren sweeps slowly between two pitches", 0 < snd["siren"]["sweepHz"] <= 1 and 200 <= snd["siren"]["low"] < snd["siren"]["high"] <= 1000)
freqs = [f for voices in sounds.values() for v in voices if not v.get("noise") for f in (v["freq"] if isinstance(v["freq"], list) else [v["freq"]])]
check("every note is in a comfortable range, and every sound is short", all(40 <= f <= 2000 for f in freqs) and all(length(v) <= 1500 for v in sounds.values()),
      {n: length(v) for n, v in sounds.items()})
jingle = [v["freq"] for v in sounds["jingle"]]
turns = sum(1 for a, b, c in zip(jingle, jingle[1:], jingle[2:]) if (b - a) * (c - b) < 0)
check("the jingle is six notes of its own: not a run up a scale or a chord", len(jingle) == 6 and len(set(jingle)) >= 5 and turns >= 3, (jingle, turns))
check("a few sounds at a time, and never the same one twice in a moment", 1 <= snd["maxVoices"] <= 12 and snd["minGapMs"] >= 50)
check("the only AudioContext is made in main.js, and audio.js makes it in unlock() alone",
      found(r"new AudioContext\(") == ["floor/main.js"] and len(re.findall(r"\bmake\(\)", audio_src)) == 1
      and re.search(r"function unlock\(ready\) \{.*?\bmake\(\)", audio_src, re.S) is not None, found(r"new AudioContext\("))
unlocks = re.findall(r"(?m)^(.*)audio\.unlock\(", main_src)
check("unlock() is only ever called from a click or a key press: the first touch, or the Sound switch itself",
      len(unlocks) == 2 and re.search(r"function firstTouch\(\) \{\s*audio\.unlock\(", main_src) is not None
      and re.search(r"function setSound\(wanted\) \{.*?if \(wanted\) audio\.unlock\(", main_src, re.S) is not None
      and "addEventListener('pointerdown', firstTouch" in main_src and "addEventListener('keydown', firstTouch" in main_src
      and "onSound: setSound" in main_src, unlocks)
check("sound starts off: on only by ?sound=1, the Menu or S", "sound: sound !== null ? sound : stored.get('sound') === 'on'" in stripped["floor/prefs.js"])
check("the renderer makes no sound itself: it says when one belongs", "audio" not in stripped["floor/render.js"].lower() and "onSound" in stripped["floor/render.js"])

# ---- Settings, URL parameters and the kiosk ---------------------------------------------
prefs_src = stripped["floor/prefs.js"]
check("the URL parameters the spec names are read", all(f"'{name}'" in prefs_src for name in ("camera", "sound", "quality", "kiosk"))
      and all(x in prefs_src for x in ("'overview', 'tour', 'follow'", "'auto', 'high', 'low'")))
check("localStorage is only touched in prefs.js, inside try/catch", found(r"\blocalStorage\b") == ["floor/main.js"] and "storage(() => window.localStorage)" in main_src
      and prefs_src.count("try {") >= 3 and "getItem" in prefs_src and "setItem" in prefs_src, found(r"\blocalStorage\b"))
fetches = re.findall(r"\bfetch\(([^)]*)\)", main_src)
check("the page only ever reads: every fetch is a plain GET, and config.json is never written", fetches and all(f == "url, { cache: 'no-store' }" for f in fetches), fetches)
hud_t = tables["hud"]
check("the kiosk hides the pointer after three idle seconds", hud_t["idleMs"] == 3000 and "T.hud.idleMs" in main_src and re.search(r"\.kiosk\.idle[^{]*\{ cursor: none", page) is not None)
check("the kiosk hides the status, the board link and the menu button", re.search(r"\.kiosk \.status, \.kiosk #board-link, \.kiosk #menu-toggle \{ display: none; \}", page) is not None)
check("the kiosk starts in Tour, and asks for fullscreen from a click", "kiosk ? 'tour'" in prefs_src
      and re.search(r"addEventListener\('click', \(\) => \{[^}]*requestFullscreen", main_src, re.S) is not None)
check("the DEMO tag stays in the kiosk", ".kiosk .demo-tag" not in page and ".kiosk #demo-tag" not in page)

# ---- The camera moved by hand: its numbers, its bake, its touch ---------------------------
free_t, tour_t = tables["free"], tables["tour"]
number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
check("the camera moved by hand has its numbers in the tables, beside the Tour camera's",
      all(number(free_t.get(k)) for k in ("maxZoom", "wheelRate", "keyZoom", "panPx", "dragPx", "doubleTapMs"))
      and re.search(r'"tour": \{[^}]*\},\s*"free": \{', sources["floor/tables.js"]) is not None, free_t)
check("it goes as close as the Tour camera, and no more than a quarter closer",
      1 < free_t["maxZoom"] <= 1.25 * tour_t["zoom"] and free_t["maxZoom"] >= tour_t["zoom"], free_t["maxZoom"])
check("a press is a drag after a few pixels, a key step is a step, and a double tap is quick",
      2 <= free_t["dragPx"] <= 12 and 1 < free_t["keyZoom"] <= 1.5 and free_t["panPx"] >= 10 and 150 <= free_t["doubleTapMs"] <= 600, free_t)
world_src = stripped["floor/render.js"]
check("the scenery is baked for the closest camera, the one moved by hand included, as far as memory allows",
      "const CLOSEST = Math.max(TOUR.zoom, FREE.maxZoom)" in world_src
      and "bakeScale = free || tour.mode !== 'overview' ? clamp(Math.sqrt(TOUR.maxBakePixels / Math.max(1, w * h * dpr * dpr)), 1, free ? CLOSEST : TOUR.zoom) : 1" in world_src)
touch = lambda sel: re.search(r"(?m)^\s*" + re.escape(sel) + r" \{[^}]*touch-action: none;", page) is not None
check("the island and the buttons over it take touches themselves: touch-action is none on #floor, .product and .district",
      touch("#floor") and touch(".product, .district"))
check("but not on a wall display, and the HUD's controls keep theirs", ".kiosk #floor, .kiosk .product, .kiosk .district { touch-action: auto; }" in page and page.count("touch-action: none") == 2)
check("a wall display has no camera to move by hand: no pointer, no wheel, no keys",
      "if (free) byPointer()" in world_src and world_src.count("if (free) byHand(") == 2 and stripped["floor/main.js"].count("free: !prefs.kiosk") == 2)
camera_src = stripped["floor/camera.js"]
check("camera.js is arithmetic alone: no DOM, no clock", not re.search(r"\b(document|window|performance|Date|localStorage)\b", camera_src), camera_src[:200])
check("it is loaded before the renderer, which uses it", scripts.index("floor/camera.js") < scripts.index("floor/render.js")
      and all(f"CAM.{x}(" in world_src for x in ("clamp", "zoomAt", "pan", "focus", "dragged")))
check("the view moved to by hand is not remembered: no storage key and no URL parameter for it",
      not re.search(r"zoom|look|free|\bview\b", prefs_src) and "remember('camera', 'overview')" in stripped["floor/main.js"]
      and set(re.findall(r"remember\('(\w+)'", stripped["floor/main.js"])) == {"camera", "sound"})

# ---- Accessibility: contrast, focus, keys, less motion, the live region ------------------
root = dict(re.findall(r"--([\w-]+): (#[0-9a-fA-F]{6})", re.search(r":root \{(.*?)\n  \}", page, re.S).group(1)))
def luminance(color):
    channel = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(int(color[i:i + 2], 16) / 255) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
plates = [root["charcoal"], root["card"], root["card-hover"]]
inks = {"text": root["text"], "muted": root["muted"], "cyan": root["opal-cyan"], "pass": root["pass"], "changes": root["changes"], "magenta": root["opal-magenta"]}
low = {f"{name} on {plate}": round(contrast(ink, plate), 2) for name, ink in inks.items() for plate in plates if contrast(ink, plate) < 4.5}
check("HUD text is at least 4.5:1 on every plate", not low, low)
check("the faint token is for hairlines and marks, never for words", contrast(root["faint"], root["charcoal"]) < 4.5 and not re.search(r"(?<![-\w])color: var\(--faint\)", page))
check("every control shows a cyan focus ring", ":focus-visible { outline: 2px solid var(--active); outline-offset: 2px; }" in page and "--active: var(--opal-cyan);" in page)
unringed = [m for m in re.findall(r"([^{}]+)\{[^{}]*outline: none", stripped["floor.html"]) if not re.fullmatch(r"\s*\.\w+ h2:focus\s*", m)]
check("the ring is only ever taken off a heading that script moves focus to", not unringed, unringed)
check("a district's name is a button that lists the jobs there, and a job on the rack says so",
      '<div id="districts" class="products" role="group"' in page and "b.className = 'district'" in stripped["floor/render.js"] and "onDistrict(d.id" in stripped["floor/render.js"]
      and "on the rack beside the bays" in stripped["floor/render.js"] and "district: { id: d.id, name: d.name }" in stripped["floor/main.js"]
      and "v.district === trayOf.id" in stripped["floor/hud.js"] and 'id="items-all"' in page)
check("the list of jobs waiting for a person folds away under its heading, which is a button and goes on counting them",
      '<button class="alerts-head" id="alerts-head" type="button" aria-expanded="true" aria-controls="alerts-list">' in page
      and "$('alerts-list').hidden = away" in stripped["floor/hud.js"] and "setAttribute('aria-expanded', String(!away))" in stripped["floor/hud.js"]
      and "onSetting('alerts', folded ? 'collapsed' : 'open')" in stripped["floor/hud.js"] and "alerts: prefs.alerts" in stripped["floor/main.js"])
names = {d["id"]: d["name"] for d in tables["districts"]}
check("the Drafting Table, the Product Forge, the Control Gate, the Inspection Station and the Scrap Heap go by those names, and no two districts share one",
      (names["blueprint"], names["forge"], names["gate"], names["lens"], names["scrap"]) == ("Drafting Table", "Product Forge", "Control Gate", "Inspection Station", "Scrap Heap") and len(set(names.values())) == len(names), names)
check("the island is hidden from a screen reader; each job on it is a button with a name",
      '<canvas id="floor" aria-hidden="true">' in page and "b.type = 'button'" in stripped["floor/render.js"] and "setAttribute('aria-label', text)" in stripped["floor/render.js"])
hud_src = stripped["floor/hud.js"]
check("the title plate counts the jobs on the factory floor, not on the island",
      "s'} on the factory floor`" in hud_src and "'No jobs on the factory floor'" in hud_src
      and "s'} on the island`" not in hud_src and "'No jobs on the island'" not in hud_src)
keydown = hud_src[hud_src.index("document.addEventListener('keydown'"):]
keys = re.findall(r"key === '([^']+)'", keydown) + re.findall(r"key !== '([^']+)'", keydown)
shown = re.findall(r"<dt><kbd>([^<]+)</kbd></dt>", page)
check("the keys: M, F, T, S, I, ?, Esc, and the camera's: + (or =), - and the arrows",
      set(keys) == {"m", "f", "t", "s", "i", "?", "Escape", "+", "=", "-", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"}, keys)
check("and the Menu lists every one of them", {k.lower() for k in shown} >= {"tab", "enter", "m", "f", "t", "s", "i", "?", "esc"}, shown)
key_list = re.search(r'<dl class="keys">(.*?)</dl>', page, re.S).group(1)
check("the camera's keys and the pointer's gestures among them",
      all(f"<kbd>{k}</kbd>" in key_list for k in ("+", "-", "←", "↑", "→", "↓"))
      and all(x in key_list for x in ("zoom in and out", "move the view", "wheel or pinch to zoom", "drag to move", "double-click to focus")), key_list)
check("the arrows stay with the radios and with what scrolls, and no camera key is taken on a wall display",
      "e.target.type !== 'radio'" in keydown and "e.target.closest('#menu, #items, #panel, #alerts')" in keydown
      and keydown.count("if (free && ") == 2 and "camera !== 'overview' || held()" in keydown)
check("a polite live region speaks, no faster than once every three seconds",
      '<div class="sr" id="live" role="status" aria-live="polite"></div>' in page and hud_t["announceGapMs"] >= 3000 and "createAnnouncer({ say: hud.say })" in main_src)
check("the ticker is for the eye only: the same words are not read twice", '<ol class="ticker" id="ticker" aria-hidden="true">' in page and page.count('aria-live="polite"') == 1)
animated = set(re.findall(r"(?m)^\s*(\.[\w.\- ]+?) \{[^}]*animation: \w+", page))
stilled = re.search(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\n  \}", page, re.S).group(1)
check("less motion stills every CSS animation, by the system's setting or the Menu's",
      animated and all(sel in stilled and f".less-motion {sel}" in page for sel in animated), sorted(animated))
check("less motion follows the system's setting as it changes, and the Menu can ask for it too",
      "matchMedia('(prefers-reduced-motion: reduce)')" in main_src and "addEventListener('change', applyMotion)" in main_src and 'id="set-motion"' in page)
check("the Menu has the settings, a legend drawn with the island's own icons, and the keys",
      all(f'id="{x}"' in page for x in ("set-sound", "set-hum", "set-motion", "set-camera", "set-quality", "menu-legend")) and "OW.art.icon(g, what.icon" in hud_src)
legend = re.search(r"function legendRows\(\) \{(.*?)\n  \}\n", sources["floor/hud.js"], re.S).group(1)
check("the legend names every verdict's shape and every cause's sign", all(f"icon: '{x}'" in legend for x in ("check", "wrench", "x", "dot", "patch", "star", "key"))
      and all(f"'{c['kind']}'" in legend or c["kind"] == "unknown" for c in al["causes"]) and "cause.unknown" in legend)

# ---- Performance: what is given up, in which order, and what is capped --------------------
ql = tables["quality"]
levels = ql["levels"]
first = lambda pred: next(i for i, lv in enumerate(levels) if pred(lv))
check("quality steps down in the stated order: particles, then glow, then resolution",
      levels[0] == {"name": levels[0]["name"], "particles": 1, "glow": True, "scale": 1}
      and 0 < first(lambda lv: lv["particles"] < 1) < first(lambda lv: not lv["glow"]) < first(lambda lv: lv["scale"] < 1), levels)
mono = lambda key: all(a[key] >= b[key] for a, b in zip(levels, levels[1:]))
check("and never gives anything back on the way down", mono("particles") and mono("glow") and mono("scale") and len({lv["name"] for lv in levels}) == len(levels))
check("it aims for 60 frames a second and never waits below 30", ql["targetFps"] == 60 and ql["floorFps"] == 30 and 0.5 < ql["downShare"] < ql["upShare"] <= 1)
check("?quality=low is a level that is never slower: less to draw, on the same canvas", 0 < ql["low"] < len(levels) and levels[ql["low"]]["scale"] == 1 and not levels[ql["low"]]["glow"])
render_src = stripped["floor/render.js"]
check("the device pixel ratio is capped at 2", "Math.min(window.devicePixelRatio || 1, 2)" in render_src)
check("particles, effects and crew are capped pools", all(x in render_src for x in ("TM.maxParticles * q.particles", "effects.length > TM.maxEffects", "T.crew.max"))
      and 0 < tables["timing"]["maxParticles"] <= 500 and 0 < tables["timing"]["maxEffects"] <= 100 and 0 < tables["crew"]["max"] <= 100)
check("the ticker and the announcer hold a few lines, not a history", 1 <= hud_t["tickerLines"] <= 5 and 1 <= hud_t["announceMax"] <= 12)
check("no frames are drawn while the tab is hidden, and sound stops", "if (!raf && !document.hidden) raf = requestAnimationFrame(frame)" in render_src and "audio.pause(document.hidden)" in main_src)
debug_src = sources["floor/debug.js"]
check("the debug panel plays any event and any sound, pins the quality, and shows the frame rate, the pools and the state",
      all(x in debug_src for x in ("app.play(", "app.audio.play(", "app.audio.siren(", "OW.quality.MODES", "i.fps", "i.frameMs", "i.pools", "floor state", "JSON.stringify")))

# ---- The scrap flumes: lit by use, not by district ---------------------------------------
sections_src = re.search(r"function drawSections\(pen, sections\) \{.*?\n  \}", stripped["floor/scene.js"], re.S).group(0)
check("the scrap flumes bake dim in both variants, so no district's light lights one",
      "const dim = A.pen(g, pen.cam, 0)" in sections_src and "if (!pen.flume) return dim" in sections_src and "pen.tone(" not in sections_src)
check("each flume fades up and down like a district's lights, and goes down with the power",
      "flumes.set(key, snapNow ? goal : was + clamp(goal - was, -dt / TM.lightMs, dt / TM.lightMs))" in render_src
      and "ctx.globalAlpha = level * scrapPower" in render_src and "stepFlumes(0, true)" in render_src)

# ---- The files, and the docs that tell of them ----------------------------------------------
on_disk = {p.relative_to(FACTORY).as_posix() for p in WORLD.glob("*.js")}
check("every script in factory/floor/ is loaded by the page", set(scripts) == on_disk, set(scripts) ^ on_disk)
install = read(REPO / "INSTALL.md")
unlisted = [f for f in ["floor.html", *sorted(on_disk)] if f"factory/{f}\n" not in install]
check("INSTALL.md lists every file of the floor page", not unlisted, unlisted)
readme = read(REPO / "README.md")
check("README.md tells of the demo, the kiosk, sound, quality and the camera", all(x in readme for x in ("?demo=1", "?kiosk=1", "?sound=1", "?quality=", "?camera=")))
shots = re.findall(r"\]\((docs/assets/floor/[^)]+)\)", readme)
check("its reference screenshots are in docs/assets/floor/", len(shots) >= 4 and all((REPO / s).is_file() for s in shots), shots)
check("DESIGN.md says what the floor page is and isn't", "Opal Works" in read(REPO / "DESIGN.md"))
check("tests/README.md has the screenshot procedure", "freeze=" in read(REPO / "tests" / "README.md") and "docs/assets/floor" in read(REPO / "tests" / "README.md"))

# ---- The board and the floor page link to each other -------------------------

check("the board links to the floor page", 'href="floor.html"' in board)
check("the floor page links to the board", 'href="dashboard.html"' in page)
check("Open in board uses dashboard.html#job=<id>", "dashboard.html#job=${encodeURIComponent(" in sources["floor/hud.js"])
check("the board opens a job's drawer from #job=<id>", "#job=" in board and "hashchange" in board)

# ---- Tokens beside the cost, written the same on the board and the floor page --------

def function_source(text, name):
    """A function `name` from its keyword to its closing brace, whitespace collapsed; None when there's none."""
    start = text.find(f"function {name}(")
    if start < 0:
        return None
    depth = 0
    for i in range(text.index("{", start), len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return " ".join(text[start:i + 1].split())

spend_fns = {name: (function_source(board, name), function_source(sources["floor/data.js"], name)) for name in ("shortTokens", "spend")}
check("the board's shortTokens and spend are the floor page's, word for word",
      all(b is not None and b == d for b, d in spend_fns.values()), spend_fns)
check("shortTokens rounds in integers: no toFixed or round",
      not re.search(r"toFixed|round\(", spend_fns["shortTokens"][1] or ""), spend_fns["shortTokens"][1])
hud_src = stripped["floor/hud.js"]
check("the floor page writes a job's and the total's cost with OW.data.spend, never money(",
      "money(" not in hud_src and hud_src.count("OW.data.spend(") == 4, hud_src.count("OW.data.spend("))
goods_src = stripped["floor/goods.js"]
check("goods.js keeps no clock of its own: no performance, Date or document",
      not re.search(r"\b(performance|Date|document)\b", goods_src), re.findall(r"\b(performance|Date|document)\b", goods_src))
check("the floor passes each product's overlay the page time, or 0 when frozen, so every counter switches together",
      "const ms = still ? 0 : performance.now() - t0" in render_src and re.search(r"G\.overlay\(ctx, \{[^}]*\bms\b", render_src) is not None)

# ---- The page's logic, on its own (needs node) -------------------------------

LOGIC = r"""
const fs = require('fs'), path = require('path'), vm = require('vm')
const dir = process.argv[2]
const quiet = []
console.warn = (...a) => quiet.push(a.join(' '))
for (const f of ['tables', 'data', 'state', 'motion', 'alarm', 'quality', 'prefs', 'news', 'audio', 'demo', 'art', 'goods', 'cast', 'camera', 'scene']) vm.runInThisContext(fs.readFileSync(path.join(dir, f + '.js'), 'utf8'), { filename: f + '.js' })
const OW = globalThis.OpalWorks, T = OW.tables
const check = (name, cond, detail) => console.log((cond ? 'PASS ' : 'FAIL ') + name + (!cond && detail !== undefined ? '  [' + JSON.stringify(detail) + ']' : ''))
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
const NOW = Date.UTC(2026, 11, 4, 12)
const ago = (days) => new Date(NOW - days * 86400000).toISOString()

// A fake factory/ folder: { path: text }. down = true is a server that has gone away.
function folder(files) {
  const io = { files, down: false, reads: [] }
  const gone = (url) => Object.assign(new Error(url + ': HTTP 404'), { status: 404 })
  io.source = {
    async text(url) { io.reads.push(url); if (io.down) throw new TypeError('Failed to fetch'); if (!(url in io.files)) throw gone(url); return io.files[url] },
    async list(url) {
      if (io.down) throw new TypeError('Failed to fetch')
      const names = new Set()
      for (const p of Object.keys(io.files)) if (p.startsWith(url)) { const rest = p.slice(url.length).split('/'); names.add(rest.length > 1 ? rest[0] + '/' : rest[0]) }
      for (const d of io.dirs || []) if (d.startsWith(url) && d !== url) names.add(d.slice(url.length).split('/')[0] + '/')
      if (!names.size && !(io.dirs || []).includes(url)) throw gone(url)
      return [...names]
    },
  }
  io.store = OW.data.createStore({ source: io.source, now: () => NOW, isColor: (c) => /^#[0-9a-f]{6}$/.test(c) })
  return io
}
const job = (id, stage, extra) => JSON.stringify({ id, issue: 1, title: 'T ' + id, stage, round: 0, round_limit: 3, intake: { decision: 'ACCEPT', risk: 'low', surfaces: [], rescoped: false },
  agents: { reviewers: { code: 'sonnet' } }, gate: null, reviews: {}, cost_usd: 0, started: ago(0.01), ended: null, pr: null, branch: 'factory/' + id, ...extra })
const put = (io, id, stage, extra) => { io.files['jobs/' + id + '/job.json'] = job(id, stage, extra) }

;(async () => {
  // ---- Every job once, at its stage's district (the spec's table, written out here) ----
  const WHERE = { intake: 'receiving', 'needs-info': 'receiving', spec: 'blueprint', build: 'forge', gate: 'gate', review: 'lens', approve: 'tower',
    merging: 'mainline', 'needs-human': 'alarm', handoff: 'handoff', merged: 'done', delivered: 'done', rejected: 'scrap', parked: 'receiving' }
  const PARKED = (stage, reason = 'label removed') => ({ stage, reason, at: ago(0.01) })
  let io = folder({ 'config.json': '{"concurrency": 3}' })
  Object.keys(WHERE).forEach((stage, i) => put(io, String(i + 1).padStart(3, '0') + '-' + stage, stage, { ended: ['merged', 'delivered', 'rejected'].includes(stage) ? ago(0.1) : null, ...(stage === 'parked' ? { parked: PARKED('build') } : {}) }))
  let r = await io.store.poll()
  let world = OW.state.place(r.snapshot, null)
  check('a first poll reads every job', r.ok && r.snapshot.jobs.length === 14, r.error)
  check('a first poll replays nothing: no events', r.first && r.events.length === 0)
  check('each job appears exactly once', world.products.length === 14 && new Set(world.products.map((p) => p.id)).size === 14)
  const wrong = world.products.filter((p) => p.district !== WHERE[r.snapshot.byId.get(p.id).stage]).map((p) => p.id)
  check("each job is at its stage's district", wrong.length === 0, wrong)
  const geo = OW.state.geometry()
  const inside = (p) => { const d = geo.districts.get(p.district).rect; return p.x >= d.x && p.x <= d.x + d.w && p.y >= d.y && p.y <= d.y + d.h }
  check('each product stands inside its district', world.products.every(inside))
  const rects = [...geo.districts.values()].map((d) => d.rect)
  const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
  check('no two districts overlap', rects.every((a, i) => rects.every((b, j) => i >= j || !overlap(a, b))))
  check('the Unknown stage plate is off the island until it is needed', !world.districts.some((d) => d.id === 'unknown'))

  // ---- An unknown stage: a banner and a plate, never a crash or a hidden job ----
  put(io, '020-odd', 'teleporting')
  r = await io.store.poll(); world = OW.state.place(r.snapshot, world)
  check('an unknown stage is a problem to show', same(r.snapshot.problems, ['Job 020-odd has unknown stage "teleporting"']), r.snapshot.problems)
  check('its job is still on the island, on the error plate', world.byId.get('020-odd').district === 'unknown' && world.districts.some((d) => d.id === 'unknown'))
  check('a job that appears is an arrive event', same(r.events.map((e) => [e.type, e.job]), [['arrive', '020-odd']]), r.events)
  io.files['jobs/021-broken/job.json'] = '{"id": "021-broken", "stage": '
  io.files['jobs/022-list/job.json'] = '[1, 2]'
  r = await io.store.poll()
  check('a job.json that is not JSON, or not an object, is skipped without stopping the poll', r.ok && r.snapshot.jobs.length === 15 && quiet.length >= 2, quiet)

  // ---- Done aging -------------------------------------------------------------
  io = folder({ 'config.json': '{"done_compact_days": 3, "done_hide_days": 7}' })
  put(io, '001-fresh', 'merged', { ended: ago(1) }); put(io, '002-old', 'merged', { ended: ago(4) }); put(io, '003-gone', 'delivered', { ended: ago(8) })
  put(io, '004-no', 'rejected', { ended: ago(0.01) }); put(io, '005-live', 'build', { round: 1 })
  r = await io.store.poll(); world = OW.state.place(r.snapshot, null)
  const compact = Object.fromEntries(r.snapshot.jobs.map((v) => [v.id, v.compact]))
  check('done_compact_days: full, then compact; a rejected job compact from the start',
    same(compact, { '001-fresh': false, '002-old': true, '004-no': true, '005-live': false }), compact)
  check('done_hide_days: hidden, and counted', r.snapshot.hidden === 1 && r.snapshot.hideDays === 7 && !world.byId.has('003-gone'))
  check('a compact product is drawn smaller', world.byId.get('002-old').scale < world.byId.get('001-fresh').scale)
  io.files['config.json'] = '{"done_compact_days": null}'
  r = await io.store.poll()
  check('missing or null config means never', r.snapshot.hidden === 0 && !r.snapshot.byId.get('002-old').compact && r.snapshot.byId.get('004-no').compact)
  check('a job back from hiding arrives; nothing else happened', same(r.events.map((e) => [e.type, e.job]), [['arrive', '003-gone']]), r.events)

  // ---- Repo colors, as on the board -------------------------------------------
  io = folder({ 'config.json': JSON.stringify({ repos: { api: {}, web: { color: '#123456' }, app: { color: 'javascript:1' } } }) })
  for (const [i, repo] of ['api', 'web', 'app', 'elsewhere'].entries()) put(io, '00' + (i + 1) + '-r', 'build', { repo, round: 1 })
  put(io, '005-r', 'build', { round: 1 })
  r = await io.store.poll()
  let h = 0; for (const c of 'elsewhere') h = (h * 31 + c.codePointAt(0)) >>> 0
  check('repo colors: config order, a repo\'s own color, a hash past the list, none without a repo',
    same(r.snapshot.jobs.map((v) => v.repoColor), [T.repoColors[0], '#123456', T.repoColors[2], 'hsl(' + (h % 360) + ' 70% 72%)', null]), r.snapshot.jobs.map((v) => v.repoColor))
  world = OW.state.place(r.snapshot, null)
  const forge = world.products.filter((p) => p.station === 'build')
  const benches = world.pads.filter((p) => p.station === 'build')
  const onRack = forge.filter((p) => p.racked)
  check('more live jobs than bays: the bays stay as they are, the rest go on the rack, nobody is hidden',
    forge.length === 5 && benches.length === 3 && benches.every((p) => p.scale === 1 && !p.free) && same(onRack.map((p) => p.id), ['004-r', '005-r'])
    && new Set(forge.map((p) => p.x.toFixed(2) + ',' + p.y.toFixed(2))).size === 5, [benches.length, onRack.map((p) => p.id)])
  const forgeRect = OW.state.geometry().districts.get('forge').rect
  check('the rack is a row of small products on the ground beside the district, with a count',
    onRack.every((p) => p.scale < 0.6 && p.z === 0 && p.y > forgeRect.y + forgeRect.h && p.x > forgeRect.x && p.x < forgeRect.x + forgeRect.w && !p.plain) && onRack[0].y === onRack[1].y
    && same(world.racks.map((k) => [k.station, k.count]), [['build', 2]]) && world.racks[0].x < onRack[0].x, [onRack, world.racks])
  check('a job on the rack has no crew: only the jobs in the bays are being built', same(world.crew.filter((c) => !c.offDuty).map((c) => c.job).sort(), ['001-r', '002-r', '003-r']))
  delete io.files['jobs/002-r/job.json']
  r = await io.store.poll()
  const after = OW.state.place(r.snapshot, world)
  check('a job keeps its bay when a neighbour leaves', ['001-r', '003-r'].every((id) => after.byId.get(id).slot === world.byId.get(id).slot && !after.byId.get(id).racked))
  check('and the first job on the rack takes the bay that came free',
    after.byId.get('004-r').slot === world.byId.get('002-r').slot && !after.byId.get('004-r').racked && after.byId.get('004-r').scale === 1
    && after.byId.get('005-r').racked && same(after.racks.map((k) => k.count), [1]) && after.crew.some((c) => c.job === '004-r'), after.slots.build)
  check('a job that disappears leaves quietly', same(r.events.map((e) => [e.type, e.job, e.aged]), [['leave', '002-r', false]]), r.events)
  check('bays for concurrency even when empty', OW.state.place({ ...r.snapshot, jobs: [], byId: new Map() }, null).pads.filter((p) => p.station === 'review' && p.free).length === 3)
  io.files['config.json'] = '{"concurrency": 5}'
  r = await io.store.poll()
  const roomy = OW.state.place(r.snapshot, after)
  check('with more bays, nobody is on the rack', roomy.racks.length === 0 && roomy.products.every((p) => !p.racked) && roomy.pads.filter((p) => p.station === 'build').length === 5
    && ['001-r', '003-r', '004-r'].every((id) => roomy.byId.get(id).slot === after.byId.get(id).slot))
  io.files['config.json'] = '{"concurrency": 1}'
  for (let i = 1; i <= 26; i++) put(io, '1' + String(i).padStart(2, '0') + '-q', 'review', { round: 1 })
  r = await io.store.poll()
  const packed = OW.state.place(r.snapshot, null)
  const lensRack = packed.products.filter((p) => p.station === 'review' && p.racked)
  check('one bay and a great many jobs: one turntable at full size, the rest on a rack that shows them plainly, each in a place of its own',
    packed.rings.length === 1 && packed.rings[0].scale === 1 && packed.rings[0].job === '101-q' && lensRack.length === 25 && lensRack.every((p) => p.plain)
    && new Set(lensRack.map((p) => p.x.toFixed(3) + ',' + p.y.toFixed(3))).size === 25 && packed.crew.every((c) => c.offDuty || c.job === '101-q' || c.district !== 'lens'), [packed.rings.length, lensRack.length])
  check('a job keeps its bay by turns: who was first on the rack is first off it', same(OW.state.assignBays(['a', 'c', 'd', 'e'], ['a', 'b', 'c', 'd', 'e'], 3), ['a', 'd', 'c', 'e'])
    && same(OW.state.assignBays(['a'], ['a'], 3), ['a', null, null]) && same(OW.state.assignBays(['a', 'b', 'c', 'd'], null, 2), ['a', 'b', 'c', 'd']))

  // ---- Events: one poll against the last ---------------------------------------
  io = folder({ 'config.json': '{}' }); io.dirs = ['jobs/', 'jobs/001-a/']
  r = await io.store.poll()
  check('a job folder with no job.json yet does not exist yet', r.ok && r.snapshot.jobs.length === 0)
  put(io, '001-a', 'intake', { intake: null, agents: null })
  io.files['jobs/001-a/intake.md'] = 'DECISION: ACCEPT\nRISK: high\nSURFACES: ui, security\nRESCOPED: yes\nDELIVERABLE: both\n\n## Summary\n'
  r = await io.store.poll()
  let v = r.snapshot.byId.get('001-a')
  check('then it arrives', same(r.events.map((e) => [e.type, e.job, e.stage, e.returning]), [['arrive', '001-a', 'intake', false]]), r.events)
  check('intake.md fills in until job.json is synced', v.risk === 'high' && same(v.surfaces, ['ui', 'security']) && v.rescoped && v.kind === 'both', v)
  put(io, '001-a', 'gate', { round: 1, cost_usd: 0.5 })
  r = await io.store.poll()
  check('stage, round and cost changes are move, new-round and coin', same(r.events.map((e) => e.type), ['move', 'new-round', 'coin']) && r.events[0].from === 'intake' && r.events[0].to === 'gate', r.events)
  io.files['jobs/001-a/round-1/checks.md'] = 'GATE: FAIL\n'
  put(io, '001-a', 'build', { round: 2, cost_usd: 0.5 })
  r = await io.store.poll()
  check('a failed gate and the round after it', same(r.events.map((e) => [e.type, e.round, e.result || null]), [['gate-result', 1, 'FAIL'], ['move', undefined, null], ['new-round', 2, null]]), r.events)
  io.files['jobs/001-a/round-2/checks.md'] = 'GATE: PASS\n'
  put(io, '001-a', 'review', { round: 2, cost_usd: 0.5, agents: { reviewers: { code: 'sonnet', db: 'opus' }, advisory: ['db'] } })
  await io.store.poll()
  io.files['jobs/001-a/round-2/review-db.md'] = 'VERDICT: CHANGES\n'
  r = await io.store.poll()
  v = r.snapshot.byId.get('001-a')
  check('a verdict appears when its file does, advisory marked', same(r.events.map((e) => [e.type, e.reviewer, e.verdict, e.advisory]), [['verdict', 'db', 'CHANGES', true]]), r.events)
  check('rounds read as on the board: gate, then each routed reviewer', same(v.rounds, [{ round: 1, gate: 'FAIL', reviews: {} }, { round: 2, gate: 'PASS', reviews: { code: 'pending', db: 'CHANGES' } }]), v.rounds)
  io.reads.length = 0
  r = await io.store.poll()
  check('a settled earlier round is not read again', r.events.length === 0 && !io.reads.some((u) => u.includes('round-1/')) && io.reads.some((u) => u.includes('round-2/')), io.reads)
  io.files['jobs/001-a/round-2/review-code.md'] = 'VERDICT: PASS\n'
  io.files['jobs/001-a/decision.md'] = 'APPROVE\n'
  put(io, '001-a', 'approve', { round: 2, cost_usd: 0.5, agents: { reviewers: { code: 'sonnet', db: 'opus' }, advisory: ['db'] } })
  r = await io.store.poll()
  check('the approver\'s call is a decision event', same(r.events.map((e) => [e.type, e.decision || e.verdict || e.to]), [['verdict', 'PASS'], ['decision', 'APPROVE'], ['move', 'approve']]), r.events)

  // ---- A server that goes away, and comes back ---------------------------------
  io.down = true
  r = await io.store.poll()
  check('a failed poll says why and keeps the last state', !r.ok && /fetch/.test(r.error) && r.snapshot.byId.get('001-a').stage === 'approve' && io.store.snapshot === r.snapshot, r.error)
  io.down = false
  put(io, '001-a', 'merging', { round: 2, cost_usd: 0.5, agents: { reviewers: { code: 'sonnet', db: 'opus' }, advisory: ['db'] } })
  const [p1, p2] = [io.store.poll(), io.store.poll()]
  check('a poll in flight is never doubled up', p1 === p2)
  r = await p1
  check('back again: the diff is against the last good state', r.ok && same(r.events.map((e) => [e.type, e.from, e.to]), [['move', 'approve', 'merging']]), r.events)
  io = folder({})
  r = await io.store.poll()
  check('no jobs/ folder: the board\'s explanation, not an empty island', !r.ok && r.error.startsWith('No jobs/ folder next to this page') && r.snapshot === null, r.error)

  // ---- Tokens: a count beside the cost, for the jobs that have one ----------------
  const TOKEN_TEXT = [[0, '0'], [999, '999'], [1000, '1.0k'], [1250, '1.3k'], [14449, '14.4k'], [14450, '14.5k'], [999949, '999.9k'],
    [999950, '1.0M'], [2345678, '2.3M'], [999950000, '1.0B'], [1234567890, '1.2B']]
  const shorts = TOKEN_TEXT.map(([n]) => OW.data.shortTokens(n))
  check("shortTokens gives the display rule's table", same(shorts, TOKEN_TEXT.map(([, t]) => t)), shorts)
  check('spend: the count and the cost, or the cost alone with no count',
    OW.data.spend(1.234, 14449) === '14.4k tokens / $1.23' && OW.data.spend(1.5, null) === '$1.50', [OW.data.spend(1.234, 14449), OW.data.spend(1.5, null)])
  const readings = (view, times) => times.map((ms) => OW.goods.counter(view, ms))
  const cost = (text) => ({ kind: 'cost', text }), tokens = (text) => ({ kind: 'tokens', text })
  let shown = readings({ cost: 1.234, tokens: 14449, done: false }, [0, 30000, 60000])
  check('the counter shows the cost, then the tokens, then the cost again', same(shown, [cost('$1.23'), tokens('14.4k tokens'), cost('$1.23')]), shown)
  shown = readings({ cost: 1.5, tokens: null, done: false }, [0, 30000, 45000])
  check('a job with no count keeps its cost on the counter', same(shown, [cost('$1.50'), cost('$1.50'), cost('$1.50')]), shown)
  shown = [...readings({ cost: 0, tokens: 500, done: false }, [0, 30000]), ...readings({ cost: 2, tokens: 500, done: true }, [0, 30000])]
  check('no counter for a job with no cost, or a finished one', shown.every((x) => x === null), shown)
  check('each reading stays up 30 seconds', T.timing.counterMs === 30000, T.timing.counterMs)
  io = folder({ 'config.json': '{}' })
  put(io, '001-t', 'build', { round: 1, tokens: 14449 }); put(io, '002-t', 'build', { round: 1 })
  r = await io.store.poll()
  check('a view carries its job\'s count, or null for a job.json with none; the total sums the counts there are',
    r.snapshot.byId.get('001-t').tokens === 14449 && r.snapshot.byId.get('002-t').tokens === null && r.snapshot.tokens === 14449,
    [r.snapshot.byId.get('001-t').tokens, r.snapshot.byId.get('002-t').tokens, r.snapshot.tokens])
  put(io, '001-t', 'build', { round: 1, tokens: 20000 })
  r = await io.store.poll()
  check('a count that changes with nothing else is no event', r.events.length === 0 && r.snapshot.tokens === 20000, r.events)

  // ---- The board's words for a job that waits on a person -----------------------
  io = folder({ 'config.json': '{}' })
  put(io, '001-h', 'needs-human', { pr: 8, round: 3 }); put(io, '002-h', 'handoff', { round: 1 }); put(io, '003-h', 'handoff', { round: 1, deliverable: 'files' })
  put(io, '004-h', 'needs-info', { issue_ref: 'PROJ-7', issue_url: 'https' + '://jira.example/PROJ-7', ticket: 'PROJ-9', ticket_ref: 'PROJ-9', ticket_url: 'javascript:alert(1)', reopen_of: '001-x' })
  io.files['jobs/001-h/decision.md'] = 'ESCALATE\n\n## Why\nReview rounds exhausted. Outstanding CHANGES in round-3/ from: code.\n'
  io.files['jobs/003-h/deliverables/01.sql'] = 'x'; io.files['jobs/003-h/deliverables/02.csv'] = 'y'
  r = await io.store.poll()
  const [a, b, c, d] = r.snapshot.jobs
  check('needs-human: the card\'s hint, and why in plain words', same(a.hint, ['merge PR #8 to approve', 'or give feedback: /factory <anything>']) && a.cause.text === 'review rounds exhausted' && a.flag === 'your call', a)
  check('handoff: the card\'s flag and hint, by deliverable', b.flag === 'ready for PR' && b.hint[0] === 'open a PR from factory/002-h and merge it' && c.flag === 'ready for handoff' && c.hint[0] === 'run the files on the ticket, then close it')
  check('a files job counts its deliverables', c.kind === 'files' && c.filesCount === 2 && b.filesCount === null)
  check('links as on the card; only a web address becomes a link', same(d.links, [{ text: 'issue PROJ-7', url: 'https' + '://jira.example/PROJ-7' }, { text: 'sub-task PROJ-9', url: null }]) && d.reopen === 'reopen of 001', d.links)
  io = folder({ 'config.json': '{}' }); put(io, '001-d', 'needs-decision', { ended: ago(0.01) }); put(io, '002-d', 'spec'); put(io, '003-d', 'needs-human', { round: 1 })
  r = await io.store.poll()
  const heldSpec = r.snapshot.jobs[0], heldLand = OW.state.place(r.snapshot, null)
  check('a held spec: the card\'s flag and hint, in the Needs human column, and not at work',
    heldSpec.flag === 'decision needed' && same(heldSpec.hint, ['approve the spec or send it back', '/factory <anything>']) && heldSpec.known && heldSpec.column === 'Needs human'
    && !heldSpec.live && !heldSpec.done && heldSpec.cause === null && r.snapshot.running === 1 && r.snapshot.problems.length === 0, heldSpec)
  const [heldAt, draftAt] = [heldLand.byId.get('001-d'), heldLand.byId.get('002-d')]
  check('it rests at the Drafting Table, apart from the spec being written, with the one facet it has cleared and nobody working on it',
    heldAt.district === 'blueprint' && draftAt.district === 'blueprint' && heldAt.station === 'needs-decision' && Math.hypot(heldAt.x - draftAt.x, heldAt.y - draftAt.y) > 1
    && heldAt.facets === 1 && !heldLand.crew.some((c) => c.job === '001-d') && heldLand.crew.some((c) => c.job === '002-d'), [heldAt, draftAt])
  check('and it is no alarm: only the job that needs a human is in the Alarm Bay', same(heldLand.alarm.waiting, ['003-d']) && !('001-d' in heldLand.alarm.causes))
  io = folder({ 'config.json': '{}' }); put(io, '001-k', 'parked', { round: 1, ended: ago(0.01), parked: PARKED('build', 'ticket closed') }); put(io, '002-k', 'intake'); put(io, '003-k', 'needs-info'); put(io, '004-k', 'parked', { parked: null })
  r = await io.store.poll()
  const shelved = r.snapshot.jobs[0], dock = OW.state.place(r.snapshot, null)
  check('a parked job: its flag, and a hint with why, where it resumes, and how to resume or reject it; in Needs human, and not at work',
    shelved.flag === 'parked' && same(shelved.hint, ['ticket closed; resumes from build', 'once the ticket is open and labeled again: /factory run', 'or reject it: /factory <anything>'])
    && shelved.known && shelved.column === 'Needs human' && !shelved.live && !shelved.done && !shelved.compact && shelved.cause === null && r.snapshot.running === 1 && r.snapshot.problems.length === 0, shelved)
  const spots = ['001-k', '002-k', '003-k'].map((id) => dock.byId.get(id))
  check('it rests at the Receiving Dock, apart from the job at intake and the one with a question, with nobody working on it',
    spots.every((p) => p.district === 'receiving') && spots[0].station === 'parked' && [1, 2].every((i) => Math.hypot(spots[0].x - spots[i].x, spots[0].y - spots[i].y) > 1)
    && !dock.crew.some((c) => c.job === '001-k') && dock.alarm.calm, spots)
  io = folder({ 'config.json': '{}' }); for (const id of ['001-k', '002-k', '003-k']) put(io, id, 'parked', { round: 1, parked: PARKED('build') })
  const row = [...OW.state.place((await io.store.poll()).snapshot, null).products].sort((a, b) => a.x - b.x)
  check('three parked jobs stand in one row, a tile or more apart', row.length === 3 && row.every((p) => p.y === row[0].y) && row[1].x - row[0].x >= 1 && row[2].x - row[1].x >= 1, row)
  check('a parked job whose record can\'t be read is still shown, with no hint', r.snapshot.jobs[3].flag === 'parked' && same(r.snapshot.jobs[3].hint, []) && dock.byId.get('004-k').station === 'parked', r.snapshot.jobs[3])
  io = folder({ 'config.json': '{}', 'jobs/001-k/decision.md': 'APPROVE\n' }); put(io, '001-k', 'merging', { round: 1 }); await io.store.poll()
  const around = []
  for (const [stage, extra] of [['parked', { parked: PARKED('merging') }], ['merging', {}]]) { put(io, '001-k', stage, { round: 1, ...extra }); around.push(...(await io.store.poll()).events.map((e) => e.type)) }
  check('parked after its approval and back: two moves, and the approval isn\'t stamped again', same(around, ['move', 'move']), around)
  const why = (text, build) => OW.data.escalationCause('ESCALATE\n\n## Why\n' + text + '\n', build || null)
  const causes = [why('The builder is blocked:\n\nNo database.', 'STATUS: BLOCKED\n\n### Live data request\n1. q\n'), why('The gate failed in round 3, the last allowed round.'), why('Review rounds exhausted. Outstanding'),
    why('The branch conflicts with main in: a.py'), why('The gate failed after syncing with main.'), OW.data.escalationCause('ESCALATE\n\n## Why\nRisky.\n\n## For the human\nLook.\n', null), why('???'), OW.data.escalationCause(null, null)]
  check('the five escalation causes are told apart; anything else is unknown',
    same(causes.map((x) => x.kind), ['builder-blocked', 'gate-failed', 'rounds-exhausted', 'merge-failed', 'merge-failed', 'approver', 'unknown', 'unknown']) && causes[0].keyNeeded && !causes[1].keyNeeded, causes)

  // ---- Motion: how a move is walked ----------------------------------------------
  const M = OW.motion
  const RUNNING = ['intake', 'spec', 'build', 'gate', 'review', 'approve', 'merging']
  const shelfWalks = [...RUNNING.flatMap((s) => [[s, 'parked'], ['parked', s]]), ['parked', 'rejected'], ['parked', 'merged']].map(([a, b]) => [a, b, M.plan(a, b)])
  check('every move to and from parked has a path of its own, one hop long', shelfWalks.every(([a, b, p]) => p && p.hops === 1 && p.legs.length === 1 && p.legs[0][0] === a && p.legs[0][p.legs[0].length - 1] === b), shelfWalks.filter((x) => !x[2]))
  const everyStage = T.stages.map((s) => s.stage)
  const through = everyStage.flatMap((a) => everyStage.filter((b) => a !== 'parked' && b !== 'parked').map((b) => M.stagePath(a, b))).filter((p) => p && p.includes('parked'))
  check('a move that skipped stages never seems to go by way of parked', through.length === 0 && same(M.stagePath('intake', 'review'), ['intake', 'spec', 'build', 'gate', 'review']) && same(M.stagePath('needs-human', 'parked'), ['needs-human', 'build', 'parked']), through)
  check('a move that skipped stages walks the stages between', same(M.stagePath('build', 'approve'), ['build', 'gate', 'review', 'approve']))
  const far = M.plan('intake', 'approve')
  check('at most three hops are played, then it snaps', far.hops === 5 && far.legs.length === 3 && far.snap && !M.plan('intake', 'spec').snap, far)
  check('rework rides the overhead rail; a failed gate goes back along the belt', M.route('review', 'build').some((n) => n.startsWith('rail')) && same(M.route('gate', 'build'), ['gate', 'build']))
  const legal = Object.entries(T.transitions).flatMap(([from, tos]) => [...tos, 'merged'].map((to) => [from, to]))
  const stuck = legal.filter(([from, to]) => { const p = M.plan(from, to); return !p || p.hops !== 1 || p.legs[0][0] !== from || p.legs[0][p.legs[0].length - 1] !== to })
  check('every legal move has a path, start to end', stuck.length === 0, stuck)
  check('a finished job, or an unknown stage, has no path: it is just placed', M.plan('merged', 'build') === null && M.plan('build', 'teleporting') === null && M.plan('teleporting', 'build') === null)
  check('a transit takes 1.5 to 5 seconds; catching up is faster', M.duration(1, 1) === 1500 && M.duration(999, 1) === 5000 && M.duration(999, 3) < 5000)
  const chuteKeys = T.edges.filter(([, , kind]) => kind === 'chute').map(([a, b]) => a + '>' + b)
  const slideKeys = [...OW.scene.plan().slides.keys()]
  check('one flume per chute edge, and every one of them into the Scrap Heap',
    same([...slideKeys].sort(), [...chuteKeys].sort()) && slideKeys.length === 6 && slideKeys.every((k) => /^[a-z-]+>rejected$/.test(k)), slideKeys)
  const legsOf = (from, to) => M.plan(from, to).legs.flatMap((leg, i) => (i ? leg.slice(1) : leg))
  const wrongFlume = T.edges.filter(([a, b, kind]) => kind === 'chute' && b === 'rejected' && !same(M.chutes(legsOf(a, 'rejected')), [a + '>rejected'])).map(([a]) => a)
  check('a reject slides down its own flume and no other', wrongFlume.length === 0, wrongFlume)
  check('a move that uses no chute slides down none', same(M.chutes(legsOf('intake', 'spec')), []) && same(M.chutes(legsOf('review', 'build')), []))

  const q = M.createQueue()
  for (const id of ['a', 'b', 'c', 'd']) q.push({ job: id, from: 'build', to: 'gate' }, 0)
  let t = q.tick(100)
  check('two transits at once; the rest wait', same(t.started.map((x) => x.job), ['a', 'b']) && same(q.size(), { waiting: 2, active: 2 }))
  q.push({ job: 'e', from: 'review', to: 'needs-human' }, 200)
  q.push({ job: 'c', from: 'gate', to: 'review' }, 300)
  q.finish('a'); t = q.tick(400)
  check('an escalation jumps the queue', same(t.started.map((x) => x.job), ['e']), t.started)
  const q2 = M.createQueue()
  for (const id of ['a', 'b', 'c']) q2.push({ job: id, from: 'build', to: 'gate' }, 0)
  q2.tick(1); q2.push({ job: 'e', from: 'review', to: 'needs-human' }, 2); t = q2.tick(3)
  check('and does not wait for a free place: the rescue plays whatever else is going on', same(t.started.map((x) => x.job), ['e']) && same(q2.size(), { waiting: 1, active: 3 }), [t.started, q2.size()])
  q.finish('b'); t = q.tick(500)
  check('a job has one waiting move; a newer one moves its destination', same(t.started.map((x) => [x.job, x.from, x.to]), [['c', 'build', 'review']]), t.started)
  q.finish('e'); q.finish('c'); t = q.tick(10200)
  check('a move that waited over ten seconds is skipped, not replayed', t.started.length === 0 && same(t.skipped.map((x) => x.job), ['d']) && same(q.size(), { waiting: 0, active: 0 }), t)
  q.push({ job: 'f', from: 'build', to: 'gate' }, 0); q.tick(1); q.push({ job: 'f', from: 'gate', to: 'review' }, 2); t = q.tick(3)
  check('a job never plays two transits at once', t.started.length === 0 && q.state('f') === 'active' && q.size().waiting === 1)
  q.clear()
  check('clearing the queue forgets everything (a tab coming back)', same(q.size(), { waiting: 0, active: 0 }) && q.state('f') === null)

  // ---- The crew: who is at work follows from the jobs alone ------------------------
  const at = (w, off) => w.crew.filter((c) => c.offDuty === off).map((c) => c.role).sort()
  io = folder({ 'config.json': '{"concurrency": 3}' }); io.dirs = ['jobs/']
  r = await io.store.poll(); world = OW.state.place(r.snapshot, null)
  check('an idle factory shows its spare capacity: the inspector, the drafter and a builder per bay, off duty',
    same(at(world, true), ['builder', 'builder', 'builder', 'intake', 'spec-writer']) && at(world, false).length === 0, world.crew.map((c) => c.key))
  check('with no job in review every lens station is under its dust sheet',
    world.rings.length === 3 && world.rings.every((g) => g.job === null && g.stations.length === T.reviewers.length && g.stations.every((x) => !x.routed && !x.staffed)))
  check('no person is on the island when no human is involved', world.people.length === 0)
  const reviewers = { reviewers: { code: 'sonnet', security: 'claude-opus-5-5', db: 'opus' }, advisory: ['db'] }
  const seen = []
  const stepTo = async (stage, extra) => {
    put(io, '001-a', stage, { agents: reviewers, ...extra })
    r = await io.store.poll(); world = OW.state.place(r.snapshot, world)
    seen.push([stage, at(world, false).join('+'), world.byId.get('001-a').facets])
    return world
  }
  await stepTo('intake')
  const inspector = world.crew.find((c) => !c.offDuty)
  check('the inspector comes on shift for a job in intake, wearing Fable\'s three stars', inspector.role === 'intake' && inspector.tier === 3 && inspector.job === '001-a' && !at(world, true).includes('intake'), inspector)
  await stepTo('spec'); await stepTo('build', { round: 1 })
  check('a builder at work leaves two bays\' builders off duty', same(at(world, true), ['builder', 'builder', 'intake', 'spec-writer']))
  await stepTo('gate', { round: 1 })
  io.files['jobs/001-a/round-1/checks.md'] = 'GATE: PASS\n'
  await stepTo('review', { round: 1 })
  let mine = world.crew.filter((c) => !c.offDuty)
  let stations = Object.fromEntries(world.rings.find((g) => g.job === '001-a').stations.map((x) => [x.name, x]))
  check('reviewers appear only for the routed reviewers', same(mine.map((c) => c.reviewer).sort(), ['code', 'db', 'security']), mine.map((c) => c.key))
  check('stations for the rest stay covered', ['ux', 'ui', 'silent-failures'].every((n) => !stations[n].routed && !stations[n].staffed) && ['code', 'db', 'security'].every((n) => stations[n].routed && stations[n].staffed && stations[n].verdict === 'pending'))
  check('a reviewer on trial is marked; its tier is its model\'s', mine.find((c) => c.reviewer === 'db').advisory && stations.db.advisory && !stations.code.advisory
    && same(mine.map((c) => [c.reviewer, c.tier]).sort(), [['code', 1], ['db', 2], ['security', 2]]), mine.map((c) => [c.reviewer, c.tier, c.advisory]))
  check('each reviewer stands at its own station, beside the turntable, never on the product',
    new Set(mine.map((c) => c.x.toFixed(2) + ',' + c.y.toFixed(2))).size === 3 && mine.every((c) => Math.hypot(c.x - c.toward.x, c.y - c.toward.y) > 1.5))
  io.files['jobs/001-a/round-1/review-code.md'] = 'VERDICT: PASS\n'; io.files['jobs/001-a/round-1/review-db.md'] = 'VERDICT: CHANGES\n'
  await stepTo('review', { round: 1 })
  stations = Object.fromEntries(world.rings.find((g) => g.job === '001-a').stations.map((x) => [x.name, x]))
  check('a reviewer leaves when its file lands; its station keeps the verdict', same(at(world, false), ['reviewer-security'])
    && stations.code.verdict === 'PASS' && !stations.code.staffed && stations.db.verdict === 'CHANGES' && stations.db.advisory && stations.security.staffed, stations)
  const seals = OW.goods.sealsOf(r.snapshot.byId.get('001-a'))
  check('a product\'s seals are the board\'s chips: gate, then each routed reviewer, same labels and values',
    same(seals.map((e) => [e.label, e.verdict, e.advisory]), [['gate', 'PASS', false], ['code', 'PASS', false], ['sec', 'pending', false], ['db', 'CHANGES', true]]), seals)
  io.files['jobs/001-a/round-1/review-security.md'] = 'VERDICT: PASS\n'
  await stepTo('approve', { round: 1 }); await stepTo('merging', { round: 1 }); await stepTo('merged', { round: 1, ended: ago(0.001) })
  check('crew appear when their stage begins and leave when it ends; the gate and the Main Line are machines',
    same(seen.map((x) => x.slice(0, 2)), [['intake', 'intake'], ['spec', 'spec-writer'], ['build', 'builder'], ['gate', ''], ['review', 'reviewer-code+reviewer-db+reviewer-security'],
      ['review', 'reviewer-security'], ['approve', 'approver'], ['merging', ''], ['merged', '']]), seen)
  check('a facet lights for each stage a job clears', same(seen.map((x) => x[2]), [0, 1, 2, 3, 4, 4, 5, 6, 7]), seen.map((x) => x[2]))
  const facets = (stage, extra, files) => { const f = folder({ 'config.json': '{}', ...files }); put(f, '001-f', stage, extra); return f.store.poll().then((x) => OW.state.place(x.snapshot, null).byId.get('001-f')) }
  const because = (text) => ({ 'jobs/001-f/decision.md': 'ESCALATE\n\n## Why\n' + text + '\n' })
  const lit = [await facets('build', { round: 2 }), await facets('needs-human', { round: 3 }, because('Review rounds exhausted.')), await facets('needs-human', { round: 1 }, because('The builder is blocked: no key.')),
    await facets('handoff', { round: 1 }), await facets('needs-info'), await facets('rejected', { ended: ago(0.01) })]
  check('rework puts a job back at the bench; a job that waits on a person keeps what it had', same(lit.map((x) => [x.facets, x.raw]), [[2, false], [4, false], [2, false], [6, false], [0, true], [0, true]]), lit.map((x) => [x.facets, x.raw]))
  const shelvedAt = {}
  for (const s of OW.data.LIVE) shelvedAt[s] = (await facets('parked', { round: 1, parked: PARKED(s) })).facets === (await facets(s, { round: 1 })).facets
  check('a parked job keeps the facets of the stage it was parked from, whichever of the seven that was', Object.keys(shelvedAt).length === 7 && Object.values(shelvedAt).every(Boolean), shelvedAt)
  check('model tiers: Fable three stars, Opus two, Sonnet one, Haiku a dot', same(['claude-fable-5-2', 'opus', 'claude-sonnet-5-5', 'haiku', 'something-else', null].map(OW.state.tier), [3, 2, 1, 0, null, null]))

  // People are there when a human is involved, and only then.
  io = folder({ 'config.json': JSON.stringify({ repos: { api: {}, web: { color: '#123456' } } }) })
  put(io, '001-p', 'needs-info'); put(io, '002-p', 'needs-human', { round: 1 }); put(io, '003-p', 'handoff', { round: 1 }); put(io, '004-p', 'intake', { reopened: { at: ago(1) } }); put(io, '005-p', 'build', { round: 1, reopened: { at: ago(1) } })
  r = await io.store.poll(); world = OW.state.place(r.snapshot, null)
  check('the author, the courier and the QA driver each stand for a human who is involved',
    same(world.people.map((x) => [x.who, x.jobs]).sort(), [['author', ['001-p']], ['courier', ['003-p']], ['driver', ['004-p']]]), world.people)
  check('a job in the Alarm Bay waits for a person who has not come yet: the operator walks in when it is resolved',
    !world.people.some((x) => x.who === 'operator') && same(world.alarm.waiting, ['002-p']) && !world.alarm.calm, world.alarm)
  check('one dock in the harbor per repo, in the repo\'s color', same(world.docks.map((d) => [d.repo, d.color]), [['api', T.repoColors[0]], ['web', '#123456']])
    && same(OW.state.place((await folder({ 'config.json': '{}', 'jobs/x': '' }).store.poll()).snapshot, null).docks.map((d) => d.repo), [null]), world.docks)

  // ---- The alarm: who waits, why, and what the lights do ---------------------------
  const AL = OW.alarm, A = T.alarm
  io = folder({ 'config.json': '{}' })
  const whys = { '001-w': 'The builder is blocked:\n\nNo key.', '002-w': 'The gate failed in round 3, the last allowed round.', '003-w': 'Review rounds exhausted. Outstanding', '004-w': 'The merge failed:\n\nboom', '006-w': 'Who knows.' }
  for (const [id, text] of Object.entries(whys)) { put(io, id, 'needs-human', { round: 3 }); io.files['jobs/' + id + '/decision.md'] = 'ESCALATE\n\n## Why\n' + text + '\n' }
  put(io, '005-w', 'needs-human', { round: 1 }); io.files['jobs/005-w/decision.md'] = 'ESCALATE\n\n## Why\nRisky.\n\n## For the human\nLook.\n'
  put(io, '007-w', 'needs-human', { round: 1 }); put(io, '008-w', 'handoff', { round: 1 }); put(io, '009-w', 'build', { round: 1 })
  r = await io.store.poll(); world = OW.state.place(r.snapshot, null)
  check('every escalated job has a pad slot of its own', same(world.alarm.waiting.length, 7) && new Set(world.alarm.waiting.map((id) => world.byId.get(id).x + ',' + world.byId.get(id).y)).size === 7 && world.alarm.waiting.every((id) => world.byId.get(id).district === 'alarm'))
  check('each waits for its own cause; one nobody can read is unknown, without error',
    same(world.alarm.causes, { '001-w': 'builder-blocked', '002-w': 'gate-failed', '003-w': 'rounds-exhausted', '004-w': 'merge-failed', '005-w': 'approver', '006-w': 'unknown', '007-w': 'unknown' }), world.alarm.causes)
  check('the five causes show five different accidents; unknown falls back to the plain stall',
    new Set(['builder-blocked', 'gate-failed', 'rounds-exhausted', 'approver', 'merge-failed'].map((k) => AL.cause(k).accident)).size === 5
    && AL.cause('unknown').accident === 'stall' && AL.cause('something-new') === AL.cause('unknown') && AL.cause(undefined).icon === 'bang')
  check('handoff never uses the alarm', !world.alarm.waiting.includes('008-w') && world.byId.get('008-w').district === 'handoff')
  for (const id of Object.keys(whys).concat(['005-w', '007-w'])) delete io.files['jobs/' + id + '/job.json']
  r = await io.store.poll(); world = OW.state.place(r.snapshot, world)
  check('with no job in needs-human the alarm is calm', world.alarm.calm && world.alarm.waiting.length === 0 && !world.districts.find((d) => d.id === 'alarm').lit)
  check('one live escalation lasts under ten seconds', AL.totalMs <= 10000 && AL.totalMs === Math.max(A.sirenDelayMs + A.sirenMs, A.rescueDelayMs + A.rescueMaxMs), AL.totalMs)
  check('accident, then siren, then rescue, then settled', same([0, A.sirenDelayMs - 1, A.sirenDelayMs, A.rescueDelayMs, AL.totalMs - 1, AL.totalMs, -5].map(AL.phase),
    ['accident', 'accident', A.sirenDelayMs < A.rescueDelayMs ? 'siren' : 'rescue', 'rescue', 'rescue', 'settled', 'settled']))
  const sirens = []; for (let ms = -100; ms <= AL.totalMs + 100; ms += 10) sirens.push(AL.siren(ms))
  const jump = Math.max(...sirens.slice(1).map((v, i) => Math.abs(v - sirens[i])))
  check('the siren is silent during the accident, rises, holds its full effect and falls to nothing: no step in it',
    AL.siren(0) === 0 && AL.siren(A.sirenDelayMs) === 0 && AL.siren(A.sirenDelayMs + A.sirenMs / 2) === 1 && AL.siren(AL.totalMs + 1) === 0 && jump < 0.03 && sirens.every((v) => v >= 0 && v <= 1), jump)
  // The island's shift toward magenta, stepped a frame at a time at 30 fps, through a whole siren and the calm after.
  let level = 0, worst = 0, top = 0, calmAt = null
  for (let ms = 0; ms <= AL.totalMs + 6000; ms += 34) {
    const next = AL.ambient(level, AL.siren(ms), 34)
    worst = Math.max(worst, Math.abs(next - level)); top = Math.max(top, next); level = next
    if (ms > A.sirenDelayMs + A.sirenMs && level === 0 && calmAt === null) calmAt = ms - (A.sirenDelayMs + A.sirenMs)
  }
  check('the ambient light shifts by a quarter at most, never by more than a tenth in a frame', Math.abs(top - 0.25) < 1e-9 && worst <= 0.10 && AL.worstFrameStep() <= 0.10, [top, worst, AL.worstFrameStep()])
  check('and the island is fully calm within five seconds of the siren ending', calmAt !== null && calmAt <= 5000, calmAt)
  const flashes = (fn, ms) => { let n = 0, was = fn(0) > 0.5; for (let t = 1; t <= ms; t++) { const on = fn(t) > 0.5; if (on && !was) n++; was = on } return n / (ms / 1000) }
  check('the settled beacon: one slow pulse per waiting job, in a row, then a pause; never more than one a second',
    [1, 2, 3, 9].every((n) => flashes((t) => AL.settledBeacon(t, n), 60000) <= 1) && AL.settledBeacon(123, 0) === 0
    && Math.round(flashes((t) => AL.settledBeacon(t, 3), 3 * A.settledPulseMs + A.settledGapMs) * (3 * A.settledPulseMs + A.settledGapMs) / 1000) === 3
    && AL.settledBeacon(A.maxPulses * A.settledPulseMs + 10, 99) === 0, [flashes((t) => AL.settledBeacon(t, 1), 60000), flashes((t) => AL.settledBeacon(t, 3), 60000)])
  check('nothing the alarm draws flashes more than three times a second', Object.values(AL.flashRates()).every((hz) => hz > 0 && hz <= 3) && flashes(AL.sirenBeacon, 10000) <= 3, AL.flashRates())
  const shakes = [0, 50, 100, 200, 399].map((ms) => Math.hypot(AL.shake(ms).x, AL.shake(ms).y))
  check('the shake is at most 8 px and gone in 0.4 s', shakes.every((d) => d <= 8) && shakes[1] > 0 && same(AL.shake(400), { x: 0, y: 0 }) && same(AL.shake(-1), { x: 0, y: 0 }), shakes)
  check('the cone of light turns once every few seconds', AL.cone(0) === 0 && Math.abs(AL.cone(A.coneRevMs / 2) - Math.PI) < 1e-9 && AL.cone(A.coneRevMs) === 0)

  // The power: out when the factory can't be read, back district by district, left to right.
  const P = T.power
  const outage = (rank) => { let v = 1; const seen = []; for (let ms = 0; ms <= 3000; ms += 34) { v = AL.power(v, false, ms, rank, 34); seen.push(v) } return seen }
  const down = outage(0.5)
  check('an outage fades the lights to 15%, gently', Math.abs(down[down.length - 1] - 0.15) < 1e-9 && down.findIndex((v) => v <= 0.15 + 1e-9) * 34 >= 1000 && down.every((v, i) => i === 0 || down[i - 1] - v <= 0.10))
  const back = (rank) => { let v = P.floor; for (let ms = 0; ms <= 4000; ms += 34) { v = AL.power(v, true, ms, rank, 34); if (v >= 1) return ms } return null }
  check('the lights come back left to right, all of them in about 1.5 seconds', back(0) < back(0.5) && back(0.5) < back(1) && back(1) >= 1200 && back(1) <= 1800 && back(0) <= 700, [back(0), back(0.5), back(1)])

  // The Tour camera: one thing at a time, and an escalation always takes it.
  const move = (job, to) => ({ type: 'move', job, from: 'build', to })
  let shot = AL.shot(null, move('a', 'gate'), 1000)
  check('the Tour camera watches a move', shot.job === 'a' && !shot.urgent && shot.until === 1000 + T.tour.shotMs, shot)
  check('it keeps to one thing at a time', AL.shot(shot, move('b', 'gate'), 2000) === shot && AL.shot(shot, { type: 'verdict', job: 'b' }, 2000) === shot)
  const urgent = AL.shot(shot, move('c', 'needs-human'), 2000)
  check('an escalation always takes it, for as long as the alarm plays', urgent.job === 'c' && urgent.urgent && urgent.until === 2000 + AL.totalMs, urgent)
  check('nothing else takes it back until the alarm has played', AL.shot(urgent, move('d', 'review'), 5000) === urgent && AL.shot(urgent, { type: 'arrive', job: 'd' }, 5000) === urgent
    && AL.shot(urgent, move('d', 'review'), 2000 + AL.totalMs).job === 'd' && AL.shot(urgent, move('e', 'needs-human'), 3000).job === 'e')
  check('when nothing is happening it holds the overview', AL.shot(null, { type: 'coin', job: 'a' }, 0) === null && AL.shot(null, { type: 'verdict', job: 'a' }, 0) === null)

  // The camera moved by hand: it never leaves the overview's frame.
  const CM = OW.camera, FR = T.free
  const win = { w: 1280, h: 720 }
  const near = (a, b) => Math.abs(a - b) < 1e-9
  const framed = (v, s) => v.f >= 1 && v.f <= FR.maxZoom && v.cx >= s.w / (2 * v.f) - 1e-9 && v.cx <= s.w - s.w / (2 * v.f) + 1e-9 && v.cy >= s.h / (2 * v.f) - 1e-9 && v.cy <= s.h - s.h / (2 * v.f) + 1e-9
  const dice = OW.art.seeded(72)
  const strays = []
  for (let i = 0; i < 500; i++) {
    const s = { w: 320 + dice() * 3000, h: 240 + dice() * 2000 }
    const v = { f: dice() * 4 - 0.5, cx: (dice() * 3 - 1) * s.w, cy: (dice() * 3 - 1) * s.h }
    const p = { x: dice() * s.w, y: dice() * s.h }
    for (const out of [CM.clamp(v, s, FR.maxZoom), CM.zoomAt(CM.clamp(v, s, FR.maxZoom), p, dice() * 4, s, FR.maxZoom), CM.pan(CM.clamp(v, s, FR.maxZoom), (dice() - 0.5) * 9000, (dice() - 0.5) * 9000, s, FR.maxZoom), CM.focus({ x: v.cx, y: v.cy }, s, FR.maxZoom)]) if (!framed(out, s)) strays.push([v, s, out])
  }
  check('any view is brought inside the overview\'s frame, no closer than the camera goes', strays.length === 0, strays.slice(0, 2))
  const whole = { f: 1, cx: win.w / 2, cy: win.h / 2 }
  check('all the way out there is one view, the centre, wherever it was asked to look',
    same(CM.clamp({ f: 1, cx: 5, cy: 9000 }, win, FR.maxZoom), whole) && same(CM.clamp({ f: 0.2, cx: -40, cy: 40 }, win, FR.maxZoom), whole)
    && same(CM.zoomAt({ f: 1.4, cx: 300, cy: 200 }, { x: 10, y: 10 }, 0.5, win, FR.maxZoom), whole))
  check('and a drag there moves nothing', same(CM.pan(whole, 300, -200, win, FR.maxZoom), whole) && same(CM.pan(whole, -1, 1, win, FR.maxZoom), whole))
  const under = (v, p) => ({ x: (p.x - win.w / 2) / v.f + v.cx, y: (p.y - win.h / 2) / v.f + v.cy })
  const pointer = { x: 900, y: 250 }
  const closer = CM.zoomAt(whole, pointer, 1.3, win, FR.maxZoom)
  const closest = CM.zoomAt(closer, pointer, 99, win, FR.maxZoom)
  check('zooming about a point keeps what is under it there', closer.f === 1.3 && closest.f === FR.maxZoom
    && near(under(closer, pointer).x, under(whole, pointer).x) && near(under(closer, pointer).y, under(whole, pointer).y)
    && near(under(closest, pointer).x, under(whole, pointer).x) && near(under(closest, pointer).y, under(whole, pointer).y), [closer, closest])
  const dragTo = CM.pan(closest, -30, 20, win, FR.maxZoom)
  check('a drag carries the island with the pointer', dragTo.f === closest.f && near(under(dragTo, { x: pointer.x - 30, y: pointer.y + 20 }).x, under(closest, pointer).x)
    && near(under(dragTo, { x: pointer.x - 30, y: pointer.y + 20 }).y, under(closest, pointer).y), dragTo)
  const middle = CM.focus({ x: 600, y: 400 }, win, FR.maxZoom), corner = CM.focus({ x: 3, y: 715 }, win, FR.maxZoom)
  check('a focus is as close as the camera goes, on the point, or as near to it as the frame allows',
    same(middle, { f: FR.maxZoom, cx: 600, cy: 400 }) && corner.f === FR.maxZoom && near(corner.cx, win.w / (2 * FR.maxZoom)) && near(corner.cy, win.h - win.h / (2 * FR.maxZoom)), [middle, corner])
  check('a press that has moved no further than the threshold is a click; past it, a drag',
    !CM.dragged({ x: 10, y: 10 }, { x: 10, y: 10 }, FR.dragPx) && !CM.dragged({ x: 10, y: 10 }, { x: 10 + FR.dragPx, y: 10 }, FR.dragPx) && !CM.dragged({ x: 10, y: 10 }, { x: 10, y: 10 - FR.dragPx }, FR.dragPx)
    && CM.dragged({ x: 10, y: 10 }, { x: 10 + FR.dragPx + 0.5, y: 10 }, FR.dragPx) && CM.dragged({ x: 10, y: 10 }, { x: 10 - FR.dragPx, y: 10 + FR.dragPx }, FR.dragPx))

  // The cast's kit has what the tables ask of it.
  const K = OW.cast
  const props = [...T.crew.roles, ...T.reviewers].map((x) => x.prop)
  const motions = [...T.crew.roles, ...T.reviewers].map((x) => x.motion).concat(T.crew.offDuty.map((x) => x.pose), ['walk', 'salute', 'cheer', 'freeze', 'lift'])
  check('every role has its prop and its motion', props.every((x) => typeof K.PROPS[x] === 'function') && motions.every((x) => typeof K.MOTIONS[x] === 'function'), [props.filter((x) => !K.PROPS[x]), motions.filter((x) => !K.MOTIONS[x])])
  const recipes = Array.from({ length: 60 }, (_, i) => JSON.stringify(K.recipe('builder:' + i)))
  check('a robot is a seeded recipe: the same role on the same job is the same robot', same(K.recipe('builder:003'), K.recipe('builder:003')) && new Set(recipes).size > 20, new Set(recipes).size)
  check('the kit: 4 bodies, 6 heads, 8 tints', K.BODIES.length === 4 && K.HEADS === 6 && K.TINTS.length === 8)
  check('the lens stations come three to a side, so nobody stands in front of the product', T.crew.ring.stands.filter(([u]) => u < 0).length === 3 && T.crew.ring.stands.filter(([u]) => u > 0).length === 3 && T.crew.ring.stands.every(([u]) => Math.abs(u) >= 1))
  // The hammer: head up on the backswing, head-first onto the bench, and the spark on the landing.
  const headAt = (fore) => { const r = K.grip('hammer', fore) - fore; return [12.5 * Math.sin(r), -12.5 * Math.cos(r)] }
  const swing = Array.from({ length: 151 }, (_, i) => 0.7 + i * 0.01)
  const hung = swing.filter((fore) => fore > Math.PI / 2 && !(headAt(fore)[1] < 0))
  check('a raised hammer has its head above the hand, and it lands head-first in front', hung.length === 0 && headAt(0.7)[0] > 0 && headAt(0.7)[1] > 0 && [2.7, 2.8].every((a) => headAt(a)[1] < 0) && [0, 0.25].every((a) => headAt(a)[1] > 0), [hung.slice(0, 3), headAt(0.7)])
  const others = Object.keys(K.PROPS).filter((x) => x !== 'hammer')
  const turned = others.filter((x) => ![0, 0.25, 0.7, 1.3, 2.2, 2.8].every((a) => K.grip(x, a) === a * 0.55 + Math.PI))
  check('every other prop keeps its grip', others.length > 0 && turned.length === 0, turned)
  const landed = []
  for (let i = 1; i <= 3000; i++) if (K.MOTIONS.hammer(i / 1000).strike !== K.MOTIONS.hammer((i - 1) / 1000).strike) landed.push(K.MOTIONS.hammer(i / 1000).fore)
  let slow = 0
  for (let i = 1; i <= 45; i++) if (K.MOTIONS.hammer(i / 15).strike !== K.MOTIONS.hammer((i - 1) / 15).strike) slow++
  check('the hammer strikes once a stroke, at the bottom of it, even at 15 frames a second', landed.length === 4 && landed.every((fore) => Math.abs(fore - 0.7) < 0.02) && slow === 4, [landed, slow])

  // ---- The demo: every scenario, through the same data layer -----------------------
  const D = OW.demo
  const text = (run) => JSON.stringify([...run.files])
  check('the demo is a pure function of seed and time', text(D.build(3, 300)) === text(D.build(3, 300)) && text(D.build(3, 300)) !== text(D.build(4, 300)))
  let clock = 0
  const built = () => D.build(0, clock)
  const demo = OW.data.createStore({ now: () => D.EPOCH + clock * 1000, isColor: () => false, source: {
    async text(url) { const x = built().files.get(url); if (x === undefined) throw Object.assign(new Error('404'), { status: 404 }); return x },
    async list(url) { return D.listing(built(), url) } } })
  const moves = {}, events = {}, views = {}, kinds = new Set(); let ok = true, most = 0, sum = 0, polls = 0, problems = new Set(), crewed = true
  world = null
  for (clock = 0; clock <= 880; clock += 0.5) {
    r = await demo.poll(); ok = ok && r.ok
    world = OW.state.place(r.snapshot, world)
    const live = r.snapshot.jobs.filter((x) => x.live).length
    most = Math.max(most, live); sum += live; polls++
    for (const x of r.snapshot.problems) problems.add(x)
    for (const v of r.snapshot.jobs) (views[v.id] = views[v.id] || {})[v.stage] = v
    // Never a reviewer at a station the job wasn't routed to.
    crewed = crewed && world.crew.every((c) => !c.reviewer || r.snapshot.byId.get(c.job).reviewers.includes(c.reviewer))
    for (const e of r.events) {
      kinds.add(e.type)
      ;(events[e.job] = events[e.job] || []).push(e)
      if (e.type === 'move') (moves[e.job] = moves[e.job] || []).push([e.from, e.to, clock])
    }
  }
  const scripts = Object.fromEntries(T.demo.scenarios.map((sc, k) => [sc.name, D.script(0, k)]))
  const walked = (name) => (moves[scripts[name].id] || []).map((m) => m[1])
  const off = T.demo.scenarios.filter((sc) => !same(walked(sc.name), sc.steps.slice(1).map((x) => x.stage))).map((sc) => [sc.name, walked(sc.name)])
  check('every scenario plays in turn, and each job walks its scenario one stage at a time', ok && same(Object.keys(scripts), T.demo.scenarios.map((sc) => sc.name)) && off.length === 0, off)
  const known = (stage) => stage in T.transitions || T.terminal.includes(stage)
  check('every demo move is one the factory makes', Object.values(moves).flat().every(([from, to]) => !known(from) || !known(to) || T.transitions[from].includes(to) || to === 'merged'))
  const clean = moves[scripts.clean.id]
  check('the clean path takes about 90 seconds, intake to merged', Math.abs(clean[clean.length - 1][2] - scripts.clean.start - 90) < 6, clean[clean.length - 1][2] - scripts.clean.start)
  check('the demo makes every kind of event', ['arrive', 'move', 'new-round', 'gate-result', 'verdict', 'decision', 'coin'].every((k) => kinds.has(k)), [...kinds])
  check('the demo keeps about `concurrency` jobs at work', most >= 3 && most <= 4 && sum / polls > 2, [most, sum / polls])
  check('the crew at the lens stations are always routed reviewers', crewed)
  const demoJobs = []
  for (let t = 0; t <= 880; t += 10) for (const [name, x] of D.build(0, t).files) if (name.endsWith('/job.json')) demoJobs.push(JSON.parse(x))
  const counted = demoJobs.map((j) => j.tokens)
  check('every demo job.json has a token count, and the counts reach millions',
    demoJobs.length > 0 && counted.every((n) => typeof n === 'number' && Number.isFinite(n)) && Math.max(...counted) >= 1e6, counted.filter((n) => typeof n !== 'number'))
  const of = (name, type) => (events[scripts[name].id] || []).filter((e) => e.type === type)
  const view = (name, stage) => views[scripts[name].id][stage]
  check('gate FAIL: the result, then back to the bench for a second round, then a pass',
    same(of('gate-fail', 'gate-result').map((e) => [e.round, e.result]), [[1, 'FAIL'], [2, 'PASS']]) && same(of('gate-fail', 'new-round').map((e) => e.round), [1, 2]) && view('gate-fail', 'merged').round === 2)
  check('a blocking CHANGES sends the job back along the rework rail; round two passes',
    of('changes', 'verdict').some((e) => e.round === 1 && e.reviewer === 'code' && e.verdict === 'CHANGES' && !e.advisory) && walked('changes').filter((x) => x === 'build').length === 2
    && of('changes', 'verdict').filter((e) => e.round === 2).every((e) => e.verdict === 'PASS') && view('changes', 'merged').round === 2, of('changes', 'verdict'))
  check('an advisory CHANGES is marked advisory and the job goes on to approval in round one',
    of('advisory-changes', 'verdict').some((e) => e.reviewer === 'silent-failures' && e.verdict === 'CHANGES' && e.advisory) && view('advisory-changes', 'merged').round === 1)
  const high = view('high-risk', 'review')
  check('the high-risk job staffs all six lens stations, two of them on trial; it is rescoped nowhere, the rescoped job is',
    same([...high.reviewers].sort(), T.reviewers.map((x) => x.name).sort()) && same(high.advisory, ['silent-failures', 'db']) && high.risk === 'high' && same(high.surfaces, ['ui', 'security', 'db'])
    && !high.rescoped && view('rescoped', 'build').rescoped, [high.reviewers, high.advisory])
  check('needs-info: asked the author, then accepted', view('needs-info', 'needs-info').flag === 'asked author' && same(walked('needs-info').slice(0, 3), ['needs-info', 'intake', 'spec']))
  check('a reject is compact from the start', view('rejected', 'rejected').compact && view('rejected', 'rejected').flag === 'rejected')
  const [canister, both] = [view('files', 'handoff'), view('both', 'handoff')]
  check('a files job is a canister with its files counted, handed off then delivered; a both job is handed off then merged',
    canister.kind === 'files' && canister.filesCount === 2 && canister.flag === 'ready for handoff' && walked('files').slice(-2).join() === 'handoff,delivered'
    && both.kind === 'both' && both.filesCount === 1 && both.flag === 'ready for PR + handoff' && walked('both').slice(-2).join() === 'handoff,merged', [canister.filesCount, both.filesCount])
  check('a reopened ticket arrives as a return, and says so', of('reopened', 'arrive').length === 1 && of('reopened', 'arrive')[0].returning === true && view('reopened', 'build').reopen !== null && !of('clean', 'arrive')[0].returning)
  const split = view('split', 'build')
  check('a split issue carries a parcel per other repo, in that repo\'s color', split.splits === 2 && split.splitColors.length === 2 && split.splitColors.every((c) => T.repoColors.includes(c) && c !== split.repoColor), split.splitColors)
  check('an unknown stage is a problem to show, on the error plate', [...problems].some((x) => x.includes(scripts['unknown-stage'].id) && x.includes('teleporting')) && view('unknown-stage', 'teleporting').district === 'unknown')
  const escalated = view('escalated', 'needs-human')
  check('an escalation says why, in the board\'s words for the card', escalated.cause.kind === 'approver' && escalated.flag === 'your call' && escalated.hint[0].startsWith('merge PR #'), escalated.cause)
  const played = Object.fromEntries(['blocked', 'gate-exhausted', 'rounds-exhausted', 'escalated', 'merge-failed'].map((name) => [name, view(name, 'needs-human').cause]))
  check('the demo plays each of the five causes, read from the files the factory would write',
    same(Object.values(played).map((c) => c.kind), ['builder-blocked', 'gate-failed', 'rounds-exhausted', 'approver', 'merge-failed']) && played.blocked.keyNeeded && !played['merge-failed'].keyNeeded, played)
  check('a job that comes back from a person with feedback gets max_rounds more', view('blocked', 'needs-human').roundLimit === 3 && view('blocked', 'merged').round === 2 && view('blocked', 'merged').roundLimit === 4
    && view('merge-failed', 'merged').round === 2 && view('merge-failed', 'merged').roundLimit === 4, [view('blocked', 'merged').round, view('blocked', 'merged').roundLimit])
  check('each way out of the Alarm Bay: feedback, a reject, a person\'s merge',
    walked('blocked').join().includes('needs-human,build') && walked('merge-failed').join().includes('needs-human,build')
    && walked('gate-exhausted').slice(-2).join() === 'needs-human,rejected' && walked('rounds-exhausted').slice(-2).join() === 'needs-human,merged' && walked('escalated').slice(-2).join() === 'needs-human,merged')
  check('the last-round gate failure and the exhausted rounds use up every round first', view('gate-exhausted', 'needs-human').round === 3 && view('rounds-exhausted', 'needs-human').round === 3
    && same(of('gate-exhausted', 'gate-result').map((e) => e.result), ['FAIL', 'FAIL', 'FAIL']))
  const git = view('git-handoff', 'handoff')
  check('git mode: no PR, so the job waits on the calm pad for a person to open one and merge it',
    git.pr === null && git.flag === 'ready for PR' && git.hint[0] === 'open a PR from ' + git.branch + ' and merge it' && walked('git-handoff').slice(-2).join() === 'handoff,merged' && git.cause === null)
  const heldJob = view('spec-held', 'needs-decision')
  check('a spec held for a decision: no round yet and nothing escalated; sent back, held again, then approved and built in round one',
    heldJob.flag === 'decision needed' && heldJob.district === 'blueprint' && heldJob.round === 0 && !heldJob.live && heldJob.cause === null
    && same(walked('spec-held').slice(0, 5), ['spec', 'needs-decision', 'spec', 'needs-decision', 'build']) && walked('spec-held').filter((x) => x === 'needs-human').length === 0
    && same(of('spec-held', 'new-round').map((e) => e.round), [1]) && view('spec-held', 'merged').round === 1, walked('spec-held'))
  {
    const sc = scripts['spec-held'], files = (step) => D.build(0, sc.start + sc.begins[step] + 1).files
    const has = (step, name) => files(step).has('jobs/' + sc.id + '/' + name)
    check('the held spec is there to read while the job waits, and gone while the spec writer revises it',
      has(2, 'spec.md') && !has(3, 'spec.md') && has(4, 'spec.md') && !has(4, 'build.md') && !has(4, 'decision.md') && !has(4, 'round-1/checks.md'))
  }
  const shelfJob = view('parked', 'parked')
  check('a job parked mid-build: why and where it resumes, then the same round to the merge',
    shelfJob.flag === 'parked' && shelfJob.hint[0] === 'label removed; resumes from build' && shelfJob.district === 'receiving' && shelfJob.round === 1 && !shelfJob.live
    && same(of('parked', 'new-round').map((e) => e.round), [1]) && view('parked', 'merged').round === 1 && !walked('parked').includes('needs-human'), shelfJob)
  const records = demoJobs.filter((j) => j.stage === 'parked' || j.parked)
  check('every demo job.json at parked has a whole record, and no other has one', records.length > 0 && records.every((j) => j.stage === 'parked' && OW.data.LIVE.has(j.parked.stage)
    && ['ticket closed', 'label removed'].includes(j.parked.reason) && !Number.isNaN(Date.parse(j.parked.at))), records.map((j) => j.parked))
  // The debug panel's hold on the demo: a forced job reads like any other change.
  const held = D.build(0, 300)
  const some = held.folders.find((f) => JSON.parse(held.files.get('jobs/' + f + '/job.json')).stage === 'build') || held.folders[held.folders.length - 1]
  D.force(held, some, { stage: 'needs-human', cause: 'merge-failed' }, 300)
  const forcedJob = JSON.parse(held.files.get('jobs/' + some + '/job.json'))
  const early = D.build(0, 5), first = early.folders[0]
  D.force(early, first, { stage: 'needs-decision' }, 5)
  const parkedJob = JSON.parse(early.files.get('jobs/' + first + '/job.json'))
  check('a job forced to needs-decision is held before any round, with no escalation written',
    parkedJob.stage === 'needs-decision' && parkedJob.round === 0 && parkedJob.ended === null && !early.files.has('jobs/' + first + '/decision.md'), parkedJob)
  const toShelf = D.build(0, 5), backOff = D.build(0, scripts.parked.start + scripts.parked.begins[3] + 1)
  D.force(toShelf, first, { stage: 'parked' }, 5); D.force(backOff, scripts.parked.id, { stage: 'gate' }, 5)
  const [shelfForced, offShelf] = [toShelf.files.get('jobs/' + first + '/job.json'), backOff.files.get('jobs/' + scripts.parked.id + '/job.json')].map((x) => JSON.parse(x))
  check('a job forced to parked has a whole record, and one forced out of it has none', shelfForced.stage === 'parked' && OW.data.LIVE.has(shelfForced.parked.stage) && shelfForced.parked.reason === 'label removed'
    && !Number.isNaN(Date.parse(shelfForced.parked.at)) && shelfForced.round === 1 && offShelf.stage === 'gate' && !('parked' in offShelf), [shelfForced, offShelf])
  check('a forced job is in the stage it was forced to, for the cause it was given', forcedJob.stage === 'needs-human' && forcedJob.round >= 1
    && OW.data.escalationCause(held.files.get('jobs/' + some + '/decision.md'), null).kind === 'merge-failed' && OW.data.escalationCause(D.escalation('nonsense', 1), null).kind === 'unknown')
  const colors = new Set(Object.values(views).flatMap((v) => Object.values(v).map((x) => x.repoColor)))
  check('workspace mode: three repos, three of the board\'s colors', same([...colors].sort(), T.repoColors.slice(0, 3).sort()), [...colors])
  clock = 5000; r = await demo.poll()
  check('finished demo jobs age: compact, then hidden and counted', r.ok && r.snapshot.jobs.some((x) => x.compact) && r.snapshot.jobs.some((x) => x.done && !x.compact) && r.snapshot.hidden > 0)
  // The debug panel's other holds on the demo: a job added by hand, and config.json's concurrency.
  {
    const at = (name) => T.demo.scenarios.findIndex((sc) => sc.name === name)
    const plain = D.build(0, 300)
    const extra = { n: 1, scenario: at('rejected'), start: 298.5 }
    const withOne = D.build(0, 300, [extra])
    const mine = withOne.folders.filter((f) => !plain.folders.includes(f))
    check('an added job is one more folder, numbered apart from the scripted ones', mine.length === 1 && /^x01-/.test(mine[0]) && withOne.folders.length === plain.folders.length + 1, mine)
    check('and changes nothing about the scripted jobs', [...plain.files].every(([path, text]) => withOne.files.get(path) === text))
    const stageAt = (t) => { const b = D.build(0, t, [extra]); const j = b.files.get('jobs/' + mine[0] + '/job.json'); return j ? JSON.parse(j).stage : null }
    check('it arrives at once and walks the scenario it was given', stageAt(300) === 'intake' && stageAt(298.5 + 20) === 'rejected' && JSON.parse(withOne.files.get('jobs/' + mine[0] + '/job.json')).title.startsWith('Demo: '), [stageAt(300), stageAt(318.5)])
    check('and is tidied away like any other job', stageAt(298.5 + T.demo.keepSeconds + 1) === null && !D.build(0, 298.5 + T.demo.keepSeconds + 1, [extra]).folders.some((f) => f.startsWith('x')))
    const src = D.createSource({ seed: 0, freeze: 300 })
    const cfg = async () => JSON.parse(await src.text('config.json')).concurrency
    check('the demo starts with the concurrency its config has', src.concurrency() === T.demo.config.concurrency && await cfg() === T.demo.config.concurrency && src.extras() === 0)
    check('the concurrency can be raised and lowered, between 1 and a ceiling', src.concurrency(5) === 5 && await cfg() === 5 && src.concurrency(0) === 1 && await cfg() === 1
      && src.concurrency(99) === T.demo.maxConcurrency && src.concurrency() === T.demo.maxConcurrency && src.concurrency('many') === T.demo.maxConcurrency)
    src.concurrency(5)
    const st = OW.data.createStore({ now: src.now, isColor: () => false, source: src })
    let seen = await st.poll()
    let land = OW.state.place(seen.snapshot, null)
    check('the island keeps a bay for each: benches and turntables', seen.snapshot.config.concurrency === 5 && land.pads.filter((p) => p.station === 'build').length >= 5 && land.rings.length === 5, land.rings.length)
    check('adding a job names the scenario it will play; with none named, each in turn', src.add('files') === 'files' && src.add() === T.demo.scenarios[1].name && src.add('no-such-scenario') === T.demo.scenarios[2].name && src.extras() === 3)
    seen = await st.poll()
    check('the next poll sees them arrive, like any new job', same(seen.events.map((e) => [e.type, e.job.split('-')[0], e.stage]), [['arrive', 'x01', 'intake'], ['arrive', 'x02', 'intake'], ['arrive', 'x03', 'intake']]), seen.events)
    let full = 0; for (let i = 0; i < 60; i++) if (src.add() !== null) full++
    check('only so many can be added at once', src.extras() === T.demo.maxExtras && full === T.demo.maxExtras - 3 && src.add('clean') === null)
    src.step(T.demo.keepSeconds + 10); await src.list('jobs/')
    check('and they are forgotten once their folders are gone, so more can be added', src.extras() === 0 && src.add('clean') === 'clean')
  }

  clock = 500000; r = await demo.poll()
  const sizes = demo.cacheSizes()
  check('a long demo run stays small: old job folders go, and the caches with them', r.ok && built().folders.length <= 40 && sizes.rounds + sizes.decisions <= 80, [built().folders.length, sizes])

  // ---- Settings: the URL wins, then what was remembered, then the default ----------------
  {
  const PR = OW.prefs
  const url = (q) => new URLSearchParams(q)
  const box = (init) => { const m = new Map(Object.entries(init || {})); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => { m.set(k, String(v)) }, m } }
  const none = PR.storage(() => box())
  check('with nothing chosen: the overview, no sound, no hum, auto quality, the usual motion, no kiosk',
    same(PR.resolve(url(''), none), { kiosk: false, camera: 'overview', sound: false, hum: false, quality: 'auto', motion: 'auto', alerts: 'open' }), PR.resolve(url(''), none))
  const kept = box({ 'opalworks.camera': 'tour', 'opalworks.sound': 'on', 'opalworks.hum': 'on', 'opalworks.quality': 'low', 'opalworks.motion': 'less', 'opalworks.alerts': 'collapsed' })
  const mem = PR.storage(() => kept)
  check('what was chosen last time comes back', same(PR.resolve(url('demo=1'), mem), { kiosk: false, camera: 'tour', sound: true, hum: true, quality: 'low', motion: 'less', alerts: 'collapsed' }))
  check('the URL wins over it', same(PR.resolve(url('camera=follow&sound=0&quality=high'), mem), { kiosk: false, camera: 'follow', sound: false, hum: true, quality: 'high', motion: 'less', alerts: 'collapsed' })
    && PR.resolve(url(''), PR.storage(() => box({ 'opalworks.alerts': 'sideways' }))).alerts === 'open')
  check('?sound=1 turns sound on; a value that makes no sense is ignored',
    PR.resolve(url('sound=1'), none).sound === true && PR.resolve(url('sound'), none).sound === true && PR.resolve(url('camera=orbit&quality=ultra'), none).camera === 'overview' && PR.resolve(url('quality=ultra'), none).quality === 'auto')
  check('a kiosk starts in Tour whatever was remembered, unless its link names a camera',
    PR.resolve(url('kiosk=1'), PR.storage(() => box({ 'opalworks.camera': 'overview' }))).camera === 'tour' && PR.resolve(url('kiosk=1'), none).kiosk === true
    && PR.resolve(url('kiosk=1&camera=overview'), none).camera === 'overview' && PR.resolve(url('kiosk=0'), none).kiosk === false)
  check('a choice is remembered as the words that are read back', PR.remember(mem, 'sound', false) && PR.remember(mem, 'camera', 'follow') && kept.m.get('opalworks.sound') === 'off'
    && PR.resolve(url(''), mem).sound === false && PR.resolve(url(''), mem).camera === 'follow')
  const thrower = (how) => PR.storage(how === 'open' ? () => { throw new Error('SecurityError') } : () => ({ getItem() { throw new Error('denied') }, setItem() { throw new Error('QuotaExceededError') } }))
  let threw = null
  try { for (const how of ['open', 'use']) { const st = thrower(how); PR.resolve(url('kiosk=1'), st); if (PR.remember(st, 'camera', 'tour') !== false || st.get('camera') !== null) threw = 'pretended to work' } } catch (err) { threw = String(err) }
  check('a localStorage that throws, on opening it or on using it, breaks nothing and is not remembered', threw === null, threw)
  }

  // ---- What just happened, in plain words -----------------------------------------------
  {
  const N = OW.news
  const jobView = { num: '003', title: 'Add a subtract function', round: 2, flag: 'ready for PR', cause: { kind: 'rounds-exhausted', text: 'review rounds exhausted' } }
  check('the spec\'s own examples', N.words({ type: 'gate-result', job: '003-x', result: 'PASS' }, jobView) === '003 passed the gate'
    && N.words({ type: 'move', job: '003-x', from: 'review', to: 'needs-human' }, jobView) === '003 needs a human: review rounds exhausted')
  const everyMove = Object.entries(T.transitions).flatMap(([from, tos]) => [...tos, 'merged'].map((to) => N.words({ type: 'move', job: '003-x', from, to }, jobView)))
  check('a sentence for every move the factory makes, each starting with the job\'s number', everyMove.length > 20 && everyMove.every((x) => typeof x === 'string' && x.startsWith('003 ') || x.startsWith('003: ') || x.startsWith('003\'s ')) && !everyMove.some((x) => /undefined|null/.test(x)), everyMove)
  check('a spec held for a decision: waiting, approved, sent back or rejected, in plain words',
    N.words({ type: 'move', job: '003-x', from: 'spec', to: 'needs-decision' }, jobView) === '003 waits for your decision on its spec'
    && N.words({ type: 'move', job: '003-x', from: 'needs-decision', to: 'build' }, jobView) === '003\'s spec was approved: being built'
    && N.words({ type: 'move', job: '003-x', from: 'needs-decision', to: 'spec' }, jobView) === '003\'s spec was sent back for revision'
    && N.words({ type: 'move', job: '003-x', from: 'needs-decision', to: 'rejected' }, jobView) === '003 rejected'
    && N.words({ type: 'move', job: '003-x', from: 'intake', to: 'spec' }, jobView) === '003 accepted: on to the Drafting Table'
    && N.words({ type: 'move', job: '003-x', from: 'spec', to: 'build' }, jobView) === '003 is being built')
  const resumed = Object.fromEntries([...OW.data.LIVE].map((to) => [to, N.words({ type: 'move', job: '003-x', from: 'parked', to }, jobView)]))
  check('a parked job: why it was parked, and where it resumes, one sentence for each stage and none of them an approval or a new round',
    N.words({ type: 'move', job: '003-x', from: 'build', to: 'parked' }, { ...jobView, parked: { stage: 'build', reason: 'ticket closed' } }) === '003 is parked: ticket closed'
    && resumed.build === '003\'s ticket is back in the queue: it resumes at the bench' && Object.keys(resumed).length === 7 && new Set(Object.values(resumed)).size === 7
    && Object.values(resumed).every((x) => x.startsWith('003\'s ticket is back in the queue: it resumes ') && !/approved|round|accepted/.test(x)), resumed)
  check('rework says which round; feedback says so; a hand-off uses the card\'s flag',
    N.words({ type: 'move', job: '003-x', from: 'review', to: 'build' }, jobView) === '003 sent back for changes: round 2' && N.words({ type: 'move', job: '003-x', from: 'gate', to: 'build' }, jobView) === '003 goes back to the bench: round 2'
    && N.words({ type: 'move', job: '003-x', from: 'needs-human', to: 'build' }, jobView) === '003 is back at work, with feedback' && N.words({ type: 'move', job: '003-x', from: 'merging', to: 'handoff' }, jobView) === '003 is ready for PR')
  check('an arrival, a return, a verdict (advisory or not), a failed gate',
    N.words({ type: 'arrive', job: '003-x', stage: 'intake', returning: false }, jobView) === '003 arrived: Add a subtract function' && N.words({ type: 'arrive', job: '003-x', stage: 'intake', returning: true }, jobView) === '003 came back: a reopened ticket'
    && N.words({ type: 'verdict', job: '003-x', reviewer: 'security', verdict: 'CHANGES', advisory: false }, jobView) === '003: the security reviewer wants changes'
    && N.words({ type: 'verdict', job: '003-x', reviewer: 'db', verdict: 'PASS', advisory: true }, jobView) === '003: the db reviewer passed it (advisory)' && N.words({ type: 'gate-result', job: '003-x', result: 'FAIL' }, jobView) === '003 failed the gate')
  check('a stage the page doesn\'t know is said, not hidden; a long title is cut; a job with no view still has its number',
    N.words({ type: 'move', job: '003-x', from: 'build', to: 'teleporting' }, jobView).includes('teleporting') && N.words({ type: 'arrive', job: '004-y', stage: 'intake' }, { num: '004', title: 'x'.repeat(200) }).length < 80
    && N.words({ type: 'gate-result', job: '009-z', result: 'PASS' }, undefined) === '009 passed the gate')
  check('what needs no saying is not said: a cost, a new round, a decision the move tells of, a quiet leave',
    ['coin', 'new-round', 'decision', 'leave'].every((type) => N.words({ type, job: '003-x' }, jobView) === null))
  check('only a job that needs a human is urgent', N.urgent({ type: 'move', to: 'needs-human' }) && !N.urgent({ type: 'move', to: 'handoff' }) && !N.urgent({ type: 'gate-result', result: 'FAIL' }))
  check('nor is a parked job', !N.urgent({ type: 'move', from: 'build', to: 'parked' }) && N.summary({ jobs: [{ num: '004', stage: 'parked', flag: 'parked', cause: null }], running: 0 }) === 'Opal Works: 1 job on the island, 0 running')
  check('a spec held for a decision is not urgent, and the first look doesn\'t count it as needing a human', !N.urgent({ type: 'move', from: 'spec', to: 'needs-decision' })
    && N.summary({ jobs: [{ num: '004', stage: 'needs-decision', flag: 'decision needed', cause: null }], running: 0 }) === 'Opal Works: 1 job on the island, 0 running')
  io = folder({ 'config.json': '{}' }); put(io, '001-s', 'build', { round: 1 }); put(io, '002-s', 'needs-human', { round: 3 })
  io.files['jobs/002-s/decision.md'] = 'ESCALATE\n\n## Why\nReview rounds exhausted. Outstanding\n'
  r = await io.store.poll()
  check('a first look says how much is on the island and who waits for a person', N.summary(r.snapshot) === 'Opal Works: 2 jobs on the island, 1 running. 002 needs a human: review rounds exhausted', N.summary(r.snapshot))
  check('an empty island says so', N.summary({ jobs: [], running: 0 }) === 'Opal Works: no jobs on the island')

  // The announcer, on a clock a test can turn: one sentence every three seconds, never more.
  const speaker = () => {
    const said = [], timers = []; let t = 0
    const a = N.createAnnouncer({ say: (x) => said.push([t, x]), now: () => t, later: (fn, ms) => timers.push([t + ms, fn]) })
    const run = (until) => { for (;;) { timers.sort((x, y) => x[0] - y[0]); if (!timers.length || timers[0][0] > until) break; const [at, fn] = timers.shift(); t = at; fn() } t = until }
    return { a, said, run, at: (ms) => { t = ms } }
  }
  let sp = speaker()
  for (let i = 0; i < 5; i++) sp.a.push('e' + i)
  sp.run(60000)
  const paced = sp.said.slice(1).map((x, i) => x[0] - sp.said[i][0])
  check('the announcer says the first thing at once and the rest three seconds apart, in order', same(sp.said.map((x) => x[1]), ['e0', 'e1', 'e2', 'e3', 'e4']) && sp.said[0][0] === 0 && paced.every((g) => g === T.hud.announceGapMs) && T.hud.announceGapMs >= 3000, sp.said)
  sp.at(100000); sp.a.push('late')
  check('after a quiet spell it speaks at once again', same(sp.said[sp.said.length - 1], [100000, 'late']))
  sp = speaker()
  sp.a.push('first')
  for (let i = 0; i < 20; i++) sp.a.push('e' + i)
  sp.a.push('003 needs a human', { urgent: true }); sp.a.push('004 needs a human', { urgent: true })
  check('it never holds more than a few sentences', sp.a.size().waiting === T.hud.announceMax && sp.a.size().dropped === 16, sp.a.size())
  sp.run(600000)
  const heard = sp.said.map((x) => x[1])
  check('a job that needs a human is said next, ahead of what was waiting, and is never the one given up', same(heard.slice(0, 3), ['first', '003 needs a human', '004 needs a human']), heard)
  check('what was given up is counted, and said with the last', heard.length === 1 + T.hud.announceMax && heard[heard.length - 1] === 'e19. And 16 more changes' && sp.a.size().waiting === 0 && sp.a.size().dropped === 0, heard)
  check('and still three seconds apart, however many came at once', sp.said.slice(1).every((x, i) => x[0] - sp.said[i][0] >= 3000))
  const tk = N.createTicker()
  for (let i = 0; i < 9; i++) tk.add('line ' + i, { urgent: i === 8, at: '09:0' + i })
  check('the ticker keeps the last few, newest last', same(tk.list().map((l) => l.text), ['line 6', 'line 7', 'line 8']) && tk.list()[2].urgent && tk.list().length === T.hud.tickerLines)
  }

  // ---- Quality: what is given up when frames are short, and when it comes back -----------
  {
  const QL = OW.quality, QT = T.quality
  const drive = (g, fpsAt, seconds, from = 0) => { const seen = []; for (let i = 1; i <= seconds; i++) seen.push(g.sample(fpsAt(i), from + i * 1000)); return seen }
  let gov = QL.createGovernor()
  check('frames that come on time change nothing', drive(gov, () => 60, 120).every((l) => l === 0) && gov.state().name === QT.levels[0].name)
  let steps = drive(gov, () => 40, 60, 120000)
  const order = steps.filter((l, i) => i === 0 || l !== steps[i - 1])
  check('slow frames step down one level at a time, in the tables\' order, to the last', same(order, QT.levels.map((_, i) => i)) && gov.state().level === QT.levels.length - 1, order)
  const firstStep = steps.indexOf(1) + 1
  check('but not for one slow second: it waits to see whether it passes', firstStep * 1000 >= QT.downAfterMs && drive(QL.createGovernor(), (i) => (i % 3 ? 60 : 40), 60).every((l) => l === 0), firstStep)
  check('under 30 frames a second it does not wait', drive(QL.createGovernor(), () => 20, 1)[0] === 1)
  steps = drive(gov, () => 60, 400, 200000)
  const up = steps.map((l, i) => (i && l !== steps[i - 1] ? i : -1)).filter((i) => i >= 0)
  check('frames that come easily again bring it back, a level at a time, after a good while each', gov.state().level === 0 && up.length === QT.levels.length - 1
    && up.slice(1).every((at, i) => (at - up[i]) * 1000 >= QT.upAfterMs) && steps.every((l, i) => !i || steps[i - 1] - l <= 1), up)
  gov = QL.createGovernor(); drive(gov, () => 40, 6)
  const before = gov.state().upAfterMs
  drive(gov, () => 60, 40, 6000); drive(gov, () => 40, 6, 46000)
  check('a step up that did not hold is waited for twice as long the next time', gov.state().upAfterMs === before * 2 && gov.state().upAfterMs <= QT.upAfterMaxMs, gov.state())
  // A smaller canvas that costs more than it saves (no graphics card): undone, and not tried again.
  gov = QL.createGovernor()
  const firstSmaller = QT.levels.findIndex((l) => l.scale < 1)
  steps = drive(gov, () => (gov.state().level >= firstSmaller ? 30 : 42), 120)
  check('a step that made things worse is undone and not tried again', Math.max(...steps) === firstSmaller && gov.state().level === firstSmaller - 1 && gov.state().cap === firstSmaller - 1
    && steps.slice(-30).every((l) => l === firstSmaller - 1), [Math.max(...steps), gov.state()])
  gov = QL.createGovernor(); gov.calibrate(Array.from({ length: 30 }, (_, i) => 33.3 + (i % 5 === 0 ? 20 : 0)))
  check('a screen that shows 30 frames a second is not held to 60', gov.state().refresh === 30 && gov.state().target === 30 && drive(gov, () => 30, 60).every((l) => l === 0), gov.state())
  check('the screen\'s rate is read from frames that did no work, whatever the odd long one says',
    QL.refreshOf(Array.from({ length: 30 }, (_, i) => (i % 4 ? 16.7 : 50))) === 60 && QL.refreshOf(Array(30).fill(6.94)) === 144 && QL.refreshOf([]) === 60 && QL.createGovernor().state().target === 60)
  const fixed = (mode) => { const g = QL.createGovernor({ mode }); return [...new Set(drive(g, (i) => (i % 2 ? 5 : 60), 60))] }
  check('?quality=high always draws everything; ?quality=low always the plain version', same(fixed('high'), [0]) && same(fixed('low'), [QT.low]) && QL.createGovernor({ mode: 'nonsense' }).state().mode === 'auto')
  gov = QL.createGovernor(); drive(gov, () => 40, 2); gov.rest(2000)
  check('frames that stopped (a hidden tab) are not held against it', drive(gov, () => 40, 2, 2000).every((l) => l === 0))
  }

  // ---- Sound, on a stand-in for the browser's AudioContext ---------------------------------
  {
  const AU = OW.audio, SD = T.sound
  function fakeContext() {
    const ctx = { currentTime: 0, state: 'suspended', sampleRate: 48000, destination: {}, nodes: [], gains: [], resumed: 0, suspended: 0 }
    const param = (value = 0) => ({ value, events: [], setValueAtTime(v, t) { this.events.push(['set', v, t]) }, linearRampToValueAtTime(v, t) { this.events.push(['line', v, t]) },
      exponentialRampToValueAtTime(v, t) { this.events.push(['exp', v, t]) }, cancelScheduledValues(t) { this.events.push(['cancel', t]) } })
    const source = (kind) => { const n = { kind, type: null, frequency: param(), detune: param(), started: null, stopped: [], connect() {}, start(t) { this.started = t }, stop(t) { this.stopped.push(t) } }; ctx.nodes.push(n); return n }
    ctx.createGain = () => { const g = { gain: param(1), connect() {} }; ctx.gains.push(g); return g }
    ctx.createOscillator = () => source('osc')
    ctx.createBufferSource = () => source('noise')
    ctx.createBiquadFilter = () => ({ type: null, frequency: param(), connect() {} })
    ctx.createBuffer = (ch, n) => ({ getChannelData: () => new Float32Array(n) })
    ctx.resume = async () => { ctx.resumed++; ctx.state = 'running' }
    ctx.suspend = async () => { ctx.suspended++; ctx.state = 'suspended' }
    return ctx
  }
  const rig = (opts) => { const made = []; const a = AU.create({ make: () => { const c = fakeContext(); made.push(c); return c }, warn: () => {}, ...opts }); return { a, made } }
  let { a: au, made } = rig()
  check('sound is off until someone turns it on: nothing plays, and no AudioContext is made',
    !au.state().enabled && au.play('stamp') === false && au.siren() === false && au.unlock() === false && made.length === 0)
  au.set(true); au.hum(true)
  check('turned on by a link or a remembered choice it still makes none, and plays nothing, before a click or a key',
    au.state().enabled && !au.state().unlocked && made.length === 0 && au.play('stamp') === false && au.siren() === false && made.length === 0)
  check('the first click or key unlocks it, once', au.unlock() === true && au.unlock() === true && made.length === 1 && made[0].resumed >= 1 && au.state().unlocked)
  let cx = made[0]
  check('the hum starts only then, and no louder than the tables say', au.state().humming && Math.max(...cx.gains.flatMap((g) => g.gain.events.map((e) => (e[0] === 'line' ? e[1] : 0)))) <= SD.hum.gain + 1e-9)
  au.hum(false)
  check('and stops when it is not wanted', !au.state().humming)
  const count = () => cx.nodes.length
  let n0 = count()
  check('a sound plays its notes and every one of them is stopped', au.play('jingle') === true && count() - n0 === 6
    && cx.nodes.slice(n0).every((n) => n.started !== null && n.stopped.length === 1 && n.stopped[0] - n.started <= 0.7) && au.state().sounding === 1)
  check('the same sound again within a moment is not played twice', au.play('jingle') === false && au.play('nonsense') === false)
  cx.currentTime = 5; n0 = count()
  const most = SD.maxVoices
  let played = 0; for (let i = 0; i < 30; i++) if (au.play('chime', { delayMs: i * 200 })) played++
  check('never more than a few sounds at once', played === most && au.state().sounding === most, played)
  cx.currentTime = 60
  check('and room again once they have ended', au.state().sounding === 0 && au.play('stamp') === true)
  // The siren.
  cx.currentTime = 100; n0 = count(); const g0 = cx.gains.length
  check('the siren starts when asked, after the accident', au.siren({ delayMs: T.alarm.sirenDelayMs }) === true && au.state().siren)
  const sirenNodes = cx.nodes.slice(n0), sirenGain = cx.gains[g0].gain.events
  const starts = sirenNodes.map((n) => n.started), ends = sirenNodes.map((n) => n.stopped[0])
  check('it is two voices and a slow sweep, eased in and out, never louder than the tables say',
    sirenNodes.length === 3 && Math.max(...sirenGain.filter((e) => e[0] !== 'cancel').map((e) => e[1])) === SD.siren.gain && sirenGain[0][1] < 0.001 && sirenGain[sirenGain.length - 1][1] < 0.001, sirenGain)
  check('and over six seconds after it starts, at the very most', starts.every((t) => Math.abs(t - 100 - T.alarm.sirenDelayMs / 1000) < 1e-9) && Math.max(...ends) - Math.min(...starts) <= 6.1
    && Math.max(...ends) - Math.min(...starts) >= T.alarm.sirenMs / 1000 && AU.SIREN_MAX_MS === 6000, [starts, ends])
  check('one siren at a time', au.siren() === false && au.siren({ short: true }) === false)
  cx.currentTime = 103; au.quiet()
  check('it can be cut short: the job was resolved, or the tab came back', !au.state().siren && sirenNodes.every((n) => Math.min(...n.stopped) <= 103.2))
  cx.currentTime = 200; n0 = count()
  check('an alarm that was already on gets the short one: under two seconds', au.siren({ short: true }) === true && Math.max(...cx.nodes.slice(n0).map((n) => n.stopped[0])) - 200 <= 2.05)
  // Out of sight, and switched off.
  au.hum(true); au.pause(true)
  check('a hidden tab is silent: the siren and the hum stop, nothing plays, nothing queues', !au.state().siren && !au.state().humming && au.play('stamp') === false && au.siren() === false && cx.suspended === 1)
  au.pause(false); await null; await null
  check('and the hum is back when the tab is', au.state().humming && cx.state === 'running')
  cx.currentTime = 300; au.siren(); au.set(false)
  check('switched off, everything stops at once and stays stopped', !au.state().siren && !au.state().humming && au.play('stamp') === false && made.length === 1)
  // A context the browser hasn't started yet (no click it accepts): nothing is scheduled to burst out later.
  ;({ a: au, made } = rig({ make: () => { const c = fakeContext(); c.resume = () => new Promise(() => {}); made.push(c); return c } }))
  au.set(true); au.hum(true)
  let ready = 0
  check('on a context that has not started, nothing is scheduled and nothing piles up',
    au.unlock(() => { ready++ }) === true && au.play('stamp') === false && au.siren() === false && !au.state().humming && !au.state().running && made[0].nodes.length === 0 && ready === 0)
  ;({ a: au, made } = rig())
  au.set(true)
  au.unlock(() => { ready++ }); await null; await null
  check('once it is running, the caller is told, and can make the first sound', ready === 1 && au.state().running && au.play('chime') === true)
  ;({ a: au, made } = rig({ make: () => { throw new Error('NotSupportedError') } }))
  au.set(true)
  check('a browser that refuses to make sound is survived, and says it has none', au.unlock() === false && au.play('stamp') === false && au.state().available === false)
  check('a browser with no WebAudio at all too', AU.create({}).state().available === false && (() => { const x = AU.create({}); x.set(true); return x.unlock() === false && x.play('stamp') === false })())
  check('every sound\'s length is its last note\'s end', AU.length(SD.sounds.jingle) === 1330 && Object.values(SD.sounds).every((v) => AU.length(v) > 0 && AU.length(v) <= 1500))
  }
})().catch((err) => { console.log('FAIL the logic checks ran to the end  [' + JSON.stringify(String(err && err.stack || err)) + ']') })
"""

node = shutil.which("node")
if node:
    r = subprocess.run([node, "-", str(WORLD)], input=LOGIC, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=BASE_ENV, timeout=120)
    lines = [l for l in r.stdout.splitlines() if l.startswith(("PASS ", "FAIL "))]
    for line in lines:
        name, _, detail = line[5:].partition("  [")
        check(name, line.startswith("PASS "), detail.rstrip("]"))
    check("the logic checks ran", r.returncode == 0 and len(lines) > 140, (r.stdout + r.stderr)[-2000:])
else:
    print("SKIP the page's logic checks (data, world state, crew, motion, demo, settings, words, quality, sound): no node on PATH")

check.finish()
