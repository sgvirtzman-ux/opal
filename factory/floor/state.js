/* Opal Works, layer 2: world state.

   Where every product is and who is working on it, derived from the job views
   alone. This is the authority: the renderer only animates toward it. No
   drawing and no DOM.

   Coordinates are isometric tiles: x runs down and to the right of the screen,
   y down and to the left, z up. tables.js lays the island out in map units
   (u across the screen, v down it); toTile() turns one into the other. */
(function (OW) {
  const T = OW.tables

  const toTile = (u, v) => ({ x: u + v, y: v - u })
  const WALL = 0.34 // how thick a district's back walls are, in tiles

  // ---- Geometry: the island, built once from the tables ---------------------

  let built = null

  function geometry() {
    if (built) return built
    const districts = new Map()
    for (const d of T.districts) {
      const c = toTile(d.at[0], d.at[1])
      const rect = { x: c.x - d.size[0] / 2, y: c.y - d.size[1] / 2, w: d.size[0], h: d.size[1] }
      const walls = d.walls || ''
      const [side, f, g] = d.hatch || ['floor', 0.5, 0.5]
      // Where the crew come and go: a hatch in a back wall, or one in the floor.
      const hatch = side === 'x' && walls.includes('x') ? { side, x: rect.x + WALL + 0.45, y: rect.y + f * rect.h }
        : side === 'y' && walls.includes('y') ? { side, x: rect.x + f * rect.w, y: rect.y + WALL + 0.45 }
        : { side: 'floor', x: rect.x + f * rect.w, y: rect.y + (g === undefined ? 0.5 : g) * rect.h }
      districts.set(d.id, {
        id: d.id, name: d.name, hue: d.hue,
        // Where its name is written: under this point of its front edge.
        caption: { x: rect.x + (typeof d.captionAt === 'number' ? d.captionAt : 1) * rect.w, y: rect.y + rect.h },
        litOnly: d.litOnly === true, onlyWhenUsed: d.onlyWhenUsed === true,
        rect, lift: typeof d.lift === 'number' ? d.lift : 0.5,
        walls, wallHeight: walls ? d.wallHeight || 2.2 : 0, hatch,
      })
    }
    const stations = new Map()
    const nodes = new Map()
    const station = (key, table, extra) => {
      const r = districts.get(table.district).rect
      const [fx, fy, fw, fh] = table.area
      const rect = ([ax, ay, aw, ah]) => ({ x: r.x + ax * r.w, y: r.y + ay * r.h, w: aw * r.w, h: ah * r.h })
      const area = rect(table.area)
      const slots = (table.slots || []).map(([sx, sy]) => ({ x: r.x + sx * r.w, y: r.y + sy * r.h }))
      // Where a job past the last bay stands: on the ground beside the district.
      const rack = table.rack ? rect(table.rack) : null
      stations.set(key, { key, district: table.district, area, bays: table.bays === true, slots, rack, spacing: table.spacing || T.product.spacing, stand: table.stand || 0, ...extra })
      nodes.set(key, { x: area.x + area.w / 2, y: area.y + area.h / 2, z: 0, station: true })
    }
    for (const s of T.stages) station(s.stage, s, { column: s.column })
    station('unknown', T.unknown, { column: null })
    for (const [name, [u, v, z]] of Object.entries(T.joints)) nodes.set(name, { ...toTile(u, v), z, station: false })

    const edges = T.edges.map(([a, b, kind]) => {
      const [p, q] = [nodes.get(a), nodes.get(b)]
      return { a, b, kind, length: Math.hypot(p.x - q.x, p.y - q.y) }
    })
    const harbor = {
      name: T.harbor.name,
      bay: T.harbor.bay.map(([u, v]) => toTile(u, v)),
      caption: toTile(T.harbor.caption[0], T.harbor.caption[1]),
      docks: T.harbor.docks.map(([u, v]) => toTile(u, v)),
      exit: toTile(T.harbor.exit[0], T.harbor.exit[1]),
    }

    // The island's outline: a superellipse in map units, so it sits level on the screen.
    const outline = []
    const { at, radius, power } = T.island
    for (let i = 0; i < 72; i++) {
      const a = (i / 72) * Math.PI * 2
      const [c, s] = [Math.cos(a), Math.sin(a)]
      const u = at[0] + radius[0] * Math.sign(c) * Math.abs(c) ** (2 / power)
      const v = at[1] + radius[1] * Math.sign(s) * Math.abs(s) ** (2 / power)
      outline.push(toTile(u, v))
    }
    built = { districts, stations, nodes, edges, harbor, outline, depth: T.island.depth, wall: WALL }
    return built
  }

  // The district under a point, or null on open ground.
  function districtAt(x, y) {
    for (const d of geometry().districts.values()) {
      const r = d.rect
      if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) return d
    }
    return null
  }

  // The height a product rides at there.
  const liftAt = (x, y) => { const d = districtAt(x, y); return d ? d.lift : 0 }

  // ---- Slots ----------------------------------------------------------------

  // Lay `capacity` cells out in an area, as large as they fit up to `spacing`
  // tiles apart. A crowded station shrinks its products; it never hides one.
  // `wide` prefers a long row to a block, where two layouts fit equally well.
  function grid(area, capacity, spacing, wide = false) {
    let best = null
    for (let cols = 1; cols <= capacity; cols++) {
      const rows = Math.ceil(capacity / cols)
      const size = Math.min(spacing, area.w / cols, area.h / rows)
      if (!best || size > best.size + 1e-9 || (wide && size > best.size - 1e-9)) best = { cols, rows, size }
    }
    const cells = []
    for (let i = 0; i < capacity; i++) {
      const col = i % best.cols
      const row = Math.floor(i / best.cols)
      // Centre a short last row.
      const inRow = row === best.rows - 1 ? capacity - row * best.cols : best.cols
      cells.push({
        x: area.x + area.w / 2 + (col - (inRow - 1) / 2) * (area.w / best.cols),
        y: area.y + area.h / 2 + (row - (best.rows - 1) / 2) * (area.h / best.rows),
        scale: best.size / spacing,
      })
    }
    return cells
  }

  // A station's cells: the places the tables name while they are enough, a grid past that.
  function cells(station, capacity) {
    if (station.slots.length && capacity <= station.slots.length) {
      return station.slots.slice(0, capacity).map((s) => ({ x: s.x, y: s.y, scale: 1 }))
    }
    return grid(station.area, capacity, station.spacing)
  }

  // A job keeps its slot while it stays at a station, so products don't shuffle
  // when a neighbour leaves. New arrivals take the lowest free slot.
  function assign(ids, before) {
    const here = new Set(ids)
    const slots = (before || []).map((id) => (here.has(id) ? id : null))
    const placed = new Set(slots.filter(Boolean))
    for (const id of ids) {
      if (placed.has(id)) continue
      const free = slots.indexOf(null)
      if (free === -1) slots.push(id)
      else slots[free] = id
    }
    while (slots.length && slots[slots.length - 1] === null) slots.pop()
    return slots
  }

  // The same for a station with `bays` of them: the first `bays` slots are the
  // bays, and a job keeps its bay. Jobs past the last bay are on the rack, in
  // the order they came, and the first of them takes a bay as soon as one is
  // free. -> [bay 0, ..., bay n-1 (null when free), then the rack].
  function assignBays(ids, before, bays) {
    const slots = assign(ids, before)
    const head = slots.slice(0, bays)
    while (head.length < bays) head.push(null)
    const rack = slots.slice(bays).filter(Boolean)
    for (let i = 0; i < bays && rack.length; i++) if (head[i] === null) head[i] = rack.shift()
    return [...head, ...rack]
  }

  // ---- What a product shows ---------------------------------------------------

  // How many stages a job has cleared, of T.facets: a facet of the gem lights
  // for each. Rework puts a job back at the bench, so its later facets go dark
  // again. A job that waits on a person, or is parked, keeps what it had when it stopped.
  const CLEARED = { intake: 0, 'needs-info': 0, rejected: 0, spec: 1, 'needs-decision': 1, build: 2, gate: 3, review: 4, approve: 5, merging: 6, handoff: 6, merged: 7, delivered: 7 }
  const STOPPED_AT = { 'builder-blocked': 2, 'gate-failed': 3, 'rounds-exhausted': 4, approver: 5, 'merge-failed': 6 }

  function cleared(view) {
    if (view.parked) return CLEARED[view.parked.stage]
    if (view.stage in CLEARED && view.known) return CLEARED[view.stage]
    if (view.cause && view.cause.kind in STOPPED_AT) return STOPPED_AT[view.cause.kind]
    // An escalation nobody could read, or a stage this page doesn't know: go by what the round's files say.
    const v = view.verdicts
    if (!view.round || !v) return 0
    if (v.gate !== 'PASS') return v.gate === 'FAIL' ? 3 : 2
    const blocking = view.reviewers.filter((r) => !view.advisory.includes(r))
    return blocking.length && blocking.every((r) => v.reviews[r] === 'PASS') ? 5 : 4
  }

  // ---- The crew ---------------------------------------------------------------

  const ROLE_AT = new Map(T.crew.roles.map((r) => [r.stage, r]))
  const REVIEWER = new Map(T.reviewers.map((r, i) => [r.name, { ...r, index: i }]))
  const RING = T.crew.ring

  // Fable three stars, Opus two, Sonnet one, Haiku a dot; null when the model's name says none of them.
  function tier(model) {
    const name = String(model || '').toLowerCase()
    for (const [family, stars] of Object.entries(T.crew.tiers)) if (name.includes(family)) return stars
    return null
  }

  // The six lens stations around a turntable, in the reviewers table's order:
  // three down each side, so nobody stands between the viewer and the product.
  // `stand` is where the reviewer stands; the lens is part of the way in from there.
  function ringStations(cell) {
    return T.reviewers.map((r, i) => {
      const [u, v] = RING.stands[i % RING.stands.length]
      const [dx, dy] = [(u + v) * cell.scale, (v - u) * cell.scale]
      return {
        name: r.name, short: r.short, side: u < 0 ? -1 : 1,
        x: cell.x + dx * RING.post, y: cell.y + dy * RING.post,
        stand: { x: cell.x + dx, y: cell.y + dy },
      }
    })
  }

  const verdictOf = (view, name) => (view.verdicts && view.verdicts.round === view.round && view.verdicts.gate === 'PASS'
    ? view.verdicts.reviews[name] || 'pending' : 'pending')

  // Who is at work on a product: one robot for its stage, or one per routed
  // reviewer whose verdict isn't in yet. Nobody otherwise.
  function crewFor(product, view, district) {
    const base = { job: view.id, district: district.id, z: district.lift, scale: product.scale, offDuty: false, toward: { x: product.x, y: product.y } }
    const role = ROLE_AT.get(product.station)
    if (role) {
      return [{
        ...base, key: `${view.id}:${role.role}`, role: role.role, seed: `${role.role}:${view.num}`,
        tier: T.crew.tiers[role.tier], prop: role.prop, motion: role.motion, advisory: false,
        x: product.x + role.post[0] * product.scale, y: product.y + role.post[1] * product.scale,
      }]
    }
    if (product.station !== 'review') return []
    const stations = ringStations(product)
    return view.reviewers.filter((name) => REVIEWER.has(name) && !['PASS', 'CHANGES'].includes(verdictOf(view, name))).map((name) => {
      const r = REVIEWER.get(name)
      const at = stations[r.index].stand
      return {
        ...base, key: `${view.id}:reviewer-${name}`, role: `reviewer-${name}`, reviewer: name, seed: `reviewer-${name}:${view.num}`,
        tier: tier(view.models[name]), prop: r.prop, motion: r.motion, advisory: view.advisory.includes(name),
        x: at.x, y: at.y,
      }
    })
  }

  // ---- The world ------------------------------------------------------------

  // (snapshot, the world before) -> the world now. `prev` only supplies who
  // held which slot; everything else comes from the snapshot.
  function place(snapshot, prev) {
    const geo = geometry()
    const concurrency = snapshot.config.concurrency
    const at = new Map([...geo.stations.keys()].map((k) => [k, []]))
    for (const view of snapshot.jobs) at.get(view.station).push(view.id)

    const slots = {}
    const products = []
    const pads = []
    const crew = []
    const rings = []
    const racks = []
    const used = new Map([...geo.districts.keys()].map((id) => [id, 0]))
    for (const [key, station] of geo.stations) {
      const ids = at.get(key)
      slots[key] = station.bays ? assignBays(ids, prev ? prev.slots[key] : null, concurrency) : assign(ids, prev ? prev.slots[key] : null)
      used.set(station.district, used.get(station.district) + ids.length)
      // A bay per concurrent job, shown even when empty, and never more: a job past the last bay goes on the rack.
      const capacity = station.bays ? concurrency : slots[key].length
      if (!capacity) continue
      const district = geo.districts.get(station.district)
      const racked = station.bays ? slots[key].slice(concurrency) : []
      if (racked.length) {
        // On the rack a job is itself, small: its product, its number and its seals. Its crew and its
        // lens stations are not drawn, so the bays stay the size they are. A rack that is very full
        // shows its products `plain`, without the number and seals that would only run together.
        const row = grid(station.rack, racked.length, T.product.rackSpacing, true)
        // The sign that says how many stands at the head of the row.
        racks.push({ station: key, district: station.district, count: racked.length, x: row[0].x - 0.9, y: row[0].y, z: liftAt(row[0].x - 0.9, row[0].y) })
        row.forEach((cell, i) => {
          const n = cleared(snapshot.byId.get(racked[i]))
          products.push({
            id: racked[i], station: key, district: station.district, slot: concurrency + i, racked: true, plain: cell.scale < T.product.rackPlain,
            x: cell.x, y: cell.y, z: liftAt(cell.x, cell.y), stand: 0.05,
            scale: cell.scale * T.product.rackScale,
            facets: n, raw: n < 2,
          })
        })
      }
      cells(station, capacity).forEach((cell, slot) => {
        const id = slots[key][slot] || null
        const view = id ? snapshot.byId.get(id) : null
        if (station.bays) pads.push({ station: key, district: station.district, slot, x: cell.x, y: cell.y, z: district.lift, scale: cell.scale, free: id === null })
        // One turntable per review bay: a lens station for each reviewer the page
        // knows, staffed only for the ones this job was routed to.
        if (key === 'review') {
          rings.push({
            slot, job: id, x: cell.x, y: cell.y, z: district.lift, scale: cell.scale,
            stations: ringStations(cell).map((s) => {
              const routed = view !== null && view.reviewers.includes(s.name)
              const verdict = routed ? verdictOf(view, s.name) : null
              return { ...s, routed, advisory: routed && view.advisory.includes(s.name), verdict, staffed: routed && verdict !== 'PASS' && verdict !== 'CHANGES' }
            }),
          })
        }
        if (!id) return
        const n = cleared(view)
        const product = {
          id, station: key, district: station.district, slot, racked: false,
          // z is the floor; `stand` is how far above it the bench, belt or turntable holds the product.
          x: cell.x, y: cell.y, z: district.lift, stand: station.stand,
          scale: cell.scale * (view.compact ? T.product.compactScale : 1),
          facets: n, raw: n < 2,
        }
        products.push(product)
        crew.push(...crewFor({ ...product, scale: cell.scale }, view, district))
      })
    }
    products.sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))

    // Spare capacity, shown honestly: a district with nothing to do has its crew off duty.
    for (const o of T.crew.offDuty) {
      const d = geo.districts.get(o.district)
      const role = T.crew.roles.find((r) => r.role === o.role)
      const spots = o.perFreeBay ? o.at.slice(0, pads.filter((p) => p.station === o.idleStage && p.free).length) : at.get(o.idleStage).length ? [] : [o.at]
      spots.forEach(([fx, fy], i) => {
        const [x, y] = [d.rect.x + fx * d.rect.w, d.rect.y + fy * d.rect.h]
        crew.push({
          key: `off:${o.role}:${i}`, job: null, role: o.role, seed: `${o.role}:off-${i}`, district: d.id,
          tier: T.crew.tiers[role.tier], prop: role.prop, motion: o.pose, advisory: false, offDuty: true,
          x, y, z: d.lift, scale: 1, toward: { x: x + 1, y: y + 1 },
        })
      })
    }

    // The people at the edges of the factory: there when a human is involved.
    // The operator is not among them: a job in the Alarm Bay is waiting for a
    // person who hasn't come yet. They walk in when the job is resolved.
    const WHEN = {
      'needs-info': (v) => v.stage === 'needs-info',
      handoff: (v) => v.stage === 'handoff',
      reopen: (v) => v.reopen !== null && v.district === 'receiving',
    }
    const people = []
    for (const p of T.crew.people) {
      const jobs = snapshot.jobs.filter(WHEN[p.when]).map((v) => v.id)
      if (!jobs.length) continue
      const d = geo.districts.get(p.district)
      people.push({ key: `person:${p.who}`, who: p.who, district: d.id, jobs, x: d.rect.x + p.at[0] * d.rect.w, y: d.rect.y + p.at[1] * d.rect.h, z: d.lift })
    }

    // One dock in the harbor per repo, in the repo's color; a plain one when there are no repos.
    const repos = [...snapshot.config.repoColors]
    const docks = geo.harbor.docks.slice(0, Math.max(1, repos.length)).map((p, i) => ({
      x: p.x, y: p.y, repo: repos[i] ? repos[i][0] : null, color: repos[i] ? repos[i][1] : null,
    }))

    const districts = [...geo.districts.values()]
      .filter((d) => !d.onlyWhenUsed || used.get(d.id) > 0)
      .map((d) => ({ ...d, count: used.get(d.id), lit: used.get(d.id) > 0 }))

    // The alarm: who waits for a person, each on a pad slot of its own, and why.
    // Nothing else on the island is allowed to be pink, so this is also what
    // "calm" means: no job here, no alarm anywhere.
    const waiting = slots['needs-human'].filter(Boolean)
    const alarm = {
      waiting,
      causes: Object.fromEntries(waiting.map((id) => { const c = snapshot.byId.get(id).cause; return [id, c ? c.kind : 'unknown'] })),
      calm: waiting.length === 0,
    }
    return { districts, products, pads, slots, crew, rings, racks, people, docks, alarm, byId: new Map(products.map((p) => [p.id, p])) }
  }

  OW.state = { geometry, place, grid, assign, assignBays, liftAt, districtAt, toTile, cleared, tier }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
