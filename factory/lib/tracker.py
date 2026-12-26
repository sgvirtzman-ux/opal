"""Issue trackers for the factory: GitHub Issues, Jira Cloud or Linear.

The queue, the issue text, comments, labels and the "merged" hand-off live in
the tracker. Code lives on the code host (factory/lib/codehost.py), whatever
tracker config.json names.

Every adapter returns issues in one shape:

  {"id": 12 | "PROJ-12", "ref": "#12" | "PROJ-12", "title": str, "body": str,
   "author": {"id": str, "name": str, "email"?: str}, "labels": [str], "open": bool, "url": str,
   "parent": None | "PROJ-7",
   "reopened": None | {"at": str | None, "by": str | None, "from": str | None},
   "comments": [{"author": {...}, "created": str, "body": str, "factory": bool}]}

Jira keys and Linear identifiers look alike (`PROJ-12`, `ENG-12`). Linear
gives an author's `email` too, which `tracker.trusted_commenters` may name.

`factory` marks comments the factory posted itself, so a reply from the
author or the operator can be told apart from the factory's own question.

`reopened` is set while the issue is reopened: on GitHub, open again after
being closed; on Jira and Linear, in `reopened_status` (Linear without one
never reports a reopen). It says when, by whom and from what, so a reopen
that came after a job finished can be told apart from the one a job was
started for (see reopened_after). The queue's issues carry a cheap
`reopened` flag too, so the queue fetches only the ones that need it.

`parent` is the key of the issue a Jira sub-task or a Linear sub-issue
belongs to, None otherwise.

With `tracker.subtasks` set (Jira or Linear), a job's work is tracked on a
sub-task (job.json `ticket`) instead of the issue it came from: see
Workflow, and `subtask_noun` for what the tracker calls one.

`attaches` says whether the tracker takes file attachments (Jira and Linear
do; GitHub Issues has no API for them), which is how a job's deliverable
files reach the team.

`name` is the tracker's name as people read it ("GitHub", "Jira", "Linear").
"""

import base64
import json
import os
import re
import subprocess
import time
import uuid
from datetime import datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

MARKER = "<!-- factory -->"  # GitHub: first line of every factory comment


class TrackerError(Exception):
    pass


def _send(req, what, timeout=30):
    """One HTTP request: (the HTTPError it was answered with, or None, and the answer's whole body).

    Everything that keeps a whole answer from arriving (no connection, a timeout, one that's
    dropped or cut short part way) is a TrackerError, so callers have one failure to handle."""
    try:
        try:
            with urlopen(req, timeout=timeout) as res:
                return None, res.read()
        except HTTPError as e:
            return e, e.read()
    except (OSError, HTTPException) as e:  # OSError: URLError and timeouts; HTTPException: IncompleteRead
        raise TrackerError(f"{what}: {getattr(e, 'reason', None) or e}")


def _json(raw, what):
    """An answer's JSON; a TrackerError when it isn't any (a login page, a proxy's error, half an answer)."""
    try:
        return json.loads(raw)
    except ValueError:
        text = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
        raise TrackerError(f"{what}: not JSON: {text.strip()[:500] or '(empty)'}")


def parse_time(text):
    """A tracker or job.json timestamp as an aware datetime, or None.

    job.json and GitHub write `2026-11-30T21:22:40Z`; Jira writes
    `2026-11-30T13:22:40.984-0800`. Python 3.10's fromisoformat reads neither
    the `Z` nor the colonless offset, so normalise them first.
    """
    if not text:
        return None
    t = re.sub(r"Z$", "+00:00", str(text).strip())
    t = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", t)
    try:
        return datetime.fromisoformat(t)
    except ValueError:
        return None


def reopened_after(job, reopened):
    """The issue's reopen (an issue's `reopened`) if it is news to `job`, else None.

    News means it came after the job started, and isn't the reopen the job was
    itself started for (job.json `reopened`), the factory's own move back
    into the reopened status when it rejected the job, or the reopen that
    brought a parked job's ticket back (both `put_back`). The first
    of those matters because job.json times are whole seconds: a job started in
    the same second as its reopen could otherwise read as older than it.
    """
    if not reopened:
        return None
    handled = {(job.get(k) or {}).get("at") for k in ("reopened", "put_back")} - {None}
    if reopened.get("at") in handled:
        return None
    at, started = parse_time(reopened.get("at")), parse_time(job.get("started"))
    return reopened if at and started and at > started else None


# The labels the factory uses, before config.json `labels` overrides them.
LABEL_DEFAULTS = {"handoff": "factory:ready-for-pr", "files_ready": "factory:ready-to-run",
                  "needs_decision": "factory:needs-decision"}


def labels(config):
    """Every label the factory uses: config.json `labels` over LABEL_DEFAULTS."""
    return {**LABEL_DEFAULTS, **config["labels"]}


def load(config, repo):
    tracker = config.get("tracker") or {"type": "github"}
    kind = tracker.get("type", "github")
    if kind == "github":
        return GitHub(repo, tracker.get("repo"))
    if kind == "jira":
        return Jira(tracker, config["labels"])
    if kind == "linear":
        return Linear(tracker, labels(config), repos=list(config.get("repos") or {}),
                      spec_hold=config.get("spec_hold") is True)
    raise TrackerError(f"config.json tracker.type is {kind!r}; use github, jira or linear")


def team_dashboard(raw):
    """config.json `tracker.team_dashboard` checked, with its defaults: {"factory", "stage_field", "property",
    "include_cost", "heartbeat_url"}. A TrackerError names the key that's wrong."""
    where = "config.json tracker.team_dashboard"
    if not isinstance(raw, dict):
        raise TrackerError(f"{where} must be an object, not {json.dumps(raw)}")
    missing = [k for k in ("factory", "stage_field")
               if raw.get(k) is None or isinstance(raw[k], str) and not raw[k].strip()]
    if missing:
        raise TrackerError(f"{where} is missing {', '.join(missing)}")
    settings = {"property": "opal.factory.job", "include_cost": True, "heartbeat_url": None, **raw}
    for key in ("factory", "stage_field"):
        if not isinstance(settings[key], str):
            raise TrackerError(f"{where}.{key} must be a string, not {json.dumps(settings[key])}")
    # The team dashboard's reader drops a job whose factory name isn't in this shape, so it's refused here.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}", settings["factory"]):
        raise TrackerError(f"{where}.factory must start with a letter or digit, then hold only letters, digits, "
                           f"spaces, `.`, `_` and `-`, at most 40 characters, not {json.dumps(settings['factory'])}")
    prop = settings["property"]
    if not isinstance(prop, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}", prop):
        raise TrackerError(f"{where}.property must start with a letter or digit, then hold only letters, digits, "
                           f"`.`, `_` and `-`, at most 255 characters, not {json.dumps(prop)}")
    if not isinstance(settings["include_cost"], bool):
        raise TrackerError(f"{where}.include_cost must be true or false, not {json.dumps(settings['include_cost'])}")
    url = settings["heartbeat_url"]
    if url is not None and not _heartbeat_url_ok(url):
        raise TrackerError(f"{where}.heartbeat_url must be an https:// address (http:// only for this machine: "
                           f"localhost or 127.0.0.1), not {json.dumps(url)}")
    return {k: settings[k] for k in ("factory", "stage_field", "property", "include_cost", "heartbeat_url")}


def _heartbeat_url_ok(url):
    """An https:// address with a host and nothing a request line can't carry. Plain http only reaches this
    machine, where a reader under test listens: the factory's key goes with every call."""
    if not isinstance(url, str) or not re.fullmatch(r"[!-~]+", url):
        return False
    try:
        parts = urlsplit(url)
        parts.port  # a ValueError for a port that isn't one
    except ValueError:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return bool(parts.hostname) and (parts.scheme == "https" or parts.scheme == "http"
                                     and parts.hostname in {"localhost", "127.0.0.1", "::1"})


# ---- GitHub Issues ---------------------------------------------------------


