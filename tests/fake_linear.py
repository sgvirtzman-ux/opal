"""Minimal fake of the Linear GraphQL API that factory/lib/tracker.py uses.

It never parses GraphQL: the adapter names every operation (`query FactoryIssue`,
`mutation FactoryCommentCreate`, ...) and this fake dispatches on
`operationName`, reading only `variables`. An unknown operation is a GraphQL
error, so a misspelt name fails loudly. Pages are deliberately small (comments
3, history 2, labels 4, issues 3) so the adapter's paging is exercised.

Every query is scored the way Linear documents its complexity (see
complexity()), and one over Linear's per-query limit is refused with Linear's
"Query too complex" error, so a query that would fail on Linear fails here.

The signed upload URL that `fileUpload` returns points back at this server
(`PUT /upload/<token>`), which checks what Linear's storage would: the exact
headers it handed out, the exact size, and no Authorization header.
"""
import json, re, threading, uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from fake_jira import broken_answer

KEY = "lin_api_test"  # the test LINEAR_API_KEY; Linear's personal keys go in Authorization as-is
ME = {"id": "usr-operator", "name": "bot", "displayName": "Factory Bot", "email": "bot@example.com"}
CREATOR = {"id": "usr-creator", "name": "jane", "displayName": "Jane Creator", "email": "jane@example.com"}
STRANGER = {"id": "usr-stranger", "name": "rando", "displayName": "Random Person", "email": "rando@example.com"}
TEAMMATE = {"id": "usr-teammate", "name": "dee", "displayName": "Dee Bea", "email": "Dee.Bea@Example.com"}
TEAM = {"id": "team-eng", "key": "ENG", "name": "Engineering"}
# A Linear team's workflow: any state can move to any other.
STATES = [("Triage", "triage"), ("Backlog", "backlog"), ("Todo", "unstarted"), ("In Progress", "started"),
          ("In Review", "started"), ("Reopened", "unstarted"), ("On Hold", "backlog"), ("Done", "completed"),
          ("Canceled", "canceled")]
STATE_ID = {name: f"st-{n}" for n, (name, _) in enumerate(STATES)}
STATE_NAME = {v: k for k, v in STATE_ID.items()}
STATE_TYPE = dict(STATES)
DEFAULT_LABELS = ["factory", "factory:needs-info", "factory:needs-human", "factory:ready-for-pr",
                  "factory:ready-to-run", "factory:needs-decision"]
UPLOAD_HEADER = ("x-goog-content-length-range", "0,10485760")  # a header Linear's signed URL demands
LOG = []
STATE = {}


# Linear's documented complexity rule: a scalar field costs 0.1, an object 1,
# and a connection multiplies what's inside it by its page size (`first`, or
# 50 when the query gives none). A query over MAX_COMPLEXITY is refused.
CONNECTIONS = {"teams", "states", "issueLabels", "labels", "comments", "history", "issues", "children"}
MAX_COMPLEXITY = 10000
DEFAULT_PAGE = 50


def complexity(query):
    """The query's complexity points by Linear's rule. Knows only what the
    factory's queries use: fields, arguments (skipped, but for `first: N`) and
    nested selections; no fragments or aliases."""
    body = query[query.index("{"):]
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|\$[A-Za-z_][A-Za-z0-9_]*|-?\d+|[{}():,!\[\]]|\"(?:[^\"\\]|\\.)*\"", body)
    pos = 0

    def args():
        nonlocal pos
        first, depth = None, 0
        while True:
            t = tokens[pos]
            if t == "(":
                depth += 1
            elif t == ")":
                depth -= 1
                if depth == 0:
                    pos += 1
                    return first
            elif depth == 1 and t == "first" and tokens[pos + 1] == ":" and tokens[pos + 2].lstrip("-").isdigit():
                first = int(tokens[pos + 2])
            pos += 1

    def selection():
        nonlocal pos
        assert tokens[pos] == "{"
        pos += 1
        cost = 0.0
        while tokens[pos] != "}":
            name = tokens[pos]
            pos += 1
            first = args() if pos < len(tokens) and tokens[pos] == "(" else None
            if pos < len(tokens) and tokens[pos] == "{":
                inner = 1 + selection()
                if name in CONNECTIONS:
                    inner *= first if first is not None else DEFAULT_PAGE
                cost += inner
            else:
                cost += 0.1
        pos += 1
        return cost

    return selection()


