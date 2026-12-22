/* Opal Works: the demo (?demo=1).

   A stand-in for the server: scripted jobs, written as the files the factory
   would write, read through the same data layer as the real thing. Nothing is
   fetched. The whole fake factory is a pure function of (seed, seconds), so
   ?seed= makes a run repeatable, ?at= starts it at a chosen second and
   ?freeze= holds it at one.

   The scenarios live in tables.js, one walk through the stages each: the clean
   path, a question for the author, a reject, a failed gate, a reviewer who
   wants changes, files and code-and-files jobs, a reopened ticket, an issue
   split across repos, a stage the page doesn't know, each of the five ways a
   job comes to need a human and each way out of that (feedback, a reject, a
   person's merge), a git-mode hand-off, a spec held for a person's decision,
   a job parked while its ticket is out of the queue.
   They play in turn, in a workspace of three repos, each job starting once
   the one before is a third of the way through its work.

   The debug panel can also take hold of the stand-in: force a job to a stage,
   pause the clock or step it, add a job of its own that starts now and plays
   any scenario, and change config.json's `concurrency` (how many bays the
   island keeps). The scripted jobs go on as written through all of it: about
   three at work at a time, whatever the concurrency says. */
(function (OW) {
  const T = OW.tables
  const D = T.demo
  const SCENARIOS = D.scenarios
  const REPOS = Object.keys(D.config.repos)
  const LIVE = new Set(T.stages.filter((s) => s.live).map((s) => s.stage))
  const TERMINAL = new Set(T.terminal)
  const EPOCH = Date.UTC(2026, 0, 5, 9, 0, 0)
  const COST = { intake: 0.04, spec: 0.09, build: 0.31, gate: 0, review: 0.12, approve: 0.05 }
  const TOKENS = { intake: 48210, spec: 126540, build: 684300, gate: 0, review: 213870, approve: 81460 }
  const FOLDER_ONLY = 1.5 // seconds a job's folder is there before its job.json is
  const EXTRA = 5000 // jobs added by hand count from here, clear of the scripted ones

  function seeded(seed) {
    let s = seed >>> 0
    return () => {
      s = (s + 0x6d2b79f5) >>> 0
      let t = Math.imul(s ^ (s >>> 15), 1 | s)
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296
    }
  }

  const stamp = (seconds) => new Date(EPOCH + seconds * 1000).toISOString().replace(/\.\d+Z$/, 'Z')
  const slug = (title) => title.replace(/^Demo:\s*/, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').split('-').filter(Boolean).slice(0, 4).join('-')
  const number = (k) => String(k + 1).padStart(3, '0')

  // ---- The schedule: which scenario job k plays, and when it starts -----------

  // The gap after a job: a third of its working time, so about `concurrency` jobs are live.
  const gap = (sc) => Math.max(D.minGapSeconds, sc.steps.reduce((n, s) => n + (LIVE.has(s.stage) ? s.seconds : 0), 0) / D.liveShare)
  const GAPS = SCENARIOS.map(gap)
  const CYCLE = GAPS.reduce((a, b) => a + b, 0)

  // The scenarios play in the tables' order, starting at one the seed picks.
  const scenarioOf = (seed, k) => (k + seed) % SCENARIOS.length

  function startOf(seed, k) {
    const n = SCENARIOS.length
    let at = Math.floor(k / n) * CYCLE
    for (let i = Math.floor(k / n) * n; i < k; i++) at += GAPS[scenarioOf(seed, i)]
    return at
  }

  // The reviewers the factory's route would pick, in its order.
  function route(risk, surfaces, deliverable) {
    const reviewers = { ...D.config.review_routing[risk] }
    for (const s of [...surfaces, ...(D.config.deliverable_surfaces[deliverable] || [])]) Object.assign(reviewers, D.config.surface_reviewers[s])
    return { reviewers, advisory: D.config.advisory_reviewers.filter((r) => r in reviewers) }
  }

  // Job number k of a run: who it is and when each of its stages starts.
  // `extra` is a job added by hand, { n, scenario, start }: it plays the
  // scenario it was given from the second it was given, under a number of its
  // own (x01, x02, ...) so it can never be taken for a scripted one.
  function script(seed, k, extra = null) {
    const rand = seeded(seed * 7919 + k * 104729 + 1)
    const scenario = SCENARIOS[extra ? extra.scenario : scenarioOf(seed, k)]
    const job = scenario.job
    const title = scenario.titles[Math.floor(rand() * scenario.titles.length)]
    const jitter = rand() * 4
    const start = extra ? extra.start : startOf(seed, k) + jitter
    // Each stage a little longer or shorter, the whole run still the scripted length.
    const raw = scenario.steps.map((s) => s.seconds * (0.88 + rand() * 0.24))
    const scale = scenario.steps.reduce((n, s) => n + s.seconds, 0) / raw.reduce((n, s) => n + s, 0)
    const begins = []
    let at = 0
    for (const r of raw) { begins.push(at); at += r * scale }
    const repo = REPOS[Math.floor(rand() * REPOS.length)]
    const deliverable = job.deliverable || 'code'
    return {
      k, id: `${extra ? `x${String(extra.n).padStart(2, '0')}` : number(k)}-${slug(title)}`, title, scenario: scenario.name, steps: scenario.steps, start, begins, repo,
      risk: job.risk, surfaces: job.surfaces, deliverable, rescoped: job.rescoped === true, git: job.git === true,
      reopen: job.reopen === true, splits: REPOS.filter((r) => r !== repo).slice(0, job.splits || 0),
      ...route(job.risk, job.surfaces, deliverable),
    }
  }

  // ---- One job's files ---------------------------------------------------------

  const WHY = 'The change does what the spec says and every review passed, but it alters how saved amounts are '
    + 'rounded. That is a product call, not a code one.'
  const BLOCKED = 'The totals come from the live database and there is no way to read it from here.\n\n'
    + '### Live data request\n1. `select count(*) from results where day >= current_date - 30` on the reporting replica\n'

  // decision.md for a job that needs a human, in the words factory/bin/job and
  // the approver use for each cause. Anything else is a cause nobody can read.
  function escalation(cause, round) {
    const why = cause === 'builder-blocked' ? `The builder is blocked:\n\n${BLOCKED}`
      : cause === 'gate-failed' ? `The gate failed in round ${round}, the last allowed round. See round-${round}/checks.md.\n`
      : cause === 'rounds-exhausted' ? `Review rounds exhausted. Outstanding CHANGES in round-${round}/ from: code.\n`
      : cause === 'merge-failed' ? 'The branch conflicts with main in: calc/round.py\n\n```\nCONFLICT (content): Merge conflict in calc/round.py\n```\n'
      : cause === 'approver' ? `${WHY}\n\n## For the human\nMerge the PR to approve, or say what to change.\n`
      : 'Something stopped the line, and nobody wrote down what.\n'
    return `ESCALATE\n\n${cause === 'approver' ? '## Summary\n- A person should decide\n\n' : ''}## Why\n${why}`
  }
  const blockedBuild = () => `STATUS: BLOCKED\n\n## Summary\n- Blocked: live data needed\n\n## Blocked\n${BLOCKED}`

  // The files job `s` has written by second `t`, or null before its folder exists.
  function jobFiles(s, t) {
    const tau = t - s.start
    if (tau < 0) return null
    const files = new Map()
    if (tau < FOLDER_ONLY) return files // the folder is there a moment before job.json is
    const steps = s.steps
    let i = 0
    while (i < steps.length - 1 && tau >= s.begins[i + 1]) i++
    const names = Object.keys(s.reviewers)

    // Walk the scenario up to now. A finished step has done everything it does;
    // the current one has done what it is far enough into.
    let round = 0
    let limit = D.config.max_rounds
    let cost = 0
    let tokens = 0
    let intake = null // what intake.md says
    let synced = null // what job.json's `intake` says: copied in when the job moves on
    let spec = false
    let built = false
    let blocked = false
    let decision = null
    const rounds = [] // [round - 1] -> { gate, reviews }
    for (let j = 0; j <= i; j++) {
      const step = steps[j]
      const done = j < i
      const into = done ? 1 : (tau - s.begins[j]) / (s.begins[j + 1] - s.begins[j])
      if (step.stage === 'intake') {
        if (into > 0.85) intake = step.decision || 'ACCEPT'
        if (done) synced = intake
      } else if (step.stage === 'spec') {
        spec = done
      } else if (step.stage === 'build') {
        // Back from a person with feedback: `job feedback` allows max_rounds more.
        if (j > 0 && (steps[j - 1].stage === 'needs-human' || steps[j - 1].stage === 'handoff')) limit = round + D.config.max_rounds
        // Back at the bench after a failed gate or a reviewer's CHANGES: a new round. Back from being parked: the same one.
        if (j === 0 || !['build', 'parked'].includes(steps[j - 1].stage)) { round++; built = false; blocked = false }
        rounds[round - 1] = { gate: 'pending', reviews: {} }
        if (into > 0.95 && steps[j + 1].stage !== 'parked') { built = !step.blocked; blocked = step.blocked === true }
      } else if (step.stage === 'gate') {
        if (into > 0.6) rounds[round - 1].gate = step.gate || 'PASS'
      } else if (step.stage === 'review') {
        names.forEach((r, n) => {
          if (into > 0.3 + (0.6 * n) / names.length) rounds[round - 1].reviews[r] = (step.verdicts && step.verdicts[r]) || 'PASS'
        })
      } else if (step.stage === 'approve') {
        if (into > 0.7) decision = step.decision === 'ESCALATE' ? escalation('approver', round) : 'APPROVE\n\n## Summary\n- Every blocking review passed\n'
      } else if (step.stage === 'needs-human') {
        // factory/bin/job writes decision.md for every escalation the approver didn't make.
        if (step.cause !== 'approver') decision = escalation(step.cause, round)
      }
      if (done) cost += step.stage === 'review' ? COST.review * names.length : COST[step.stage] || 0
      if (done) tokens += step.stage === 'review' ? TOKENS.review * names.length : TOKENS[step.stage] || 0
    }
    const stage = steps[i].stage
    const accepted = synced === 'ACCEPT'
    const now = rounds[round - 1] || { gate: 'pending', reviews: {} }
    const gated = rounds.some((r) => r.gate !== 'pending')

    files.set('issue.md', `# ${s.title}\n\nA scripted issue for the Opal Works demo.\n`)
    if (intake) {
      files.set('intake.md', `DECISION: ${intake}\nRISK: ${s.risk}\nSURFACES: ${s.surfaces.join(', ') || 'none'}\n`
        + `RESCOPED: ${s.rescoped ? 'yes' : 'no'}\nDELIVERABLE: ${s.deliverable}\nREPO: ${s.repo}\n\n## Summary\n- ${intake}\n`)
    }
    if (spec) files.set('spec.md', `# ${s.title}\n`)
    if (blocked) files.set('build.md', blockedBuild())
    else if (built || gated) files.set('build.md', 'STATUS: READY\n\n## Summary\n- Built\n')
    if ((built || gated) && s.deliverable !== 'code') {
      files.set('deliverables/01-change.sql', '-- a scripted file for the demo\n')
      if (s.deliverable === 'files') files.set('deliverables/02-check.csv', 'id,ok\n1,yes\n')
    }
    rounds.forEach((r, n) => {
      if (r.gate !== 'pending') files.set(`round-${n + 1}/checks.md`, `GATE: ${r.gate}\n\n## Summary\n- checks.sh ${r.gate === 'PASS' ? 'passed' : 'failed'}\n`)
      for (const [name, verdict] of Object.entries(r.reviews)) {
        files.set(`round-${n + 1}/review-${name}.md`, `VERDICT: ${verdict}\n\n## Summary\n- ${verdict === 'PASS' ? 'Looks right' : 'One thing to fix'}\n`)
      }
    })
    if (decision) files.set('decision.md', decision)

    files.set('job.json', JSON.stringify({
      id: s.id, issue: 101 + s.k, title: s.title, issue_url: null,
      // Git mode has no PR: a person opens one from the branch when the job is handed off.
      pr: gated && s.deliverable !== 'files' && !s.git ? 201 + s.k : null, pr_url: null,
      branch: `factory/${s.id}`, repo: s.repo, worktree: null,
      stage, round, round_limit: limit,
      ...(stage === 'parked' ? { parked: { stage: steps[i - 1].stage, reason: steps[i].reason, at: stamp(s.start + s.begins[i]) } } : {}),
      // `job sync` copies intake.md in when the job moves on, not before.
      intake: synced ? { decision: synced, rescoped: s.rescoped, risk: s.risk, repo: s.repo, surfaces: s.surfaces } : null,
      agents: accepted ? { reviewers: s.reviewers, ...(s.advisory.length ? { advisory: s.advisory } : {}) } : null,
      ...(accepted ? { deliverable: s.deliverable } : {}),
      ...(s.reopen ? { reopened: { at: stamp(s.start - 600) }, ...(s.k >= 4 ? { reopen_of: `${number(s.k - 4)}-an-earlier-job` } : {}) } : {}),
      ...(accepted && s.splits.length ? { split_issues: s.splits.map((repo, n) => ({ repo, issue: 900 + s.k * 2 + n, ref: `#${900 + s.k * 2 + n}`, queued: true })) } : {}),
      gate: now.gate === 'pending' ? null : now.gate,
      reviews: now.reviews,
      cost_usd: Math.round(cost * 100) / 100,
      tokens,
      started: stamp(s.start + FOLDER_ONLY),
      ended: TERMINAL.has(stage) ? stamp(s.start + s.begins[steps.length - 1]) : null,
    }, null, 2))
    return files
  }

  // Every file of the fake factory at second `t`: "jobs/<id>/<file>" -> text.
  // A job's folder goes away `keepSeconds` after it started, as when someone
  // tidies factory/jobs/, so a long run never grows. `extras` are the jobs
  // added by hand; they change nothing about the scripted ones.
  function build(seed, t, extras = []) {
    const files = new Map([['config.json', JSON.stringify(D.config)]])
    const folders = []
    const put = (s) => {
      if (s.start <= t - D.keepSeconds) return
      const own = jobFiles(s, t)
      if (!own) return
      folders.push(s.id)
      for (const [name, text] of own) files.set(`jobs/${s.id}/${name}`, text)
    }
    const n = SCENARIOS.length
    const first = Math.max(0, (Math.floor((t - D.keepSeconds) / CYCLE) - 1) * n)
    for (let k = first; startOf(seed, k) <= t; k++) put(script(seed, k))
    for (const x of extras) put(script(seed, EXTRA + x.n, x))
    return { files, folders }
  }

  const missing = (url) => Object.assign(new Error(`${url}: HTTP 404`), { status: 404 })

  // What a folder holds, as python's http.server lists it: files by name, folders with a slash.
  function listing(built, url) {
    if (url === 'jobs/') return built.folders.map((f) => `${f}/`)
    const names = new Set()
    for (const path of built.files.keys()) {
      if (!path.startsWith(url)) continue
      const rest = path.slice(url.length).split('/')
      names.add(rest.length > 1 ? `${rest[0]}/` : rest[0])
    }
    if (!names.size) throw missing(url)
    return [...names]
  }

  // ---- Taking hold of it (the debug panel) -------------------------------------

  const ROUNDLESS = new Set(['intake', 'needs-info', 'spec', 'needs-decision', 'rejected'])

  // Rewrite one job's files so it is at `stage` (and, in needs-human, there for `cause`), whatever its script says.
  function force(built, id, { stage, cause }, seconds) {
    const key = `jobs/${id}/job.json`
    if (!built.files.has(key)) return
    const job = JSON.parse(built.files.get(key))
    job.stage = stage
    if (stage === 'parked') job.parked = { stage: 'build', reason: 'label removed', at: stamp(seconds) }
    else delete job.parked
    job.ended = TERMINAL.has(stage) ? job.ended || stamp(seconds) : null
    if (!ROUNDLESS.has(stage) && !job.round) job.round = 1
    if (!job.intake) job.intake = { decision: 'ACCEPT', rescoped: false, risk: 'low', repo: job.repo, surfaces: [] }
    if (!job.agents) job.agents = { reviewers: { ...D.config.review_routing.low } }
    if (stage === 'needs-human') {
      built.files.set(`jobs/${id}/decision.md`, escalation(cause || 'unknown', job.round))
      if (cause === 'builder-blocked') built.files.set(`jobs/${id}/build.md`, blockedBuild())
    }
    built.files.set(key, JSON.stringify(job, null, 2))
  }

  // The `source` the data layer reads, in place of the server.
  function createSource({ seed = null, speed = null, freeze = null, at = null } = {}) {
    const run = seed === null ? Math.floor(Math.random() * 1e6) : Math.abs(Math.floor(seed))
    const rate = speed !== null && speed > 0 ? speed : 1
    const from = at !== null && at >= 0 ? at : D.startSeconds
    // The clock: `banked` seconds, plus what has run since it was last started.
    let banked = freeze !== null ? Math.max(0, freeze) : from
    let running = freeze === null ? performance.now() : null
    const seconds = () => banked + (running === null ? 0 : ((performance.now() - running) / 1000) * rate)
    const forced = new Map() // job -> { stage, cause }
    const extras = [] // jobs added by hand: { n, scenario, start }
    let added = 0
    let bays = null // config.json's concurrency, once the debug panel has changed it
    let built = null
    let builtAt = -Infinity
    // One poll reads many files; give them all the same moment.
    const fs = () => {
      if (performance.now() - builtAt > 200) {
        const now = seconds()
        // An added job's folder is tidied away like any other; it is forgotten then.
        for (let i = extras.length - 1; i >= 0; i--) if (extras[i].start <= now - D.keepSeconds) extras.splice(i, 1)
        built = build(run, now, extras)
        if (bays !== null) built.files.set('config.json', JSON.stringify({ ...D.config, concurrency: bays }))
        for (const [id, to] of forced) force(built, id, to, now)
        builtAt = performance.now()
      }
      return built
    }
    const stale = () => { builtAt = -Infinity }
    return {
      seed: run,
      frozen: freeze !== null,
      seconds,
      now: () => EPOCH + seconds() * 1000,
      async text(url) {
        const text = fs().files.get(url)
        if (text === undefined) throw missing(url)
        return text
      },
      async list(url) { return listing(fs(), url) },
      // What the debug panel does to it.
      force(id, to) { if (to) forced.set(id, to); else forced.delete(id); stale() },
      forced: () => new Map(forced),
      pause(on) {
        if (on && running !== null) { banked = seconds(); running = null } else if (!on && running === null) running = performance.now()
        stale()
      },
      get paused() { return running === null },
      step(by) { banked += by; stale() },
      // Add a job that arrives now and plays the scenario called `name`, or
      // with no name the scenarios in turn. -> the scenario's name, or null
      // when there are already as many added jobs as the demo will hold.
      add(name) {
        if (extras.length >= D.maxExtras) return null
        const named = SCENARIOS.findIndex((sc) => sc.name === name)
        const scenario = named !== -1 ? named : added % SCENARIOS.length
        // Its job.json is there at once, so the next poll sees it arrive, even with the clock held.
        extras.push({ n: ++added, scenario, start: seconds() - FOLDER_ONLY })
        stale()
        return SCENARIOS[scenario].name
      },
      extras: () => extras.length,
      // config.json's concurrency: how many bays the island keeps. Given a
      // number, sets it (1 to maxConcurrency). -> what it is now.
      concurrency(wanted) {
        if (Number.isFinite(wanted)) { bays = Math.min(D.maxConcurrency, Math.max(1, Math.round(wanted))); stale() }
        return bays === null ? D.config.concurrency : bays
      },
    }
  }

  OW.demo = { createSource, build, listing, script, jobFiles, startOf, escalation, force, EPOCH, CYCLE }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