class GitHub:
    kind = "github"
    name = "GitHub"
    subtask_noun = "sub-task"
    attaches = False  # no attachment API: deliverable files go inline in the comment

    def __init__(self, repo, slug=None):
        self.repo = repo
        self.slug = slug  # owner/name; needed when the factory isn't inside that repo
        self._me = None

    def _gh(self, *args):
        if self.slug and args[0] == "issue":
            args = (*args, "--repo", self.slug)
        try:
            res = subprocess.run(["gh", *args], cwd=self.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            raise TrackerError(f"couldn't run `gh`: {e}")
        if res.returncode != 0:
            raise TrackerError(f"`gh {' '.join(args)}` failed: {(res.stderr or res.stdout).strip()}")
        return res.stdout

    def _gh_json(self, *args):
        return _json(self._gh(*args), f"`gh {' '.join(args)}`")

    def parse_id(self, text):
        text = text.strip().lstrip("#")
        return int(text) if text.isdigit() else None

    def ref(self, issue_id):
        return f"#{issue_id}"

    def sort_key(self, issue_id):
        return int(issue_id)

    def pr_link(self, issue):
        """(PR title prefix, first line of the PR body)."""
        return "", f"Closes #{issue['id']}"

    def me(self):
        if self._me is None:
            login = self._gh("api", "user", "--jq", ".login").strip()
            self._me = {"id": login, "name": login}
        return self._me

    def fetch(self, issue_id):
        i = self._gh_json("issue", "view", str(issue_id), "--json",
                          "number,title,body,author,labels,state,stateReason,url,comments")
        reopened = i["state"] == "OPEN" and i.get("stateReason") == "REOPENED"
        return {
            "id": i["number"], "ref": f"#{i['number']}", "title": i["title"], "body": i["body"] or "",
            "author": {"id": i["author"]["login"], "name": i["author"]["login"]},
            "labels": [l["name"] for l in i["labels"]], "open": i["state"] == "OPEN", "url": i["url"],
            "parent": None,
            "reopened": self._reopen(i["number"]) if reopened else None,
            "comments": [{
                "author": {"id": c["author"]["login"], "name": c["author"]["login"]},
                "created": c["createdAt"],
                "body": c["body"].removeprefix(MARKER),
                "factory": c["body"].startswith(MARKER),
            } for c in i["comments"]],
        }

    def _reopen(self, number):
        """When and by whom the issue was last reopened, from its events."""
        repo = self.slug or "{owner}/{repo}"  # gh fills these in from the checkout's remote
        out = self._gh("api", f"repos/{repo}/issues/{number}/events", "--paginate", "--jq",
                       '.[] | select(.event == "reopened") | [.created_at, .actor.login] | @tsv')
        lines = [l for l in out.splitlines() if l.strip()]
        at, _, by = lines[-1].partition("\t") if lines else (None, "", None)
        return {"at": at, "by": by or None, "from": "closed"}

    def list_queue(self, label):
        issues = self._gh_json("issue", "list", "--label", label, "--state", "open",
                               "--limit", "200", "--json", "number,title,stateReason")
        return [{"id": i["number"], "title": i["title"], "reopened": i.get("stateReason") == "REOPENED"}
                for i in issues]

    def comment(self, issue_id, body, factory=True):
        self._gh("issue", "comment", str(issue_id), "--body", f"{MARKER}\n{body}" if factory else body)

    def add_label(self, issue_id, label):
        self._gh("issue", "edit", str(issue_id), "--add-label", label)

    def remove_labels(self, issue_id, labels):
        self._gh("issue", "edit", str(issue_id), "--remove-label", ",".join(labels))

    def create(self, title, body, labels):
        flags = [a for label in labels for a in ("--label", label)]
        url = self._gh("issue", "create", *flags, "--title", title, "--body", body).strip()
        return int(url.rstrip("/").rsplit("/", 1)[1])

    def relate(self, issue_id, other_id):
        """The new issue's body names #other, and GitHub links the two from that."""
        return None

    def make_ready(self, issue_id):
        """GitHub's queue is the label alone."""
        return None

    def on_started(self, job):
        """GitHub issues have no workflow status to move."""
        return None

    def on_merged(self, job, how):
        """A GitHub PR's `Closes #n` closes the issue. Without one (git mode),
        say how it merged and close the issue here."""
        if job.get("pr"):
            return None
        self.comment(job["issue"], f"### Factory: merged\n\n{how}")
        self._gh("issue", "close", str(job["issue"]))
        return None

    def merge_followup(self, job=None):
        return " and closes this issue"

    def on_rejected(self, job):
        """The label comes off; there's no status to put back."""
        return None

    def on_files_handoff(self, job):
        """GitHub issues have no workflow status to move."""
        return None

    def notify_escalation(self, job):
        """The PR links the issue, so the PR comment is enough."""
        return None

    def check(self, label):
        return [f"GitHub user: {self.me()['id']}",
                f"open issues labeled {label}: {len(self.list_queue(label))}"]


# ---- Workflow trackers (Jira, Linear) ---------------------------------------


class Workflow:
    """The hand-offs of a tracker whose issues have workflow statuses.

    Jira and Linear move tickets the same way: to start_status when intake
    accepts, to merged_status when the work merges, back to ready_status (or
    reopened_status) when a started job is rejected, and, with
    `tracker.subtasks`, the job's sub-task through its own statuses instead.
    A subclass gives status(), transition_to(), reopen() and comment(), and
    sets subtasks, ready_status, start_status, merged_status, reopened_status,
    queue_label, subtask_noun and ticket_noun.
    """

    def _on_subtask(self, job):
        """Whether the job is tracked on a sub-task (tracker.subtasks, once intake accepted it)."""
        return bool(self.subtasks and job.get("ticket"))

    def on_started(self, job):
        """Move the issue to start_status, if one is set, once intake accepts it.

        Returns None on success, or why it couldn't; the job goes on either way.
        """
        if self._on_subtask(job):
            return self._move_subtask(job, "start_status")
        if not self.start_status:
            return None
        try:
            return self.transition_to(job["issue"], self.start_status)
        except TrackerError as e:
            return str(e)

    def _move_subtask(self, job, setting):
        """Move the job's sub-task to subtasks[setting]. Returns None, or why it couldn't."""
        try:
            return self.transition_to(job["ticket"], self.subtasks[setting])
        except TrackerError as e:
            return str(e)

    def on_files_handoff(self, job):
        """A files job's sub-task moves to subtasks.merged_status when its files are
        handed over; the team closes it once they've run. Returns None, or why it couldn't."""
        return self._move_subtask(job, "merged_status") if self._on_subtask(job) else None

    def on_rejected(self, job):
        """Close a rejected job's sub-task (closed_status), if it has one. Otherwise
        put an issue the factory started back where it came from: ready_status,
        or reopened_status for a reopened ticket (ready_status when the
        workflow has no move back to it).

        Only when it's still in start_status: if a person has moved it since,
        that was their call. Returns None, or why the move failed.
        """
        if self._on_subtask(job):
            return self._move_subtask(job, "closed_status")
        back = [s for s in (self.reopened_status if job.get("reopened") else None, self.ready_status) if s]
        if not (back and self.start_status):
            return None
        try:
            if self.status(job["issue"]).casefold() != self.start_status.casefold():
                return None
            for status in back:
                why = self.transition_to(job["issue"], status)
                if not why:
                    return None
            return why
        except TrackerError as e:
            return str(e)

    def on_merged(self, job, how):
        """Say how it merged and move the issue to merged_status.

        Not when the ticket was reopened after the job started (QA tested a
        branch the team merged before the factory noticed, say): moving it
        would undo the reopen, which the queue takes up as a new job.

        Returns a warning string when the move failed; the merge itself stands.

        A job tracked on a sub-task moves the sub-task to subtasks.merged_status
        instead, and leaves the issue (and any reopen of it) alone.
        """
        if self._on_subtask(job):
            why = self._move_subtask(job, "merged_status")
            status = self.subtasks["merged_status"]
            self.comment(job["ticket"], f"### Factory: merged\n\n{how} " + (
                f"Moved to {status}." if why is None else f"Couldn't move it to {status}: {why}"))
            return why
        try:
            if reopened_after(job, self.reopen(job["issue"])):
                self.comment(job["issue"], f"### Factory: merged\n\n{how} It was reopened since the factory "
                                           f"started on it, so it stays in {self.reopened_status}; while it's "
                                           f"labeled `{self.queue_label}`, the factory takes the reopen up as a new job.")
                return None
            why = self.transition_to(job["issue"], self.merged_status)
        except TrackerError as e:
            why = str(e)
        note = (f"Moved to {self.merged_status}." if why is None
                else f"Couldn't move it to {self.merged_status}: {why}")
        self.comment(job["issue"], f"### Factory: merged\n\n{how} {note}")
        return why

    def merge_followup(self, job=None):
        if job and self._on_subtask(job):
            return f" and moves this {self.subtask_noun} to {self.subtasks['merged_status']}"
        return f" and moves this {self.ticket_noun} to {self.merged_status}"

    def notify_escalation(self, job):
        """People watch the tracker, not the PR: point them at it."""
        if job.get("pr"):
            self.comment(job.get("ticket") or job["issue"], f"### Factory: needs a human\n\n"
                                       f"The decision is on [PR #{job['pr']}]({job['pr_url']}).")


# ---- Jira Cloud ------------------------------------------------------------


KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]*-\d+$")
FACTORY_PROPERTY = "factory"  # Jira: entity property set on every factory comment
FIELD_ID = re.compile(r"customfield_[0-9]+")  # Jira: a custom field's id
DASHBOARD_TIMEOUT = 10  # seconds for each of tracker.team_dashboard's requests
HEARTBEAT_KEY_ENV = "OPAL_HEARTBEAT_KEY"  # the environment variable with this factory's key for heartbeat_url


