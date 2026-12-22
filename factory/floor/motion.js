/* Opal Works: how a product gets from one station to another.

   Pure planning for layer 3, with no drawing and no DOM: which stages a move
   passes through, which paths that follows on the island, how long it takes,
   and the queue that decides which moves play now and which wait. */
(function (OW) {
  const T = OW.tables
  const TERMINAL = new Set(T.terminal)

  // factory/bin/job's TRANSITIONS, plus `merged` from any unfinished stage (a
  // person can merge a job's PR mid-round).
  function nextStages(stage) {
    const out = T.transitions[stage]
    if (!out) return []
    return out.includes('merged') ? out : [...out, 'merged']
  }

  // The shortest legal walk between two stages, or null when there is none.
  // Never by way of `parked`: any stage can go there and back, so a job that
  // only skipped some stages between two polls would seem to have been parked.
  function stagePath(from, to) {
    if (from === to || TERMINAL.has(from)) return null
    const came = new Map([[from, null]])
    const todo = [from]
    while (todo.length) {
      const stage = todo.shift()
      if (stage === to) {
        const path = []
        for (let s = to; s !== null; s = came.get(s)) path.unshift(s)
        return path
      }
      for (const next of nextStages(stage)) {
        if (!came.has(next) && (next !== 'parked' || to === 'parked')) { came.set(next, stage); todo.push(next) }
      }
    }
    return null
  }

  // The path one stage change follows: a named route, or the shortest way along
  // the belts. The rework rail is only ever a named route.
  const routes = new Map()
  function route(from, to) {
    const key = `${from}>${to}`
    if (routes.has(key)) return routes.get(key)
    const { nodes, edges } = OW.state.geometry()
    let path = T.routes[key] || null
    if (!path && nodes.has(from) && nodes.has(to)) {
      const dist = new Map([[from, 0]])
      const came = new Map()
      const open = new Set([from])
      while (open.size) {
        let at = null
        for (const n of open) if (at === null || dist.get(n) < dist.get(at)) at = n
        open.delete(at)
        if (at === to) break
        for (const e of edges) {
          if (e.kind === 'rail' || (e.a !== at && e.b !== at)) continue
          // A chute only runs downhill into the Scrap Heap, and only for a job that is headed there.
          if (e.kind === 'chute' && (e.a !== at || e.b !== to)) continue
          const other = e.a === at ? e.b : e.a
          const d = dist.get(at) + e.length
          if (!dist.has(other) || d < dist.get(other)) { dist.set(other, d); came.set(other, at); open.add(other) }
        }
      }
      if (dist.has(to)) {
        path = []
        for (let n = to; n !== undefined; n = came.get(n)) path.unshift(n)
      }
    }
    routes.set(key, path)
    return path
  }

  // A move, as legs to play. A move that skipped stages (the tab was throttled,
  // or the server was away) plays at most maxHops of them, then `snap` says to
  // put the product where it belongs. null: no way to walk it, so just place it.
  function plan(from, to) {
    const stages = stagePath(from, to)
    if (!stages) return null
    const hops = stages.length - 1
    const played = Math.min(hops, T.timing.maxHops)
    const legs = []
    for (let i = 0; i < played; i++) {
      const leg = route(stages[i], stages[i + 1])
      if (!leg) return null
      legs.push(leg)
    }
    return { stages, hops, legs, snap: hops > played }
  }

  // The chutes a walk through these nodes slides down, in order, as `a>b`: the flumes it lights.
  function chutes(names) {
    const { edges } = OW.state.geometry()
    const out = []
    for (let i = 1; i < names.length; i++) {
      if (edges.some((e) => e.kind === 'chute' && e.a === names[i - 1] && e.b === names[i])) out.push(names[i - 1] + '>' + names[i])
    }
    return out
  }

  // A new job comes down the tube from the tracker to the Receiving Dock.
  const arrival = () => ({ stages: ['intake'], hops: 1, legs: [['tube', 'intake']], snap: false })

  function duration(tiles, hops) {
    const t = T.timing
    const ms = Math.min(t.maxTransitMs, Math.max(t.minTransitMs, (tiles / t.tilesPerSecond) * 1000))
    return hops > 1 ? ms / t.catchUpSpeed : ms
  }

  // ---- The queue ------------------------------------------------------------

  // At most `maxActive` transits play at once; the rest wait their turn. One
  // that has waited past `maxAgeMs` is skipped, and its product is simply put
  // where it belongs. A job has one waiting move at most: a newer one replaces
  // its destination. An escalation jumps the queue, and doesn't wait for a
  // free place either: the rescue plays whatever else is going on.
  function createQueue({ maxActive = T.timing.maxActive, maxAgeMs = T.timing.maxAgeMs } = {}) {
    let waiting = []
    const active = new Map()
    const urgent = (item) => item.to === 'needs-human'

    return {
      push(item, now) {
        const i = waiting.findIndex((w) => w.job === item.job)
        if (i !== -1) {
          // Still waiting for its turn: same place in line, same wait so far, new destination.
          const [queued] = waiting.splice(i, 1)
          if (queued.from === item.to) return // there and back again: nothing to show
          item = { ...queued, to: item.to }
          if (!urgent(item)) return void waiting.splice(i, 0, item)
        } else {
          item = { ...item, from: active.has(item.job) ? active.get(item.job).to : item.from, at: now }
          if (!urgent(item)) return void waiting.push(item)
        }
        const first = waiting.findIndex((w) => !urgent(w))
        waiting.splice(first === -1 ? waiting.length : first, 0, item)
      },
      // -> the moves to start now and the ones given up on.
      tick(now) {
        const started = []
        const skipped = []
        const still = []
        for (const item of waiting) {
          if (now - item.at > maxAgeMs) skipped.push(item)
          else if (!active.has(item.job) && (urgent(item) || active.size < maxActive)) { active.set(item.job, item); started.push(item) }
          else still.push(item)
        }
        waiting = still
        return { started, skipped }
      },
      finish(job) { active.delete(job) },
      drop(job) {
        active.delete(job)
        waiting = waiting.filter((w) => w.job !== job)
      },
      clear() {
        waiting = []
        active.clear()
      },
      state: (job) => (active.has(job) ? 'active' : waiting.some((w) => w.job === job) ? 'waiting' : null),
      size: () => ({ waiting: waiting.length, active: active.size }),
    }
  }

  OW.motion = { stagePath, route, plan, chutes, arrival, duration, createQueue }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
