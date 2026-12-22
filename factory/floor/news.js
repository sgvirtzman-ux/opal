/* Opal Works: what just happened, in plain words.

   Every event the data layer derives becomes one short sentence ("003 passed
   the gate", "004 needs a human: review rounds exhausted"). The sentences feed
   two things: the ticker at the foot of the page, which shows the last few,
   and the announcer, which hands them to a screen reader one at a time and no
   faster than one every three seconds. When more arrive than it can say, the
   oldest go and are counted ("and 4 more changes"); a job that needs a human
   is said first and never dropped for anything else.

   Pure: no DOM. A job's title and stage come from issue text and job.json,
   which are untrusted; the sentences are only ever shown as text. */
(function (OW) {
  const T = OW.tables
  const DISTRICT = new Map(T.districts.map((d) => [d.id, d.name]))
  const STAGE = new Map(T.stages.map((s) => [s.stage, s]))
  const TITLE_MAX = 60

  const clip = (text) => (text.length > TITLE_MAX ? `${text.slice(0, TITLE_MAX - 1).trimEnd()}…` : text)
  const numOf = (e, view) => (view ? view.num : String(e.job).split('-')[0])
  const round = (view) => (view && view.round ? `: round ${view.round}` : '')

  // Where a parked job picks up again: in the stage it stopped in, with nothing decided in between.
  const RESUMES = {
    intake: 'at intake', spec: 'at its spec', build: 'at the bench', gate: 'at the gate',
    review: 'in review', approve: 'with the approver', merging: 'at the merge',
  }

  // What a move to each stage is called. (e, view, num) -> words
  const MOVES = {
    intake: (e, v, n) => (e.from === 'needs-info' ? `${n}: the author answered` : `${n} is back at intake`),
    'needs-info': (e, v, n) => `${n} has a question for the author`,
    spec: (e, v, n) => (e.from === 'needs-decision' ? `${n}'s spec was sent back for revision`
      : `${n} accepted: on to the ${DISTRICT.get(STAGE.get('spec').district)}`),
    'needs-decision': (e, v, n) => `${n} waits for your decision on its spec`,
    build: (e, v, n) => (e.from === 'spec' ? `${n} is being built`
      : e.from === 'needs-decision' ? `${n}'s spec was approved: being built`
      : e.from === 'gate' ? `${n} goes back to the bench${round(v)}`
      : e.from === 'review' ? `${n} sent back for changes${round(v)}`
      : e.from === 'needs-human' || e.from === 'handoff' ? `${n} is back at work, with feedback`
      : `${n} is back at the bench`),
    gate: (e, v, n) => `${n} is at the gate`,
    review: (e, v, n) => `${n} is in review`,
    approve: (e, v, n) => `${n} is with the approver`,
    merging: (e, v, n) => `${n} approved: merging`,
    'needs-human': (e, v, n) => `${n} needs a human${v && v.cause && v.cause.text ? `: ${v.cause.text}` : ''}`,
    handoff: (e, v, n) => `${n} is ${v && v.flag ? v.flag : 'ready for hand-off'}`,
    merged: (e, v, n) => `${n} merged`,
    delivered: (e, v, n) => `${n} delivered`,
    rejected: (e, v, n) => `${n} rejected`,
    parked: (e, v, n) => `${n} is parked${v && v.parked ? `: ${v.parked.reason}` : ''}`,
  }

  // One event, in plain words; null for the ones that need no saying (a cost
  // that moved, a job that quietly left, a round the move already told of).
  function words(e, view) {
    const n = numOf(e, view)
    if (e.type === 'arrive') {
      if (e.returning) return `${n} came back: a reopened ticket`
      if (e.stage !== 'intake') return `${n} is on the island`
      return view ? `${n} arrived: ${clip(view.title)}` : `${n} arrived`
    }
    if (e.type === 'move' && e.from === 'parked' && RESUMES[e.to]) return `${n}'s ticket is back in the queue: it resumes ${RESUMES[e.to]}`
    if (e.type === 'move') return MOVES[e.to] ? MOVES[e.to](e, view, n) : `${n} moved to a stage this page doesn't know: “${clip(String(e.to))}”`
    if (e.type === 'gate-result') return `${n} ${e.result === 'PASS' ? 'passed' : 'failed'} the gate`
    if (e.type === 'verdict') {
      return `${n}: the ${e.reviewer} reviewer ${e.verdict === 'PASS' ? 'passed it' : 'wants changes'}${e.advisory ? ' (advisory)' : ''}`
    }
    return null
  }

  // A job that needs a human is said first.
  const urgent = (e) => e.type === 'move' && e.to === 'needs-human'

  // What a first look at the island says: how much is on it, and who waits for a person.
  function summary(snapshot) {
    const n = snapshot.jobs.length
    const waiting = snapshot.jobs.filter((v) => v.stage === 'needs-human')
    const head = n ? `Opal Works: ${n} job${n === 1 ? '' : 's'} on the island, ${snapshot.running} running` : 'Opal Works: no jobs on the island'
    return [head, ...waiting.map((v) => MOVES['needs-human'](null, v, v.num))].join('. ')
  }

  // ---- The announcer: one sentence at a time, three seconds apart ----------------

  // say(text) puts a sentence where a screen reader hears it. `later` and
  // `now` are setTimeout and the clock, handed in so a test can drive them.
  function createAnnouncer({ say, gapMs = T.hud.announceGapMs, max = T.hud.announceMax, now = () => Date.now(), later = (fn, ms) => setTimeout(fn, ms) }) {
    const queue = [] // { text, urgent }, in the order to say them
    let dropped = 0
    let lastAt = -Infinity
    let armed = false

    function arm() {
      if (armed) return
      armed = true
      later(() => { armed = false; speak() }, Math.max(0, lastAt + gapMs - now()))
    }

    function speak() {
      if (!queue.length) return
      if (now() - lastAt < gapMs) return arm()
      let text = queue.shift().text
      // The last of a burst also says what was left out, so nothing goes uncounted.
      if (!queue.length && dropped) {
        text = `${text}. And ${dropped} more change${dropped === 1 ? '' : 's'}`
        dropped = 0
      }
      lastAt = now()
      say(text)
      if (queue.length) arm()
    }

    return {
      push(text, { urgent: first = false } = {}) {
        if (!text) return
        if (first) {
          const i = queue.findIndex((q) => !q.urgent)
          queue.splice(i === -1 ? queue.length : i, 0, { text, urgent: true })
        } else queue.push({ text, urgent: false })
        while (queue.length > max) {
          // Give up the oldest that can wait; only when all of them are urgent, the oldest of those.
          const i = queue.findIndex((q) => !q.urgent)
          queue.splice(i === -1 ? 0 : i, 1)
          dropped++
        }
        speak()
      },
      size: () => ({ waiting: queue.length, dropped }),
    }
  }

  // ---- The ticker: the last few, newest last -------------------------------------

  function createTicker({ lines = T.hud.tickerLines } = {}) {
    let shown = []
    return {
      add(text, { urgent: human = false, at = '' } = {}) {
        if (!text) return
        shown.push({ text, urgent: human, at })
        if (shown.length > lines) shown = shown.slice(-lines)
      },
      list: () => shown.map((l) => ({ ...l })),
    }
  }

  OW.news = { words, urgent, summary, createAnnouncer, createTicker }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