class Jira(Workflow):
    """Jira Cloud through REST API v3, with an API token.

    Auth comes from the environment, never from config.json: JIRA_EMAIL and
    JIRA_API_TOKEN (an Atlassian API token for that account). Comments and
    labels are made as that account, which is the factory's operator.
    """

    kind = "jira"
    name = "Jira"
    subtask_noun = "sub-task"
    ticket_noun = "ticket"
    attaches = True

    def __init__(self, tracker, labels):
        missing = [k for k in ("site", "project", "merged_status") if not tracker.get(k)]
        if missing:
            raise TrackerError(f"config.json tracker is missing {', '.join(missing)}")
        self.site = tracker["site"].rstrip("/")
        self.project = tracker["project"]
        self.issue_type = tracker.get("issue_type", "Task")
        self.link_type = tracker.get("link_type", "Relates")
        self.merged_status = tracker["merged_status"]
        self.ready_status = tracker.get("ready_status")
        self.start_status = tracker.get("start_status")
        # The status QA (or anyone) sends a finished ticket back to. Tickets in
        # it are in the queue, and one whose job has finished starts a new job.
        self.reopened_status = tracker.get("reopened_status")
        self.queue_label = labels["queue"]
        # The statuses a new ticket passes through on its way to ready_status,
        # one transition each, when the workflow has no direct move.
        self.ready_path = list(tracker.get("ready_path") or [])
        if self.ready_path and not self.ready_status:
            raise TrackerError("config.json tracker.ready_path needs ready_status, the status it leads to")
        base = f'project = "{self.project}" AND labels = "{labels["queue"]}"'
        if self.ready_status:
            # Issues ready for work, the ones the factory already started, and reopened ones.
            statuses = [self.ready_status] + [s for s in (self.start_status, self.reopened_status) if s]
            where = "status in (" + ", ".join(f'"{x}"' for x in statuses) + ")"
        else:
            where = f'statusCategory != Done AND status != "{self.merged_status}"'
        # Sub-task mode: once intake accepts an issue, the factory leaves it
        # alone and tracks the job on a sub-task of it, one per job (so one per
        # repo in a workspace). Sub-tasks have their own, simpler workflow:
        # ready_status → start_status → merged_status → closed_status.
        sub = tracker.get("subtasks")  # an object of settings ({} for the defaults), or true
        self.subtasks = None
        if sub is True or isinstance(sub, dict):
            sub = {} if sub is True else dict(sub)
            self.subtasks = {"issue_type": sub.get("issue_type", "Sub-task"),
                             "ready_status": sub.get("ready_status", "To Do"),
                             "start_status": sub.get("start_status", "In Progress"),
                             "merged_status": sub.get("merged_status", "QA Ready"),
                             "closed_status": sub.get("closed_status", "Closed")}
            s = self.subtasks
            # Issues in their own statuses, and labeled sub-tasks (the parts of
            # an issue split across repos) in theirs.
            where = (f"((issuetype not in subTaskIssueTypes() AND {where}) OR (issuetype in subTaskIssueTypes() "
                     f'AND status in ("{s["ready_status"]}", "{s["start_status"]}")))')
        self.queue_jql = tracker.get("queue_jql") or f"{base} AND {where} ORDER BY created ASC"
        self._me = None
        # Opt-in, and only check() refuses a wrong one: it must never stop another command.
        self.team_dashboard = tracker.get("team_dashboard")
        self._fields = None  # the site's fields, or the TrackerError reading them gave

    # -- HTTP

    def _auth(self):
        email, token = os.environ.get("JIRA_EMAIL"), os.environ.get("JIRA_API_TOKEN")
        if not email or not token:
            raise TrackerError("set JIRA_EMAIL and JIRA_API_TOKEN in the environment "
                               "(see INSTALL.md: Jira)")
        return "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()

    def _req(self, method, path, body=None, query=None, raw=None, headers=None, timeout=30):
        """One REST call. `raw` is (bytes, content type) for a body that isn't JSON."""
        url = self.site + path + ("?" + urlencode(query) if query else "")
        data, content_type = raw if raw else (json.dumps(body).encode() if body is not None else None, "application/json")
        req = Request(url, data=data, method=method, headers={
            "Authorization": self._auth(), "Accept": "application/json",
            "Content-Type": content_type, **(headers or {})})
        what = f"Jira {method} {path}"
        failed, raw = _send(req, what, timeout)
        if failed:
            detail = raw.decode(errors="replace")
            try:
                err = json.loads(detail)
                detail = "; ".join(err.get("errorMessages", []) + [f"{k}: {v}" for k, v in err.get("errors", {}).items()]) or detail
            except ValueError:
                pass
            raise TrackerError(f"{what}: HTTP {failed.code}: {detail.strip()[:500]}")
        # A write can answer with nothing; a read that does was cut short.
        return _json(raw, what) if raw or method == "GET" else None

    def _issue_path(self, key, suffix=""):
        return f"/rest/api/3/issue/{quote(key)}{suffix}"

    def url(self, key):
        return f"{self.site}/browse/{key}"

    # -- ids

    def parse_id(self, text):
        text = text.strip()
        return text.upper() if KEY.match(text) else None

    def ref(self, issue_id):
        return issue_id

    def sort_key(self, issue_id):
        project, _, n = issue_id.rpartition("-")
        return (project, int(n))

    def pr_link(self, issue):
        return f"{issue['id']}: ", f"Jira: [{issue['id']}]({issue['url']})"

    # -- reads

    def me(self):
        if self._me is None:
            m = self._req("GET", "/rest/api/3/myself")
            self._me = {"id": m["accountId"], "name": m.get("displayName") or m["accountId"]}
        return self._me

    def fetch(self, key):
        i = self._req("GET", self._issue_path(key),
                      query={"fields": "summary,description,reporter,labels,status,parent"})
        f = i["fields"]
        reporter = f.get("reporter") or {}
        comments, start = [], 0
        while True:
            page = self._req("GET", self._issue_path(key, "/comment"), query={
                "startAt": start, "maxResults": 100, "orderBy": "created", "expand": "properties"})
            comments += page.get("comments", [])
            start += len(page.get("comments", []))
            if not page.get("comments") or start >= page.get("total", 0):
                break
        me = self.me()["id"]
        status = (f.get("status") or {}).get("name", "")

        def is_factory(c, text):
            props = {p.get("key") for p in c.get("properties") or []}
            # The property is the marker. The heading check covers a Jira that
            # drops properties: factory comments all open with "Factory".
            return FACTORY_PROPERTY in props or (
                (c.get("author") or {}).get("accountId") == me and text.lstrip("# ").startswith("Factory"))

        out = []
        for c in comments:
            text = adf_to_text(c.get("body"))
            author = c.get("author") or {}
            out.append({"author": {"id": author.get("accountId"), "name": author.get("displayName", "unknown")},
                        "created": c.get("created", ""), "body": text, "factory": is_factory(c, text)})
        return {
            "id": i["key"], "ref": i["key"], "title": f.get("summary") or "",
            "body": adf_to_text(f.get("description")),
            "author": {"id": reporter.get("accountId"), "name": reporter.get("displayName", "unknown")},
            "labels": f.get("labels") or [],
            "open": (f.get("status") or {}).get("statusCategory", {}).get("key") != "done",
            "url": self.url(i["key"]),
            "parent": (f.get("parent") or {}).get("key"),
            "reopened": self.reopen(i["key"], status),
            "comments": out,
        }

    def is_reopened(self, status):
        return bool(self.reopened_status) and status.casefold() == self.reopened_status.casefold()

    def reopen(self, key, status=None):
        """{"at", "by", "from"} for the issue's last move into reopened_status,
        while it's still there; None otherwise. Reads the changelog, oldest
        first, a page at a time."""
        status = self.status(key) if status is None else status
        if not self.is_reopened(status):
            return None
        last, start = {"at": None, "by": None, "from": None}, 0
        while True:
            page = self._req("GET", self._issue_path(key, "/changelog"), query={"startAt": start, "maxResults": 100})
            values = page.get("values") or []
            for h in values:
                for item in h.get("items") or []:
                    if item.get("field") == "status" and self.is_reopened(item.get("toString") or ""):
                        last = {"at": h.get("created"), "by": (h.get("author") or {}).get("displayName"),
                                "from": item.get("fromString")}
            start += len(values)
            if not values or page.get("isLast", True) or start >= page.get("total", 0):
                return last

    def list_queue(self, label):
        issues, token = [], None
        while len(issues) < 200:
            body = {"jql": self.queue_jql, "fields": ["summary", "status"], "maxResults": 100}
            if token:
                body["nextPageToken"] = token
            page = self._req("POST", "/rest/api/3/search/jql", body=body)
            issues += [{"id": i["key"], "title": i["fields"].get("summary") or "",
                        "reopened": self.is_reopened((i["fields"].get("status") or {}).get("name", ""))}
                       for i in page.get("issues", [])]
            token = page.get("nextPageToken")
            if not token or page.get("isLast", True):
                break
        return issues

    # -- writes

    def comment(self, key, body, factory=True):
        payload = {"body": md_to_adf(body)}
        if factory:
            payload["properties"] = [{"key": FACTORY_PROPERTY, "value": {"factory": True}}]
        self._req("POST", self._issue_path(key, "/comment"), body=payload)

    def add_label(self, key, label):
        self._req("PUT", self._issue_path(key), body={"update": {"labels": [{"add": label}]}})

    def remove_labels(self, key, labels):
        self._req("PUT", self._issue_path(key), body={"update": {"labels": [{"remove": l} for l in labels]}})

    def create(self, title, body, labels):
        res = self._req("POST", "/rest/api/3/issue", body={"fields": {
            "project": {"key": self.project}, "summary": title[:255], "description": md_to_adf(body),
            "issuetype": {"name": self.issue_type}, "labels": list(labels)}})
        return res["key"]

    def create_subtask(self, parent, title, body, labels):
        """File a sub-task (subtasks.issue_type) under `parent`; returns its key."""
        res = self._req("POST", "/rest/api/3/issue", body={"fields": {
            "project": {"key": self.project}, "parent": {"key": parent}, "summary": title[:255],
            "description": md_to_adf(body), "issuetype": {"name": self.subtasks["issue_type"]},
            "labels": list(labels)}})
        return res["key"]

    def attach(self, key, name, data):
        """Attach a file to the issue (multipart/form-data, as Jira's REST API wants it)."""
        boundary = f"factory-{uuid.uuid4().hex}"
        safe = name.replace('"', "")
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
        self._req("POST", self._issue_path(key, "/attachments"), raw=(body, f"multipart/form-data; boundary={boundary}"),
                  headers={"X-Atlassian-Token": "no-check"})

    def relate(self, key, other):
        """Link two issues with link_type (default Relates). Returns None, or why it couldn't."""
        try:
            self._req("POST", "/rest/api/3/issueLink", body={
                "type": {"name": self.link_type}, "inwardIssue": {"key": key}, "outwardIssue": {"key": other}})
        except TrackerError as e:
            return f"couldn't link {key} to {other} ({self.link_type!r}; set tracker.link_type to a link type "\
                   f"this site has): {e}"
        return None

    def status(self, key):
        issue = self._req("GET", self._issue_path(key), query={"fields": "status"})
        return (issue["fields"].get("status") or {}).get("name", "")

    def transition_to(self, key, status):
        """Move the issue to `status`. Returns None on success, or why it couldn't."""
        if self.status(key).casefold() == status.casefold():
            return None
        options = self._req("GET", self._issue_path(key, "/transitions"))["transitions"]
        match = [t for t in options if t.get("to", {}).get("name", "").casefold() == status.casefold()
                 or t.get("name", "").casefold() == status.casefold()]
        if not match:
            names = ", ".join(sorted({t.get("to", {}).get("name", t.get("name", "?")) for t in options})) or "none"
            return f"no transition to {status!r} from its current status (available: {names})"
        self._req("POST", self._issue_path(key, "/transitions"), body={"transition": {"id": match[0]["id"]}})
        return None

    def make_ready(self, key):
        """Move an issue the factory filed to ready_status, if one is set, so the
        queue sees it: through each ready_path status in turn, then ready_status.
        A ticket already partway along starts from where it is. Returns None, or
        why it couldn't."""
        if not self.ready_status:
            return None
        path = [s for s in self.ready_path if s.casefold() != self.ready_status.casefold()] + [self.ready_status]
        try:
            here = self.status(key).casefold()
            names = [s.casefold() for s in path]
            if here in names:
                path = path[names.index(here) + 1:]
            for step in path:
                why = self.transition_to(key, step)
                if why:
                    break
        except TrackerError as e:
            why = str(e)
        if not why:
            return None
        hint = "" if self.ready_path else "; if the workflow needs stops on the way, list them in tracker.ready_path"
        return f"move it to {self.ready_status} by hand for the factory to pick it up: {why}{hint}"

    # -- the team dashboard (tracker.team_dashboard)

    def _find_field(self, wanted):
        """(id, name) of the site's one custom field with this id or, ignoring case, this name."""
        if self._fields is None:
            try:
                self._fields = self._req("GET", "/rest/api/3/field", timeout=DASHBOARD_TIMEOUT)
            except TrackerError as e:
                self._fields = e
        if isinstance(self._fields, TrackerError):
            raise self._fields
        custom = [f for f in self._fields if f.get("custom")]
        if FIELD_ID.fullmatch(wanted):
            match = [f for f in custom if f["id"] == wanted]
        else:
            match = [f for f in custom if f["name"].casefold() == wanted.casefold()]
        setting = f"config.json tracker.team_dashboard.stage_field {json.dumps(wanted, ensure_ascii=False)}"
        if not match:
            raise TrackerError(f"{setting} matches no custom field on {self.site}")
        if len(match) > 1:
            raise TrackerError(f"{setting} matches more than one custom field; use one's id: "
                               + ", ".join(f["id"] for f in match))
        return match[0]["id"], match[0]["name"]

    def set_stage(self, key, field, stage):
        """Set the single-select custom field (an id or a name) to the option named for the stage."""
        field_id = field if FIELD_ID.fullmatch(field) else self._find_field(field)[0]
        self._req("PUT", self._issue_path(key), body={"fields": {field_id: {"value": stage}}},
                  timeout=DASHBOARD_TIMEOUT)

    def set_property(self, key, name, value):
        """Set the issue property `name` to a JSON value."""
        self._req("PUT", self._issue_path(key, f"/properties/{quote(name, safe='')}"), body=value,
                  timeout=DASHBOARD_TIMEOUT)

    def check(self, label):
        lines = [f"Jira user: {self.me()['name']} ({self.me()['id']})"]
        statuses = self._req("GET", f"/rest/api/3/project/{quote(self.project)}/statuses")
        names = {s["name"].casefold() for t in statuses for s in t.get("statuses", [])}
        for setting in ("ready_status", "start_status", "merged_status", "reopened_status"):
            status = getattr(self, setting)
            if status is None:
                continue
            if status.casefold() not in names:
                raise TrackerError(f"{setting}: project {self.project} has no status named {status!r}")
            lines.append(f"{setting}: {status!r} exists in {self.project}")
        for status in self.ready_path:
            if status.casefold() not in names:
                raise TrackerError(f"ready_path: project {self.project} has no status named {status!r}")
        if self.ready_path:
            lines.append(f"ready_path: new tickets move {' → '.join(self.ready_path + [self.ready_status])}")
        if self.subtasks:
            s = self.subtasks
            types = {t.get("name", "").casefold(): {x["name"].casefold() for x in t.get("statuses", [])}
                     for t in statuses}
            have = types.get(s["issue_type"].casefold())
            if have is None:
                raise TrackerError(f"subtasks.issue_type: project {self.project} has no issue type named "
                                   f"{s['issue_type']!r} (it has: {', '.join(t.get('name', '?') for t in statuses)})")
            for setting in ("ready_status", "start_status", "merged_status", "closed_status"):
                if s[setting].casefold() not in have:
                    raise TrackerError(f"subtasks.{setting}: {s['issue_type']} in {self.project} has no status "
                                       f"named {s[setting]!r}")
            lines.append(f"subtasks: each job is tracked on a {s['issue_type']}: {s['ready_status']} → "
                         f"{s['start_status']} → {s['merged_status']} → {s['closed_status']}")
        if self.team_dashboard is not None:
            d = team_dashboard(self.team_dashboard)
            field_id, name = self._find_field(d["stage_field"])
            lines.append(f"team_dashboard: stage field {name!r} ({field_id}), property {d['property']}, "
                         f"factory {d['factory']!r}")
            if d["heartbeat_url"] is not None:
                key = ("is set" if os.environ.get(HEARTBEAT_KEY_ENV, "").strip()
                       else "isn't set, so no heartbeat is sent")
                lines.append(f"team_dashboard: heartbeat to {d['heartbeat_url']} while /factory run works "
                             f"({HEARTBEAT_KEY_ENV} {key})")
        lines.append(f"queue JQL: {self.queue_jql}")
        lines.append(f"issues in the queue: {len(self.list_queue(label))}")
        return lines


