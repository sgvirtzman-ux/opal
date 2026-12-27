/* Opal Works, layer 1: data.

   Polls the job files the way the board does (the jobs/ listing, each
   jobs/<id>/job.json, a job's round-N/ files), turns each job into a plain
   view, and derives events by diffing one poll against the last. No drawing and
   no DOM in here: the files come through a `source` with two reads,
   text(url) and list(url), so the demo can stand in for the server and the
   tests can run this file on its own.

   A read that fails with an HTTP status means "not there (yet)", as on the
   board. A read that fails with no status means the server is gone: the poll
   fails as a whole and the last good snapshot stands. */
(function (OW) {
  const T = OW.tables
  const STAGES = new Map(T.stages.map((s) => [s.stage, s]))
  const DISTRICTS = new Map(T.districts.map((d) => [d.id, d]))
  const DONE = new Set(T.stages.filter((s) => s.done).map((s) => s.stage))
  const LIVE = new Set(T.stages.filter((s) => s.live).map((s) => s.stage))
  const SHORT = Object.fromEntries(T.reviewers.map((r) => [r.name, r.short]))
  const KINDS = ['code', 'files', 'both']
  const RISKS = ['low', 'medium', 'high']
  const DECIDING = new Set(['approve', 'merging', 'needs-human', 'handoff'])
  const NO_FILES_YET = new Set(['intake', 'needs-info', 'spec', 'needs-decision', 'rejected'])
  const DAY_MS = 86400000
  const MAX_ROUNDS = 30

  // An unexpected shape is worth one console warning per kind, never a stopped page.
  const warned = new Set()
  function warn(kind, detail) {
    if (warned.has(kind)) return
    warned.add(kind)
    console.warn(`Opal Works: ${kind}`, detail === undefined ? '' : detail)
  }

  // ---- Reading the factory's files -----------------------------------------

  const firstLine = (text) => (text === null || text === undefined ? null : String(text).split('\n')[0].trim())

  function verdictOf(line) {
    if (line === null) return 'pending'
    const m = line.match(/^(?:VERDICT|GATE):\s*(PASS|CHANGES|FAIL)$/)
    return m ? m[1] : 'invalid'
  }

  // The KEY: value lines a file opens with (intake.md, checks.md).
  function header(text) {
    const out = {}
    for (const line of String(text || '').replace(/\r/g, '').split('\n')) {
      const m = line.match(/^([A-Z-]+):\s*(.*)$/)
      if (!m) break
      out[m[1]] = m[2].trim()
    }
    return out
  }

  function section(text, name) {
    const lines = String(text || '').replace(/\r/g, '').split('\n')
    const start = lines.findIndex((l) => l.trim() === `## ${name}`)
    if (start === -1) return null
    let end = start + 1
    while (end < lines.length && !/^#{1,2}\s/.test(lines[end])) end++
    return lines.slice(start + 1, end).join('\n').trim()
  }

  // Why a job needs a human, from the words factory/bin/job and the approver
  // write. Anything unreadable is `unknown`, and the world shows a plain jam.
  const CAUSES = {
    'builder-blocked': 'the builder is blocked',
    'gate-failed': 'the gate failed on the last round',
    'rounds-exhausted': 'review rounds exhausted',
    'merge-failed': 'the merge failed',
    approver: 'the approver escalated',
  }
  const MERGE_FAILED = /^(The branch conflicts with|git couldn't merge|The merge failed|The gate failed after syncing|The deliverables changed after|Handing the files over failed)/
  const LIVE_DATA = /^###\s+Live data request\s*$/m

  function escalationCause(decision, build) {
    const why = section(decision, 'Why') || ''
    let kind = null
    if (/^The builder is blocked/.test(why) || (!why && firstLine(build) === 'STATUS: BLOCKED')) kind = 'builder-blocked'
    else if (/^The gate failed in round/.test(why)) kind = 'gate-failed'
    else if (/^Review rounds exhausted/.test(why)) kind = 'rounds-exhausted'
    else if (MERGE_FAILED.test(why)) kind = 'merge-failed'
    else if (firstLine(decision) === 'ESCALATE' && section(decision, 'For the human') !== null) kind = 'approver'
    if (!kind) return { kind: 'unknown', text: null, keyNeeded: false }
    const texts = String(decision || '').replace(/\r/g, '') + '\n' + String(build || '').replace(/\r/g, '')
    return { kind, text: CAUSES[kind], keyNeeded: kind === 'builder-blocked' && LIVE_DATA.test(texts) }
  }

  // ---- config.json ----------------------------------------------------------

  const days = (v) => (typeof v === 'number' && v >= 0 ? v : null)
  const count = (v, fallback) => (Number.isInteger(v) && v > 0 ? v : fallback)

  function hashColor(name) {
    let h = 0
    for (const c of name) h = (h * 31 + c.codePointAt(0)) >>> 0
    return `hsl(${h % 360} 70% 72%)`
  }

  function defaultConfig() {
    return { concurrency: 3, maxRounds: 3, doneDays: { compact: null, hide: null }, repoColors: new Map() }
  }

  // Only keys the factory already has. Repo colors follow the board: config
  // `repos` order unless a repo sets its own `color`, then a hash of the name.
  function readConfig(raw, isColor) {
    const repos = raw.repos && typeof raw.repos === 'object' ? raw.repos : {}
    return {
      concurrency: count(raw.concurrency, 3),
      maxRounds: count(raw.max_rounds, 3),
      doneDays: { compact: days(raw.done_compact_days), hide: days(raw.done_hide_days) },
      repoColors: new Map(Object.entries(repos).map(([name, r], n) => {
        const own = r && typeof r.color === 'string' && isColor(r.color) ? r.color : null
        return [name, own || T.repoColors[n] || hashColor(name)]
      })),
    }
  }

  const repoColor = (config, name) => config.repoColors.get(name) || hashColor(name)

  // ---- One job, as the world sees it ----------------------------------------

  // The example jobs keep their issue and PR numbers but have no URLs. A URL
  // comes from the tracker, so only a web address becomes a link.
  const webUrl = (url) => (typeof url === 'string' && /^https?:\/\//i.test(url) ? url : null)

  function links(job) {
    const out = [{ text: job.issue_ref ? `issue ${job.issue_ref}` : `issue #${job.issue}`, url: webUrl(job.issue_url) }]
    // tracker.subtasks (Jira or Linear): the sub-task the job is tracked on, when it isn't the issue itself.
    if (job.ticket && job.ticket !== job.issue) out.push({ text: `sub-task ${job.ticket_ref}`, url: webUrl(job.ticket_url) })
    if (job.pr) out.push({ text: `PR #${job.pr}`, url: webUrl(job.pr_url) })
    return out
  }

  // The board's card flag and hint, as text.
  function flag(stage, kind) {
    if (stage === 'handoff') return kind === 'files' ? 'ready for handoff' : kind === 'both' ? 'ready for PR + handoff' : 'ready for PR'
    if (stage === 'needs-decision') return 'decision needed'
    if (stage === 'needs-human') return 'your call'
    if (stage === 'needs-info') return 'asked author'
    if (stage === 'parked') return 'parked'
    if (stage === 'rejected') return 'rejected'
    return null
  }

  function hint(job, stage, kind, parked) {
    if (stage === 'needs-decision') return ['approve the spec or send it back', '/factory <anything>']
    if (parked) return [`${parked.reason}; resumes from ${parked.stage}`, 'once the ticket is open and labeled again: /factory run', 'or reject it: /factory <anything>']
    if (stage !== 'needs-human' && stage !== 'handoff') return []
    const first = stage === 'handoff' && kind === 'files' ? 'run the files on the ticket, then close it'
      : stage === 'handoff' && kind === 'both' ? `run the files, then merge ${job.pr ? `PR #${job.pr}` : job.branch}`
      : stage === 'handoff' ? `open a PR from ${job.branch} and merge it`
      : job.pr ? `merge PR #${job.pr} to approve` : null
    return [first, 'or give feedback: /factory <anything>'].filter(Boolean)
  }

  // Where a parked job stopped and why (job.json `parked`); null for any other job.
  function parkedFrom(job, stage) {
    if (stage !== 'parked') return null
    const p = job.parked && typeof job.parked === 'object' ? job.parked : {}
    if (LIVE.has(p.stage)) return { stage: p.stage, reason: String(p.reason) }
    warn('a parked job with no stage to resume from', job.id)
    return null
  }

  // A job for a reopened ticket arrives by the return truck, not the tube.
  function reopen(job) {
    if (job.reopen_of) return `reopen of ${String(job.reopen_of).split('-')[0]}`
    if (job.refiled_from) return `reopen of ${job.refiled_from.ref}`
    return job.reopened ? 'reopened' : null
  }

  // A job "has a count" when job.json carries a finite `tokens`; jobs finished before tokens were recorded don't.
  const tokensOf = (job) => (Number.isFinite(job.tokens) ? job.tokens : null)

  function normalize(folder, job, config, nowMs) {
    if (job.id !== folder) warn('a job.json whose id is not its folder name', folder)
    const stage = String(job.stage)
    const known = STAGES.has(stage)
    const table = known ? STAGES.get(stage) : T.unknown
    const intake = job.intake && typeof job.intake === 'object' ? job.intake : {}
    const wanted = job.deliverable || intake.deliverable || 'code'
    const kind = KINDS.includes(wanted) ? wanted : 'code'
    if (kind !== wanted) warn('a deliverable that is not code, files or both', wanted)
    const agents = job.agents && typeof job.agents === 'object' ? job.agents : {}
    const models = agents.reviewers && typeof agents.reviewers === 'object' ? agents.reviewers : {}
    const reviewers = Object.keys(models)
    const round = Number.isInteger(job.round) && job.round > 0 ? job.round : 0
    const [num, ...slug] = folder.split('-')
    const ended = DONE.has(stage) && job.ended ? (nowMs - new Date(job.ended)) / DAY_MS : NaN
    const age = Number.isNaN(ended) ? null : ended
    const parked = parkedFrom(job, stage)
    return {
      id: folder, num, slug: slug.join('-'),
      title: typeof job.title === 'string' && job.title ? job.title : folder,
      stage, known,
      station: known ? stage : 'unknown',
      district: table.district,
      districtName: DISTRICTS.get(table.district).name,
      column: known ? table.column : null,
      live: LIVE.has(stage),
      done: DONE.has(stage),
      round,
      roundLimit: count(job.round_limit, config.maxRounds),
      kind,
      risk: RISKS.includes(intake.risk) ? intake.risk : null,
      surfaces: Array.isArray(intake.surfaces) ? intake.surfaces.map(String) : [],
      rescoped: intake.rescoped === true,
      repo: typeof job.repo === 'string' && job.repo ? job.repo : null,
      repoColor: typeof job.repo === 'string' && job.repo ? repoColor(config, job.repo) : null,
      cost: Number.isFinite(job.cost_usd) ? job.cost_usd : null,
      status: job.usage_status,
      runtime: runtimeHistory(job),
      tokens: tokensOf(job),
      started: job.started || null,
      ended: job.ended || null,
      age,
      // A rejected job never got built, so it starts compact; other finished jobs after done_compact_days.
      compact: stage === 'rejected' || (age !== null && config.doneDays.compact !== null && age >= config.doneDays.compact),
      reviewers, models,
      advisory: Array.isArray(agents.advisory) ? agents.advisory.filter((r) => reviewers.includes(r)) : [],
      links: links(job),
      flag: flag(stage, kind),
      hint: hint(job, stage, kind, parked),
      parked,
      reopen: reopen(job),
      // The other repos' parts of an issue that spans repos: one small parcel each, in that repo's color.
      splits: Array.isArray(job.split_issues) ? job.split_issues.length : 0,
      splitColors: (Array.isArray(job.split_issues) ? job.split_issues : [])
        .map((part) => (part && typeof part.repo === 'string' && part.repo ? repoColor(config, part.repo) : null)),
      pr: job.pr || null,
      branch: job.branch || null,
      rounds: null,
      verdicts: null,
      decision: null,
      cause: null,
      filesCount: null,
    }
  }

  // The verdicts job.json carries for the current round: what `job sync` last
  // saw. Used where the round's files aren't read (a compact job).
  function verdictsFromJob(view, job) {
    const gate = job.gate === 'PASS' || job.gate === 'FAIL' ? job.gate : 'pending'
    const reviews = {}
    if (gate === 'PASS') {
      for (const r of view.reviewers) {
        const v = job.reviews && job.reviews[r]
        reviews[r] = v === 'PASS' || v === 'CHANGES' ? v : v === 'invalid' ? 'invalid' : 'pending'
      }
    }
    return { round: view.round, gate, reviews }
  }

  function elapsed(view, nowMs) {
    const end = view.ended ? new Date(view.ended).getTime() : nowMs
    const min = Math.max(0, Math.floor((end - new Date(view.started).getTime()) / 60000))
    if (Number.isNaN(min)) return null
    return min >= 60 ? `${Math.floor(min / 60)}h${String(min % 60).padStart(2, '0')}m` : `${min}m`
  }

  // A token count for display: exact under 1,000, then one decimal with k, M or B,
  // rounded half up in integers so it reads the same as `job summary` and the board.
  function shortTokens(n) {
    if (n < 1000) return String(n)
    for (const [unit, suffix] of [[1e3, 'k'], [1e6, 'M'], [1e9, 'B']]) {
      const tenths = Math.floor((n + unit / 20) / (unit / 10))
      if (tenths < 10000 || suffix === 'B') return `${Math.floor(tenths / 10)}.${tenths % 10}${suffix}`
    }
  }

  // `14.4k tokens / $1.23`, or the cost alone for a job with no count.
  function spend(cost, tokens, status) {
    if (status === 'unavailable' || (status === 'partial' && !cost && !tokens)) return 'unavailable'
    const money = !Number.isFinite(cost) || (status === 'partial' && !cost) ? 'unavailable'
      : cost > 0 && cost < 0.005 ? '<$0.01' : '$' + cost.toFixed(2)
    const counts = Number.isFinite(tokens) ? shortTokens(tokens) + ' tokens / ' : ''
    return counts + money + (status === 'partial' ? ' (partial)' : '')
  }

  function runtimeHistory(job) {
    const stages = job.stages || []
    if (new Set(stages.map((s) => s.runtime)).size <= 1) return job.runtime || 'claude'
    return stages.map((s) => s.stage + (s.round || '') + '=' + s.runtime).join(' · ')
  }

  function coverage(jobs) {
    return jobs.some((j) => ['partial', 'unavailable'].includes(j.usage_status)) ? 'partial' : null
  }

  // ---- Events: one poll against the last ------------------------------------

  function verdictEvents(view, before, after, out) {
    const gateBefore = before ? before.gate : 'pending'
    if (after.gate !== gateBefore && (after.gate === 'PASS' || after.gate === 'FAIL')) {
      out.push({ type: 'gate-result', job: view.id, round: after.round, result: after.gate })
    }
    for (const [reviewer, verdict] of Object.entries(after.reviews)) {
      const was = before && before.reviews[reviewer] !== undefined ? before.reviews[reviewer] : 'pending'
      if (verdict !== was && (verdict === 'PASS' || verdict === 'CHANGES')) {
        out.push({ type: 'verdict', job: view.id, round: after.round, reviewer, verdict, advisory: view.advisory.includes(reviewer) })
      }
    }
  }

  function diff(prev, next) {
    const events = []
    for (const v of next.jobs) {
      const p = prev.byId.get(v.id)
      if (!p) {
        events.push({ type: 'arrive', job: v.id, stage: v.stage, returning: v.reopen !== null })
        continue
      }
      if (v.rounds && p.rounds) {
        for (const after of v.rounds) verdictEvents(v, p.rounds[after.round - 1] || null, after, events)
      } else if (v.verdicts) {
        verdictEvents(v, p.verdicts && p.verdicts.round === v.verdicts.round ? p.verdicts : null, v.verdicts, events)
      }
      if (v.decision && v.decision !== p.decision) events.push({ type: 'decision', job: v.id, decision: v.decision })
      if (v.stage !== p.stage) events.push({ type: 'move', job: v.id, from: p.stage, to: v.stage })
      if (v.round > p.round) events.push({ type: 'new-round', job: v.id, round: v.round })
      if (v.cost !== null && v.cost !== p.cost) events.push({ type: 'coin', job: v.id, from: p.cost, to: v.cost })
    }
    for (const p of prev.jobs) {
      if (!next.byId.has(p.id)) events.push({ type: 'leave', job: p.id, aged: next.hiddenIds.has(p.id) })
    }
    for (const e of events) e.at = next.at
    return events
  }

  // ---- The store ------------------------------------------------------------

  function createStore({ source, now = () => Date.now(), isColor = () => false }) {
    let config = defaultConfig()
    let last = null // the last good snapshot
    let lastRaw = new Map() // folder -> the last job.json that parsed
    let inflight = null
    let seq = 0
    const roundCache = new Map() // "<job>/<n>" -> verdicts of a settled round
    const decisionCache = new Map() // "<job>/<stage>/<round>" -> decision.md, read once

    // null when the file isn't there (yet); a dead server throws.
    async function optional(url) {
      try { return await source.text(url) } catch (err) {
        if (err && err.status) return null
        throw err
      }
    }

    async function loadConfig() {
      const text = await optional('config.json')
      try { config = readConfig(JSON.parse(text), isColor) } catch { /* keep the last one */ }
    }

    // factory/bin/job writes each jobs/<id>/job.json. Say why when the folder
    // can't be read, rather than show an empty island that looks like "no jobs".
    async function loadJobs() {
      let names
      try { names = await source.list('jobs/') } catch (err) {
        if (err && err.status === 404) {
          throw new Error('No jobs/ folder next to this page: no job has started yet, or the server is '
            + 'running in a different folder than the factory\'s')
        }
        throw err
      }
      const folders = names.filter((h) => h.endsWith('/')).map((h) => h.slice(0, -1)).sort()
      const loaded = await Promise.all(folders.map(async (folder) => {
        // A job folder can exist for a moment before its job.json does; skip it until then.
        const text = await optional(`jobs/${folder}/job.json`)
        if (text === null) return null
        let job
        try { job = JSON.parse(text) } catch {
          // Caught mid-write: the job is where it was a poll ago.
          warn('a job.json that is not JSON', folder)
          job = lastRaw.get(folder) || null
        }
        if (job === null || typeof job !== 'object' || Array.isArray(job)) {
          if (job !== null) warn('a job.json that is not an object', folder)
          return null
        }
        return { folder, job }
      }))
      const jobs = loaded.filter(Boolean)
      lastRaw = new Map(jobs.map((j) => [j.folder, j.job]))
      return jobs
    }

    // A round's verdicts come from its files: the gate first, then each routed reviewer.
    async function roundVerdicts(view, n) {
      const key = `${view.id}/${n}`
      if (roundCache.has(key)) return roundCache.get(key)
      const dir = `jobs/${view.id}/round-${n}/`
      const v = { round: n, gate: verdictOf(firstLine(await optional(dir + 'checks.md'))), reviews: {} }
      if (v.gate === 'PASS') {
        await Promise.all(view.reviewers.map(async (r) => {
          v.reviews[r] = verdictOf(firstLine(await optional(`${dir}review-${r}.md`)))
        }))
      }
      const settled = v.gate === 'FAIL'
        || (v.gate === 'PASS' && Object.values(v.reviews).every((x) => x === 'PASS' || x === 'CHANGES'))
      if (settled && n < view.round) roundCache.set(key, v)
      return v
    }

    // intake.md, only until `job sync` has copied it into job.json.
    async function intakeFallback(view) {
      const h = header(await optional(`jobs/${view.id}/intake.md`))
      if (!h.DECISION) return
      if (RISKS.includes(h.RISK)) view.risk = h.RISK
      view.surfaces = (h.SURFACES || '').split(',').map((s) => s.trim()).filter((s) => s && s !== 'none')
      view.rescoped = h.RESCOPED === 'yes'
      const kind = (h.DELIVERABLE || '').toLowerCase()
      if (KINDS.includes(kind)) view.kind = kind
      if (!view.repo && h.REPO) {
        view.repo = h.REPO
        view.repoColor = repoColor(config, h.REPO)
      }
    }

    async function decision(view) {
      const key = `${view.id}/${view.stage}/${view.round}`
      let d = decisionCache.get(key)
      if (!d) {
        const text = await optional(`jobs/${view.id}/decision.md`)
        if (text === null) return
        d = { decision: firstLine(text) || null, cause: null }
        if (view.stage === 'needs-human') d.cause = escalationCause(text, await optional(`jobs/${view.id}/build.md`))
        // While the approver is still at it the file can change; after that it's settled.
        if (view.stage !== 'approve') decisionCache.set(key, d)
      }
      view.decision = d.decision
      view.cause = d.cause
    }

    async function filesCount(view) {
      try {
        return (await source.list(`jobs/${view.id}/deliverables/`)).filter((h) => !h.endsWith('/')).length
      } catch (err) {
        if (err && err.status) return null
        throw err
      }
    }

    async function detail(view, job) {
      const work = []
      if (!job.intake && !view.done) work.push(intakeFallback(view))
      if (!view.compact && view.round) {
        const rounds = Math.min(view.round, MAX_ROUNDS)
        if (rounds < view.round) warn('a job with more rounds than the world reads', view.id)
        work.push(Promise.all(Array.from({ length: rounds }, (_, i) => roundVerdicts(view, i + 1))).then((all) => {
          view.rounds = all
          view.verdicts = all[all.length - 1]
        }))
      } else {
        view.verdicts = verdictsFromJob(view, job)
      }
      // A parked job has the files of the stage it stopped in.
      const stage = view.parked ? view.parked.stage : view.stage
      if (DECIDING.has(stage)) work.push(decision(view))
      // Back at work: whatever was decided before is history, and the next decision.md is read afresh.
      else for (const key of decisionCache.keys()) if (key.startsWith(`${view.id}/`)) decisionCache.delete(key)
      if (view.kind !== 'code' && !NO_FILES_YET.has(stage)) {
        work.push(filesCount(view).then((n) => { view.filesCount = n }))
      }
      await Promise.all(work)
    }

    function prune(cache, ids) {
      for (const key of cache.keys()) if (!ids.has(key.split('/')[0])) cache.delete(key)
    }

    async function snapshot(raw) {
      const at = now()
      const problems = []
      const hiddenIds = new Set()
      const shown = []
      for (const { folder, job } of raw) {
        const view = normalize(folder, job, config, at)
        if (!view.known) problems.push(`Job ${view.id} has unknown stage "${view.stage}"`)
        // Past done_hide_days a finished job leaves the island; it is counted, not lost.
        if (view.age !== null && config.doneDays.hide !== null && view.age >= config.doneDays.hide) hiddenIds.add(folder)
        else shown.push({ view, job })
      }
      await Promise.all(shown.map(({ view, job }) => detail(view, job)))
      const ids = new Set(raw.map((r) => r.folder))
      prune(roundCache, ids)
      prune(decisionCache, ids)
      const jobs = shown.map((s) => s.view)
      const counts = raw.map((r) => tokensOf(r.job)).filter((t) => t !== null)
      return {
        at, jobs,
        byId: new Map(jobs.map((v) => [v.id, v])),
        problems,
        hidden: hiddenIds.size, hiddenIds,
        hideDays: config.doneDays.hide,
        config,
        running: jobs.filter((v) => v.live).length,
        // Every job's cost, hidden ones too, as on the board's footer.
        status: coverage(raw.map((r) => r.job)),
        cost: raw.reduce((sum, r) => sum + (Number(r.job.cost_usd) || 0), 0),
        // The same jobs' token counts, of those that have one; null when none does.
        tokens: counts.length ? counts.reduce((sum, t) => sum + t, 0) : null,
      }
    }

    async function run() {
      const first = last === null
      try {
        const [raw] = await Promise.all([loadJobs(), loadConfig()])
        const next = await snapshot(raw)
        const events = first ? [] : diff(last, next)
        last = next
        return { ok: true, seq: ++seq, first, snapshot: next, events }
      } catch (err) {
        // A failed poll never throws away the last state.
        return { ok: false, seq: ++seq, first, snapshot: last, events: [], error: err && err.message ? err.message : String(err) }
      }
    }

    return {
      // One poll at a time: a second call while one is in flight gets the same result.
      poll() {
        if (!inflight) inflight = run().finally(() => { inflight = null })
        return inflight
      },
      now,
      get snapshot() { return last },
      cacheSizes: () => ({ rounds: roundCache.size, decisions: decisionCache.size }),
    }
  }

  OW.data = {
    createStore, diff, normalize, readConfig, defaultConfig, hashColor, repoColor,
    verdictOf, header, section, escalationCause, elapsed, firstLine, shortTokens, spend,
    SHORT, STAGES, DONE, LIVE, CAUSES,
  }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