def stamp():
    """Now, the way Linear writes it: 2026-12-13T01:02:03.456Z."""
    t = datetime.now(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def reset():
    STATE.clear()
    STATE.update({
        "issues": {}, "next": 1, "relations": [], "uploads": {}, "attachments": [],
        "labels": {f"lbl-{n}": name for n, name in enumerate(DEFAULT_LABELS)},
        "workspace_labels": {"lbl-ws-bug": "Bug"},
        "faults": [],      # [{"op": name, "skip": n}]: fail that operation once, after n matching calls;
                           # with "always": True, every time until it's removed; with "id", only for that issue;
                           # "answer": see fake_jira.broken_answer
        "unlisted": [],    # identifiers the queue leaves out, as the factory's 200-issue limit would
        "rate_limit": 0,   # answer the next n calls with HTTP 429 + RATELIMITED
        "upload_fail": 0,  # answer the next n uploads with HTTP 403
        "create_status": "Backlog",
        "complexity": {},  # operation name → the highest complexity it was sent with
    })


def label_id(name):
    for lid, n in {**STATE["labels"], **STATE["workspace_labels"]}.items():
        if n == name:
            return lid
    raise KeyError(name)


def add_issue(key, title, labels=("factory",), status="Todo", description="", creator=CREATOR, parent=None,
              comments=()):
    """Put an issue in the fake (as a person filed it). Returns its record."""
    I = STATE["issues"]
    I[key] = {"id": str(uuid.uuid4()), "title": title, "description": description, "labels": list(labels),
              "state": status, "creator": creator, "parent": parent, "comments": [], "history": []}
    for c in comments:
        comment(key, *c)
    return I[key]


def comment(key, user, body, created=None, bot=None):
    """A person (or, with user None, an integration `bot`) comments."""
    STATE["issues"][key]["comments"].append({"createdAt": created or stamp(), "body": body, "user": user,
                                             "botActor": {"name": bot} if bot else None})


def move(key, status, who=None):
    """A person moves an issue (QA reopening it, say): state and history, as Linear records them."""
    issue = STATE["issues"][key]
    issue["history"].append({"createdAt": stamp(), "actor": who or ME,
                             "fromState": {"name": issue["state"]}, "toState": {"name": status}})
    issue["state"] = status


def find(id_or_key):
    """An issue by identifier or by UUID, as Linear's `issue(id:)` accepts either."""
    I = STATE["issues"]
    if id_or_key in I:
        return id_or_key, I[id_or_key]
    for k, v in I.items():
        if v["id"] == id_or_key:
            return k, v
    return None, None


def compare(value, cmp):
    for op, want in cmp.items():
        ok = {"eq": lambda: value == want, "neq": lambda: value != want,
              "in": lambda: value in want, "nin": lambda: value not in want}.get(op)
        assert ok, f"comparator {op} not supported by the fake"
        if not ok():
            return False
    return True


def matches(key, issue, f):
    """The subset of Linear's IssueFilter the factory's queue uses."""
    for field, cond in f.items():
        if field == "or":
            if not any(matches(key, issue, sub) for sub in cond):
                return False
        elif field == "and":
            if not all(matches(key, issue, sub) for sub in cond):
                return False
        elif field == "team":
            if not compare(key.split("-")[0], cond["key"]):
                return False
        elif field == "labels":
            assert set(cond) == {"some"} and set(cond["some"]) == {"name"}, f"labels filter {cond}"
            if not any(compare(l, cond["some"]["name"]) for l in issue["labels"]):
                return False
        elif field == "state":
            for part, cmp in cond.items():
                assert part in {"name", "type"}, f"state filter {part}"
                value = issue["state"] if part == "name" else STATE_TYPE[issue["state"]]
                if not compare(value, cmp):
                    return False
        elif field == "parent":
            assert set(cond) == {"null"}, f"parent filter {cond}"
            if (issue["parent"] is None) != cond["null"]:
                return False
        else:
            raise AssertionError(f"issue filter field {field} not supported by the fake")
    return True


def page(items, after, size):
    start = int(after) if after else 0
    chunk = items[start:start + size]
    more = start + size < len(items)
    return chunk, {"hasNextPage": more, "endCursor": str(start + size) if more else None}


def issue_node(key, issue, after=None):
    comments, info = page(issue["comments"], after, 3)
    return {
        "id": issue["id"], "identifier": key, "title": issue["title"], "description": issue["description"],
        "url": f"https://linear.app/acme/issue/{key}/x",
        "creator": issue["creator"], "labels": {"nodes": [{"id": label_id(l), "name": l} for l in issue["labels"]]},
        "state": {"name": issue["state"], "type": STATE_TYPE[issue["state"]]},
        "parent": {"identifier": issue["parent"]} if issue["parent"] else None,
        "comments": {"nodes": comments, "pageInfo": info},
    }


class GqlError(Exception):
    pass


def handle(op, v, port):
    I = STATE["issues"]

    def issue_or_fail(i):
        k, issue = find(i)
        if issue is None:
            raise GqlError("Entity not found: Issue")
        return k, issue

    if op == "FactoryViewer":
        return {"viewer": ME}
    if op == "FactoryTeam":
        if v["key"] != TEAM["key"]:
            return {"teams": {"nodes": []}}
        return {"teams": {"nodes": [dict(TEAM, states={"nodes": [
            {"id": STATE_ID[n], "name": n, "type": t} for n, t in STATES]})]}}
    if op == "FactoryLabels":
        assert v["teamId"] == TEAM["id"], v
        nodes = [{"id": k, "name": n} for k, n in {**STATE["labels"], **STATE["workspace_labels"]}.items()]
        chunk, info = page(nodes, v.get("after"), 4)
        return {"issueLabels": {"nodes": chunk, "pageInfo": info}}
    if op == "FactoryIssue":
        k, issue = find(v["id"])
        return {"issue": issue_node(k, issue, v.get("after")) if issue else None}
    if op in {"FactoryIssueId", "FactoryIssueState", "FactoryIssueLabels"}:
        k, issue = find(v["id"])
        return {"issue": issue_node(k, issue) if issue else None}
    if op == "FactoryIssueHistory":
        k, issue = issue_or_fail(v["id"])
        chunk, info = page(issue["history"], v.get("after"), 2)
        return {"issue": {"history": {"nodes": chunk, "pageInfo": info}}}
    if op == "FactoryQueue":
        keys = [k for k, i in I.items() if matches(k, i, v["filter"]) and k not in STATE["unlisted"]]
        chunk, info = page(keys, v.get("after"), 3)
        return {"issues": {"nodes": [{"identifier": k, "title": I[k]["title"], "state": {"name": I[k]["state"]}}
                                     for k in chunk], "pageInfo": info}}
    if op == "FactoryCommentCreate":
        k, issue = find(v["input"]["issueId"])
        if issue is None or v["input"]["issueId"] != issue["id"]:
            raise GqlError("issueId must be the issue's UUID")
        comment(k, ME, v["input"]["body"])
        return {"commentCreate": {"success": True}}
    if op in {"FactoryIssueAddLabel", "FactoryIssueRemoveLabel"}:
        k, issue = issue_or_fail(v["id"])
        labels = {**STATE["labels"], **STATE["workspace_labels"]}
        if v["labelId"] not in labels:
            raise GqlError("Entity not found: IssueLabel")
        name = labels[v["labelId"]]
        if op == "FactoryIssueAddLabel" and name not in issue["labels"]:
            issue["labels"].append(name)
        if op == "FactoryIssueRemoveLabel":
            if name not in issue["labels"]:
                raise GqlError("label is not on the issue")
            issue["labels"].remove(name)
        return {"issueAddLabel" if op == "FactoryIssueAddLabel" else "issueRemoveLabel": {"success": True}}
    if op == "FactoryIssueCreate":
        f = v["input"]
        if f["teamId"] != TEAM["id"]:
            raise GqlError("team not found")
        labels = {**STATE["labels"], **STATE["workspace_labels"]}
        if any(l not in labels for l in f.get("labelIds", [])):
            raise GqlError("Entity not found: IssueLabel")
        parent = None
        if f.get("parentId"):
            parent, p = find(f["parentId"])
            if p is None or f["parentId"] != p["id"]:
                raise GqlError("parentId must be an issue's UUID")
        status = STATE_NAME[f["stateId"]] if f.get("stateId") else STATE["create_status"]
        key = f"{TEAM['key']}-{100 + STATE['next']}"
        STATE["next"] += 1
        add_issue(key, f["title"], [labels[l] for l in f.get("labelIds", [])], status, f.get("description", ""),
                  ME, parent)
        return {"issueCreate": {"success": True, "issue": {"id": I[key]["id"], "identifier": key,
                                                           "url": f"https://linear.app/acme/issue/{key}/x"}}}
    if op == "FactoryIssueUpdate":
        k, issue = issue_or_fail(v["id"])
        assert set(v["input"]) == {"stateId"}, v["input"]
        if v["input"]["stateId"] not in STATE_NAME:
            raise GqlError("Entity not found: WorkflowState")
        move(k, STATE_NAME[v["input"]["stateId"]])
        return {"issueUpdate": {"success": True}}
    if op == "FactoryIssueRelationCreate":
        a, ia = find(v["input"]["issueId"])
        b, ib = find(v["input"]["relatedIssueId"])
        if not (ia and ib) or v["input"]["type"] not in {"related", "blocks", "duplicate", "similar"}:
            raise GqlError("bad relation")
        STATE["relations"].append((a, b, v["input"]["type"]))
        return {"issueRelationCreate": {"success": True}}
    if op == "FactoryFileUpload":
        tok = uuid.uuid4().hex
        STATE["uploads"][tok] = {"filename": v["filename"], "size": v["size"], "contentType": v["contentType"],
                                 "metaData": v.get("metaData"), "data": None}
        return {"fileUpload": {"success": True, "uploadFile": {
            "uploadUrl": f"http://127.0.0.1:{port}/upload/{tok}",
            "assetUrl": f"https://uploads.linear.app/acme/{tok}/{v['filename']}",
            "contentType": v["contentType"], "headers": [{"key": UPLOAD_HEADER[0], "value": UPLOAD_HEADER[1]}]}}}
    if op == "FactoryAttachmentCreate":
        f = v["input"]
        k, issue = find(f["issueId"])
        tok = f["url"].split("/")[-2] if f["url"].startswith("https://uploads.linear.app/") else None
        if issue is None or tok not in STATE["uploads"] or STATE["uploads"][tok]["data"] is None:
            raise GqlError("attachment for an upload that never arrived")
        STATE["attachments"].append({"issue": k, "title": f["title"], "subtitle": f.get("subtitle"),
                                     "data": STATE["uploads"][tok]["data"]})
        return {"attachmentCreate": {"success": True}}
    raise GqlError(f"Unknown operation {op}")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, headers=()):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, val in headers:
            self.send_header(k, val)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_PUT(self):
        u = urlparse(self.path)
        tok = u.path.rsplit("/", 1)[-1]
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        up = STATE["uploads"].get(tok)
        LOG.append(("PUT", u.path, {"auth": self.headers.get("Authorization"), "size": len(raw)}))
        if STATE["upload_fail"]:
            STATE["upload_fail"] -= 1
            return self.send(403, {"error": "SignatureDoesNotMatch"})
        if (not up or self.headers.get("Authorization") is not None or len(raw) != up["size"]
                or self.headers.get("Content-Type") != up["contentType"]
                or self.headers.get(UPLOAD_HEADER[0]) != UPLOAD_HEADER[1]):
            return self.send(403, {"error": "SignatureDoesNotMatch"})
        up["data"] = raw
        return self.send(200, {})

    def do_POST(self):
        if urlparse(self.path).path != "/graphql":
            return self.send(404, {"error": "not found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        op, v, query = body.get("operationName"), body.get("variables") or {}, body.get("query") or ""
        LOG.append(("POST", op, v))
        if self.headers.get("Authorization") != KEY:
            return self.send(400, {"errors": [{"message": "Authentication required, not authenticated",
                                               "extensions": {"code": "AUTHENTICATION_ERROR"}}]})
        if STATE["rate_limit"]:
            STATE["rate_limit"] -= 1
            return self.send(429, {"errors": [{"message": "Rate limit exceeded",
                                               "extensions": {"code": "RATELIMITED"}}]}, [("Retry-After", "0")])
        if not op or f" {op}" not in query.split("{", 1)[0] + " ":
            return self.send(200, {"errors": [{"message": f"operationName {op!r} isn't the query's name"}]})
        cost = complexity(query)
        STATE["complexity"][op] = max(cost, STATE["complexity"].get(op, 0))
        if cost > MAX_COMPLEXITY:
            return self.send(400, {"errors": [{"message": "Query too complex",
                                               "extensions": {"code": "INPUT_ERROR", "complexity": cost}}]})
        for f in STATE["faults"]:
            if f["op"] == op and f.get("id", v.get("id")) == v.get("id"):
                if f.get("skip"):
                    f["skip"] -= 1
                    break
                if not f.get("always"):
                    STATE["faults"].remove(f)
                if f.get("answer"):
                    return broken_answer(self, f["answer"])
                return self.send(200, {"errors": [{"message": "injected failure"}], "data": None})
        try:
            return self.send(200, {"data": handle(op, v, self.server.server_port)})
        except (GqlError, AssertionError, KeyError) as e:
            return self.send(200, {"errors": [{"message": str(e) or type(e).__name__}], "data": None})


def serve():
    reset()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