# ---- Linear ----------------------------------------------------------------


class Linear(Workflow):
    """Linear through its GraphQL API, with a personal API key.

    Auth comes from the environment, never from config.json: LINEAR_API_KEY,
    sent as `Authorization: <key>` (Linear's personal keys take no `Bearer`).
    Comments and labels are made as that key's member, the factory's operator.

    Linear differs from Jira in ways that make it simpler: descriptions and
    comments are Markdown both ways, any workflow state can move to any other
    (no transitions to walk), and sub-issues are plain issues with a parent,
    in the team's one workflow. Labels are entities the operator creates:
    the adapter never creates one, and `check-tracker` names any missing.
    Comments carry no hidden metadata, so a factory comment is one by the
    operator whose text opens with a `### Factory` heading.
    """

    kind = "linear"
    name = "Linear"
    subtask_noun = "sub-issue"
    ticket_noun = "issue"
    attaches = True
    API = "https://api.linear.app/graphql"
    UNSUPPORTED = {"ready_path": "Linear moves an issue to any state directly, so there's no path to walk",
                   "issue_type": "Linear issues have no type to choose",
                   "link_type": "the factory relates Linear issues with Linear's `related` relation",
                   "queue_jql": "Linear has no JQL; the queue comes from team, label and states"}
    DONE_TYPES = ("completed", "canceled")

    def __init__(self, tracker, labels, repos=(), spec_hold=False):
        missing = [k for k in ("team", "merged_status") if not tracker.get(k)]
        if missing:
            raise TrackerError(f"config.json tracker is missing {', '.join(missing)}")
        self.config = tracker
        self.team_key = tracker["team"].upper()
        self.api_url = tracker.get("api_url") or self.API
        self.merged_status = tracker["merged_status"]
        self.ready_status = tracker.get("ready_status")
        self.start_status = tracker.get("start_status")
        self.reopened_status = tracker.get("reopened_status")
        self.queue_label = labels["queue"]
        # Every label the factory may put on an issue; check-tracker wants them all to exist.
        self.needed_labels = [v for k, v in labels.items() if k != "needs_decision" or spec_hold] + \
                             [f"{labels['queue']}:{r}" for r in repos]
        sub = tracker.get("subtasks")
        self.subtasks = None
        if sub is True or isinstance(sub, dict):
            sub = {} if sub is True else dict(sub)
            # Sub-issues share the team's workflow, so the issue's states are the defaults.
            self.subtasks = {"ready_status": sub.get("ready_status", self.ready_status or "Todo"),
                             "start_status": sub.get("start_status", self.start_status or "In Progress"),
                             "merged_status": sub.get("merged_status", self.merged_status),
                             "closed_status": sub.get("closed_status", "Canceled")}
            self._sub_unsupported = [k for k in sub if k not in self.subtasks]
        else:
            self._sub_unsupported = []
        self._me = self._team_cache = self._labels_cache = None
        self._issues = {}  # identifier → {"id": uuid, "url": str}, from fetches

    # -- HTTP

    def _key(self):
        key = os.environ.get("LINEAR_API_KEY")
        if not key:
            raise TrackerError("set LINEAR_API_KEY in the environment (see INSTALL.md: Linear credentials)")
        return key

    def _gql(self, op, query, variables=None, retried=False):
        """One named GraphQL operation; returns its `data`. Linear answers HTTP 200
        with an `errors` array for most failures, so both are checked."""
        body = json.dumps({"operationName": op, "query": query, "variables": variables or {}}).encode()
        req = Request(self.api_url, data=body, method="POST", headers={
            "Authorization": self._key(), "Content-Type": "application/json", "Accept": "application/json"})
        retry_after = None
        failed, raw = _send(req, f"Linear {op}")
        if failed and failed.code == 429:
            retry_after = failed.headers.get("Retry-After")
        elif failed and not raw.strip().startswith(b"{"):
            raise TrackerError(f"Linear {op}: HTTP {failed.code}: {raw.decode(errors='replace').strip()[:500]}")
        out = _json(raw, f"Linear {op}") if raw else {}
        errors = out.get("errors") or []
        limited = retry_after is not None or any((e.get("extensions") or {}).get("code") == "RATELIMITED"
                                                for e in errors)
        if limited:
            if retried:
                raise TrackerError(f"Linear rate limit: {op} was refused twice; try again later")
            try:
                wait = min(max(float(retry_after or 1), 0), 60)
            except ValueError:
                wait = 1
            time.sleep(wait)
            return self._gql(op, query, variables, retried=True)
        if errors:
            raise TrackerError(f"Linear {op}: {(errors[0].get('message') or json.dumps(errors[0])).strip()[:500]}")
        data = out.get("data")
        if data is None:
            raise TrackerError(f"Linear {op}: no data in the response")
        return data

    def _mutate(self, op, query, variables, field):
        """A mutation whose payload has `success`; returns the payload."""
        payload = self._gql(op, query, variables).get(field) or {}
        if not payload.get("success"):
            raise TrackerError(f"Linear {op}: Linear reported no success")
        return payload

    # -- lookups

    def _team(self):
        """{"id", "key", "states": [{"id", "name", "type"}]} for tracker.team."""
        if self._team_cache is None:
            # Linear prices a connection at its page size (50 when unset) times what it
            # holds, and refuses a query over 10,000 points: keep both pages small. A
            # team key is unique, and a team has far fewer than 100 workflow states.
            nodes = self._gql("FactoryTeam", """query FactoryTeam($key: String!) {
              teams(first: 1, filter: {key: {eq: $key}}) { nodes { id key name states(first: 100) { nodes { id name type } } } }
            }""", {"key": self.team_key})["teams"]["nodes"]
            if not nodes:
                raise TrackerError(f"tracker.team: Linear has no team with the key {self.team_key!r} that this "
                                   "API key can see")
            t = nodes[0]
            self._team_cache = {"id": t["id"], "key": t["key"], "states": t["states"]["nodes"]}
        return self._team_cache

    def _state(self, name):
        """The team's state named `name` (any case), or None."""
        return next((s for s in self._team()["states"] if s["name"].casefold() == name.casefold()), None)

    def _state_names(self):
        return ", ".join(s["name"] for s in self._team()["states"]) or "none"

    def _canon(self, name):
        """A configured state name as the team spells it (filters match exactly)."""
        s = self._state(name)
        return s["name"] if s else name

    def _labels(self):
        """{casefolded name: id} for the team's labels and the workspace's."""
        if self._labels_cache is None:
            found, after = {}, None
            while True:
                page = self._gql("FactoryLabels", """query FactoryLabels($teamId: ID!, $after: String) {
                  issueLabels(first: 250, after: $after,
                              filter: {or: [{team: {id: {eq: $teamId}}}, {team: {null: true}}]}) {
                    nodes { id name } pageInfo { hasNextPage endCursor } }
                }""", {"teamId": self._team()["id"], "after": after})["issueLabels"]
                for n in page["nodes"]:
                    found.setdefault(n["name"].casefold(), n["id"])
                if not page["pageInfo"]["hasNextPage"]:
                    break
                after = page["pageInfo"]["endCursor"]
            self._labels_cache = found
        return self._labels_cache

    def _label_id(self, name):
        """The id of the label named `name`. The factory never creates labels."""
        lid = self._labels().get(name.casefold())
        if lid is None:
            raise TrackerError(f"Linear has no label {name!r} for team {self.team_key}: create it "
                               "(INSTALL.md: Labels), or run job check-tracker")
        return lid

    def _uuid(self, key):
        if key not in self._issues:
            i = self._gql("FactoryIssueId", """query FactoryIssueId($id: String!) {
              issue(id: $id) { id identifier url } }""", {"id": key})["issue"]
            if i is None:
                raise TrackerError(f"Linear has no issue {key}")
            self._issues[key] = {"id": i["id"], "url": i["url"]}
        return self._issues[key]["id"]

    # -- ids

    def parse_id(self, text):
        text = text.strip()
        return text.upper() if KEY.match(text) else None

    def ref(self, issue_id):
        return issue_id

    def sort_key(self, issue_id):
        team, _, n = issue_id.rpartition("-")
        return (team, int(n))

    def url(self, key):
        self._uuid(key)
        return self._issues[key]["url"]

    def pr_link(self, issue):
        # No magic word ("Fixes ENG-12"): the factory moves the issue itself (INSTALL.md: Linear).
        return f"{issue['id']}: ", f"Linear: [{issue['id']}]({issue['url']})"

    # -- reads

    @staticmethod
    def _person(user, bot=None):
        if user:
            return {"id": user.get("id"), "name": user.get("displayName") or user.get("name") or "unknown",
                    "email": user.get("email")}
        return {"id": None, "name": (bot or {}).get("name") or "unknown"}

    def me(self):
        if self._me is None:
            v = self._gql("FactoryViewer", "query FactoryViewer { viewer { id name displayName email } }")["viewer"]
            self._me = self._person(v)
        return self._me

    ISSUE = """query FactoryIssue($id: String!, $after: String) {
      issue(id: $id) {
        id identifier title description url
        creator { id name displayName email }
        labels(first: 100) { nodes { name } }
        state { name type }
        parent { identifier }
        comments(first: 100, after: $after) {
          nodes { createdAt body user { id name displayName email } botActor { name } }
          pageInfo { hasNextPage endCursor }
        }
      }
    }"""

    def fetch(self, key):
        i, comments, after = None, [], None
        while True:
            i = self._gql("FactoryIssue", self.ISSUE, {"id": key, "after": after})["issue"]
            if i is None:
                raise TrackerError(f"Linear has no issue {key}")
            comments += i["comments"]["nodes"]
            if not i["comments"]["pageInfo"]["hasNextPage"]:
                break
            after = i["comments"]["pageInfo"]["endCursor"]
        self._issues[i["identifier"]] = {"id": i["id"], "url": i["url"]}
        me = self.me()["id"]
        out = []
        for c in sorted(comments, key=lambda c: c.get("createdAt") or ""):  # ISO UTC strings sort as times
            text = c.get("body") or ""
            user = c.get("user")
            out.append({"author": self._person(user, c.get("botActor")), "created": c.get("createdAt", ""),
                        "body": text,
                        # No hidden marker in Linear: the operator's comments that open "### Factory".
                        "factory": bool(user) and user.get("id") == me and text.lstrip("# ").startswith("Factory")})
        state = i.get("state") or {}
        return {
            "id": i["identifier"], "ref": i["identifier"], "title": i.get("title") or "",
            "body": i.get("description") or "",
            "author": self._person(i.get("creator")),
            "labels": [l["name"] for l in (i.get("labels") or {}).get("nodes", [])],
            "open": state.get("type") not in self.DONE_TYPES,
            "url": i["url"],
            "parent": (i.get("parent") or {}).get("identifier"),
            "reopened": self.reopen(i["identifier"], state.get("name", "")),
            "comments": out,
        }

    def status(self, key):
        i = self._gql("FactoryIssueState", """query FactoryIssueState($id: String!) {
          issue(id: $id) { id state { name type } } }""", {"id": key})["issue"]
        if i is None:
            raise TrackerError(f"Linear has no issue {key}")
        return (i.get("state") or {}).get("name", "")

    def is_reopened(self, status):
        return bool(self.reopened_status) and status.casefold() == self.reopened_status.casefold()

    def reopen(self, key, status=None):
        """{"at", "by", "from"} for the issue's last move into reopened_status,
        while it's still there; None otherwise (always, without reopened_status)."""
        status = self.status(key) if status is None else status
        if not self.is_reopened(status):
            return None
        last, after = {"at": None, "by": None, "from": None}, None
        while True:
            page = self._gql("FactoryIssueHistory", """query FactoryIssueHistory($id: String!, $after: String) {
              issue(id: $id) { history(first: 50, after: $after) {
                nodes { createdAt actor { name displayName } fromState { name } toState { name } }
                pageInfo { hasNextPage endCursor } } } }""", {"id": key, "after": after})["issue"]["history"]
            for h in page["nodes"]:
                to = (h.get("toState") or {}).get("name") or ""
                if self.is_reopened(to):
                    at = h.get("createdAt")
                    if last["at"] is None or (parse_time(at) and parse_time(at) >= parse_time(last["at"])):
                        actor = h.get("actor") or {}
                        last = {"at": at, "by": actor.get("displayName") or actor.get("name"),
                                "from": (h.get("fromState") or {}).get("name")}
            if not page["pageInfo"]["hasNextPage"]:
                return last
            after = page["pageInfo"]["endCursor"]

    def queue_filter(self, label):
        """The IssueFilter for the queue: the team's issues labeled `label`, in
        the states the factory takes (see INSTALL.md: Linear)."""
        if self.ready_status:
            names = [self._canon(s) for s in (self.ready_status, self.start_status, self.reopened_status) if s]
            top = {"state": {"name": {"in": names}}}
        else:
            top = {"state": {"type": {"nin": ["triage", *self.DONE_TYPES]},
                             "name": {"neq": self._canon(self.merged_status)}}}
        where = {"team": {"key": {"eq": self.team_key}}, "labels": {"some": {"name": {"eq": label}}}}
        if self.subtasks:
            s = self.subtasks
            subs = {"state": {"name": {"in": [self._canon(s["ready_status"]), self._canon(s["start_status"])]}}}
            where["or"] = [{"parent": {"null": True}, **top}, {"parent": {"null": False}, **subs}]
        else:
            where.update(top)
        return where

    def list_queue(self, label):
        issues, after, where = [], None, self.queue_filter(label)
        while len(issues) < 200:
            page = self._gql("FactoryQueue", """query FactoryQueue($filter: IssueFilter, $after: String) {
              issues(first: 100, after: $after, filter: $filter) {
                nodes { identifier title state { name } } pageInfo { hasNextPage endCursor } } }""",
                             {"filter": where, "after": after})["issues"]
            issues += [{"id": i["identifier"], "title": i.get("title") or "",
                        "reopened": self.is_reopened((i.get("state") or {}).get("name", ""))}
                       for i in page["nodes"]]
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
        return sorted(issues, key=lambda i: self.sort_key(i["id"]))

    # -- writes

    def comment(self, key, body, factory=True):
        if factory and not body.lstrip().startswith("### Factory"):
            # Linear keeps no hidden marker: the heading is how fetch() knows a factory comment.
            raise TrackerError("a factory comment on Linear must open with a `### Factory` heading")
        self._mutate("FactoryCommentCreate", """mutation FactoryCommentCreate($input: CommentCreateInput!) {
          commentCreate(input: $input) { success } }""",
                     {"input": {"issueId": self._uuid(key), "body": body}}, "commentCreate")

    def add_label(self, key, label):
        self._mutate("FactoryIssueAddLabel", """mutation FactoryIssueAddLabel($id: String!, $labelId: String!) {
          issueAddLabel(id: $id, labelId: $labelId) { success } }""",
                     {"id": self._uuid(key), "labelId": self._label_id(label)}, "issueAddLabel")

    def remove_labels(self, key, labels):
        i = self._gql("FactoryIssueLabels", """query FactoryIssueLabels($id: String!) {
          issue(id: $id) { id labels(first: 100) { nodes { id name } } } }""", {"id": key})["issue"]
        if i is None:
            raise TrackerError(f"Linear has no issue {key}")
        wanted = {l.casefold() for l in labels}
        for l in i["labels"]["nodes"]:
            if l["name"].casefold() in wanted:
                self._mutate("FactoryIssueRemoveLabel", """mutation FactoryIssueRemoveLabel($id: String!, $labelId: String!) {
                  issueRemoveLabel(id: $id, labelId: $labelId) { success } }""",
                             {"id": i["id"], "labelId": l["id"]}, "issueRemoveLabel")

    def _create(self, fields):
        payload = self._mutate("FactoryIssueCreate", """mutation FactoryIssueCreate($input: IssueCreateInput!) {
          issueCreate(input: $input) { success issue { id identifier url } } }""", {"input": fields}, "issueCreate")
        i = payload["issue"]
        self._issues[i["identifier"]] = {"id": i["id"], "url": i["url"]}
        return i["identifier"]

    def create(self, title, body, labels):
        return self._create({"teamId": self._team()["id"], "title": title[:255], "description": body,
                             "labelIds": [self._label_id(l) for l in labels]})

    def create_subtask(self, parent, title, body, labels):
        """File a sub-issue under `parent`, in subtasks.ready_status; returns its identifier."""
        fields = {"teamId": self._team()["id"], "parentId": self._uuid(parent), "title": title[:255],
                  "description": body, "labelIds": [self._label_id(l) for l in labels]}
        state = self._state(self.subtasks["ready_status"])
        if state:
            fields["stateId"] = state["id"]
        return self._create(fields)

    def attach(self, key, name, data):
        """Upload a file and attach it to the issue: fileUpload gives a signed
        URL, the bytes go there by PUT (no Authorization; the URL is signed, and
        the PUT must start within a minute), then attachmentCreate lists it on
        the issue. The upload stays private: viewing it needs a Linear login."""
        issue_id = self._uuid(key)
        up = self._mutate("FactoryFileUpload", """mutation FactoryFileUpload($contentType: String!, $filename: String!,
                                                    $size: Int!, $metaData: JSON) {
          fileUpload(contentType: $contentType, filename: $filename, size: $size, metaData: $metaData) {
            success uploadFile { uploadUrl assetUrl contentType headers { key value } } } }""",
                          {"contentType": "application/octet-stream", "filename": name, "size": len(data),
                           "metaData": {"issueId": issue_id}}, "fileUpload").get("uploadFile")
        if not up:
            raise TrackerError(f"Linear FactoryFileUpload: no upload prepared for {name}")
        headers = {"Content-Type": up.get("contentType") or "application/octet-stream",
                   **{h["key"]: h["value"] for h in up.get("headers") or []}}
        failed, raw = _send(Request(up["uploadUrl"], data=data, method="PUT", headers=headers),
                            f"Linear upload of {name}", timeout=60)
        if failed:
            raise TrackerError(f"Linear upload of {name}: HTTP {failed.code}: "
                               f"{raw.decode(errors='replace').strip()[:300]}")
        self._mutate("FactoryAttachmentCreate", """mutation FactoryAttachmentCreate($input: AttachmentCreateInput!) {
          attachmentCreate(input: $input) { success } }""",
                     {"input": {"issueId": issue_id, "url": up["assetUrl"], "title": name,
                                "subtitle": "factory deliverable"}}, "attachmentCreate")

    def relate(self, key, other):
        """Relate two issues (Linear's `related`). Returns None, or why it couldn't."""
        try:
            self._mutate("FactoryIssueRelationCreate", """mutation FactoryIssueRelationCreate($input: IssueRelationCreateInput!) {
              issueRelationCreate(input: $input) { success } }""",
                         {"input": {"issueId": self._uuid(key), "relatedIssueId": self._uuid(other),
                                    "type": "related"}}, "issueRelationCreate")
        except TrackerError as e:
            return f"couldn't relate {key} to {other}: {e}"
        return None

    def transition_to(self, key, status):
        """Move the issue to `status`, directly: Linear allows any move. Returns
        None on success, or why it couldn't."""
        if self.status(key).casefold() == status.casefold():
            return None
        state = self._state(status)
        if state is None:
            return f"team {self.team_key} has no state named {status!r} (it has: {self._state_names()})"
        self._mutate("FactoryIssueUpdate", """mutation FactoryIssueUpdate($id: String!, $input: IssueUpdateInput!) {
          issueUpdate(id: $id, input: $input) { success } }""",
                     {"id": key, "input": {"stateId": state["id"]}}, "issueUpdate")
        return None

    def make_ready(self, key):
        """Move an issue the factory filed to ready_status, if one is set, so the
        queue sees it. Returns None, or why it couldn't."""
        if not self.ready_status:
            return None
        try:
            why = self.transition_to(key, self.ready_status)
        except TrackerError as e:
            why = str(e)
        return None if not why else f"move it to {self.ready_status} by hand for the factory to pick it up: {why}"

    def check(self, label):
        bad = [f"{k}: {why}" for k, why in self.UNSUPPORTED.items() if k in self.config] + \
              [f"subtasks.{k}: Linear sub-issues have no type or workflow of their own" for k in self._sub_unsupported]
        if bad:
            raise TrackerError("config.json tracker has settings Linear doesn't use: " + "; ".join(bad))
        me = self.me()
        lines = [f"Linear user: {me['name']} ({me['id']})"]
        team = self._team()
        lines.append(f"team: {team['key']} ({len(team['states'])} states)")
        settings = [(k, getattr(self, k)) for k in ("ready_status", "start_status", "merged_status", "reopened_status")]
        settings += [(f"subtasks.{k}", v) for k, v in (self.subtasks or {}).items()]
        for setting, status in settings:
            if status is None:
                continue
            if self._state(status) is None:
                raise TrackerError(f"{setting}: team {team['key']} has no state named {status!r} "
                                   f"(it has: {self._state_names()})")
            lines.append(f"{setting}: {status!r} exists in {team['key']}")
        if not self.reopened_status:
            lines.append("reopened_status: not set, so a reopened issue isn't noticed")
        missing = [l for l in dict.fromkeys(self.needed_labels) if l.casefold() not in self._labels()]
        if missing:
            raise TrackerError(f"labels: team {team['key']} has no label named {', '.join(repr(l) for l in missing)}; "
                               "create them in Linear (INSTALL.md: Labels)")
        lines.append(f"labels: all {len(set(self.needed_labels))} exist")
        if self.subtasks:
            s = self.subtasks
            lines.append(f"subtasks: each job is tracked on a sub-issue: {s['ready_status']} → {s['start_status']} → "
                         f"{s['merged_status']} → {s['closed_status']}")
        lines.append(f"queue filter: {json.dumps(self.queue_filter(label), sort_keys=True)}")
        lines.append(f"issues in the queue: {len(self.list_queue(label))}")
        return lines


# ---- Atlassian Document Format (ADF) ---------------------------------------
# Jira Cloud's REST API v3 takes and returns rich text as ADF JSON. The factory
# writes Markdown, so these convert the subset it uses: headings, paragraphs,
# bullet and numbered lists, block quotes, fenced code, `code`, **bold**, links.


INLINE = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)")
BLOCK_START = re.compile(r"^(#{1,6}\s|```|>|\s*[-*+]\s|\s*\d+[.)]\s)")


def _inline(text):
    nodes, pos = [], 0
    for m in INLINE.finditer(text):
        if m.start() > pos:
            nodes.append({"type": "text", "text": text[pos:m.start()]})
        code, bold, label, href = m.groups()
        if code is not None:
            nodes.append({"type": "text", "text": code, "marks": [{"type": "code"}]})
        elif bold is not None:
            nodes.append({"type": "text", "text": bold, "marks": [{"type": "strong"}]})
        else:
            nodes.append({"type": "text", "text": label, "marks": [{"type": "link", "attrs": {"href": href}}]})
        pos = m.end()
    if pos < len(text):
        nodes.append({"type": "text", "text": text[pos:]})
    return [n for n in nodes if n["text"]]


def _paragraph(lines):
    content = []
    for k, line in enumerate(lines):
        if k:
            content.append({"type": "hardBreak"})
        content += _inline(line.strip())
    return {"type": "paragraph", "content": content}


def _blocks(lines):
    blocks, i = [], 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.strip().startswith("```"):
            lang = line.strip()[3:].strip()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1  # the closing fence
            block = {"type": "codeBlock", "content": [{"type": "text", "text": "\n".join(code)}] if any(code) else []}
            if lang:
                block["attrs"] = {"language": lang}
            blocks.append(block)
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            blocks.append({"type": "heading", "attrs": {"level": len(m.group(1))}, "content": _inline(m.group(2).strip())})
            i += 1
            continue
        if line.startswith(">"):
            quoted = []
            while i < len(lines) and lines[i].startswith(">"):
                quoted.append(re.sub(r"^>\s?", "", lines[i]))
                i += 1
            inner = _quotable(_blocks(quoted)) or [{"type": "paragraph", "content": []}]
            blocks.append({"type": "blockquote", "content": inner})
            continue
        for kind, pattern in (("bulletList", r"^\s*[-*+]\s+(.*)$"), ("orderedList", r"^\s*\d+[.)]\s+(.*)$")):
            if re.match(pattern, line):
                items = []
                while i < len(lines) and re.match(pattern, lines[i]):
                    item = [re.match(pattern, lines[i]).group(1)]
                    i += 1
                    # Indented lines that aren't list items continue the item.
                    while (i < len(lines) and lines[i].startswith(("  ", "\t")) and lines[i].strip()
                           and not re.match(r"^\s*([-*+]|\d+[.)])\s", lines[i])):
                        item.append(lines[i])
                        i += 1
                    items.append({"type": "listItem", "content": [_paragraph(item)]})
                blocks.append({"type": kind, "content": items})
                break
        else:
            para = [line]
            i += 1
            while i < len(lines) and lines[i].strip() and not BLOCK_START.match(lines[i]):
                para.append(lines[i])
                i += 1
            blocks.append(_paragraph(para))
    return blocks


QUOTABLE = {"paragraph", "bulletList", "orderedList", "codeBlock"}


def _quotable(blocks):
    """What a blockquote may hold. ADF allows paragraphs, lists and code there,
    and Jira refuses anything else, so a quoted heading becomes a bold line and
    a quote inside the quote gives up its own quote marks."""
    out = []
    for b in blocks:
        if b["type"] == "heading":
            out.append({"type": "paragraph", "content": [
                dict(n, marks=[m for m in n.get("marks", []) if m["type"] != "code"] + [{"type": "strong"}])
                if n["type"] == "text" and not any(m["type"] == "code" for m in n.get("marks", [])) else n
                for n in b.get("content", [])]})
        elif b["type"] == "blockquote":
            out += _quotable(b["content"])
        elif b["type"] in QUOTABLE:
            out.append(b)
    return out


def md_to_adf(markdown):
    blocks = _blocks(markdown.replace("\r\n", "\n").split("\n"))
    return {"type": "doc", "version": 1, "content": blocks or [{"type": "paragraph", "content": []}]}


def adf_to_text(node):
    """ADF → readable Markdown-ish text, for issue.md."""
    if not node:
        return ""
    if isinstance(node, str):
        return node
    out = _text(node)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _text(node):
    kind = node.get("type")
    kids = node.get("content") or []
    attrs = node.get("attrs") or {}
    inner = "".join(_text(k) for k in kids)
    if kind == "text":
        text = node.get("text", "")
        for mark in node.get("marks") or []:
            href = (mark.get("attrs") or {}).get("href")
            if mark.get("type") == "link" and href and href != text:
                text = f"{text} ({href})"
            elif mark.get("type") == "code":
                text = f"`{text}`"
        return text
    if kind == "hardBreak":
        return "\n"
    if kind in {"mention", "emoji", "status"}:
        return attrs.get("text", "")
    if kind in {"inlineCard", "blockCard", "embedCard"}:
        return attrs.get("url", "") + ("\n\n" if kind != "inlineCard" else "")
    if kind == "paragraph":
        return inner + "\n\n"
    if kind == "heading":
        return "#" * int(attrs.get("level", 1)) + " " + inner + "\n\n"
    if kind == "bulletList":
        return "".join("- " + _text(k).strip().replace("\n", "\n  ") + "\n" for k in kids) + "\n"
    if kind == "orderedList":
        start = int(attrs.get("order", 1))
        return "".join(f"{start + n}. " + _text(k).strip().replace("\n", "\n   ") + "\n"
                       for n, k in enumerate(kids)) + "\n"
    if kind == "codeBlock":
        return "```\n" + inner + "\n```\n\n"
    if kind == "blockquote":
        return "".join("> " + line + "\n" for line in inner.strip().splitlines()) + "\n"
    if kind == "rule":
        return "---\n\n"
    if kind == "tableRow":
        return "| " + " | ".join(_text(k).strip().replace("\n", " ") for k in kids) + " |\n"
    if kind == "table":
        return inner + "\n"
    return inner
