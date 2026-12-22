/* Opal Works: the scenery. The island, the water, the paths and the districts.

   Every district is a cutaway room: a platform, back walls with a round window
   and a crew hatch, and the few machines that say what happens there. It is
   all drawn by code with the art kit, once per layout and per variant (lit and
   dim), into offscreen canvases the renderer fades between.

   The scrap flumes are the exception: they bake dim in both variants, so no
   district's light ever lights one. Each is lit on its own, by use, while a
   job slides down it: bake() with `flume` draws that flume lit and nothing
   else, cut away wherever the scenery stands in front of it, for the renderer
   to fade in over the rest.

   bake() also tells the renderer what it needs to draw the moving things in
   the right order: the walls and towers a product can pass behind, the area
   each district lights, and where the belts run.

   Original art only: flat blocks and drums, no outlines, no borrowed shapes. */
(function (OW) {
  const A = OW.art
  const { C, mix, alpha, rr, clamp } = A
  const T = OW.tables
  const SANS = '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
  const FLOOR = mix(C.line, C.lifted, 0.45)
  const STEEL = C.lifted
  const RAMP = 0.9 // tiles of slope where a belt climbs onto a platform
  const DOOR = { w: 1.5, h: 1.75 }
  const WARM = mix(C.amber, C.white, 0.25)
  const GATE = { half: 1.42, top: 3.05 } // the arch: how far its pillars stand from the belt, and how tall they are

  // ---- The plan: how the paths meet the districts ------------------------------

  let planned = null

  // Where a segment from p (inside r) toward q leaves r, and through which side.
  function leave(p, q, r) {
    const [dx, dy] = [q.x - p.x, q.y - p.y]
    let best = { t: 1, side: null }
    const hit = (t, side) => { if (t >= 0 && t < best.t) best = { t, side } }
    if (dx > 0) hit((r.x + r.w - p.x) / dx, 'x1')
    if (dx < 0) hit((r.x - p.x) / dx, 'x0')
    if (dy > 0) hit((r.y + r.h - p.y) / dy, 'y1')
    if (dy < 0) hit((r.y - p.y) / dy, 'y0')
    return best
  }

  function plan() {
    if (planned) return planned
    const geo = OW.state.geometry()
    const home = (name) => { const s = geo.stations.get(name); return s ? geo.districts.get(s.district) : null }
    const doors = new Map([...geo.districts.keys()].map((id) => [id, { x: [], y: [] }]))
    const pieces = []
    for (const e of geo.edges) {
      const [p, q] = [geo.nodes.get(e.a), geo.nodes.get(e.b)]
      const [da, db] = [home(e.a), home(e.b)]
      const at = (t) => ({ x: p.x + (q.x - p.x) * t, y: p.y + (q.y - p.y) * t, z: p.z + (q.z - p.z) * t })
      if (da && db && da.id === db.id) { pieces.push({ ...e, from: at(0), to: at(1), inside: da.id, lift: da.lift }); continue }
      const grounded = e.kind !== 'rail' && e.kind !== 'tube'
      let [ta, tb] = [0, 1]
      const cut = (d, side, point) => {
        // A path that leaves through a back wall needs a doorway in it.
        if (!grounded) return
        if (side === 'x0' && d.walls.includes('x')) doors.get(d.id).x.push(point.y)
        if (side === 'y0' && d.walls.includes('y')) doors.get(d.id).y.push(point.x)
      }
      if (da) { const out = leave(p, q, da.rect); ta = out.t; cut(da, out.side, at(ta)) }
      if (db) { const out = leave(q, p, db.rect); tb = 1 - out.t; cut(db, out.side, at(tb)) }
      if (da && ta > 0) pieces.push({ ...e, from: at(0), to: at(ta), inside: da.id, lift: da.lift })
      if (tb > ta) pieces.push({ ...e, from: at(ta), to: at(tb), inside: null, lifts: [da ? da.lift : 0, db ? db.lift : 0] })
      if (db && tb < 1) pieces.push({ ...e, from: at(tb), to: at(1), inside: db.id, lift: db.lift })
    }
    // Two paths through nearly the same spot share one doorway.
    for (const d of doors.values()) {
      for (const side of ['x', 'y']) {
        const merged = []
        for (const s of d[side].sort((a, b) => a - b)) {
          if (merged.length && s - merged[merged.length - 1] < DOOR.w * 1.1) merged[merged.length - 1] = (merged[merged.length - 1] + s) / 2
          else merged.push(s)
        }
        d[side] = merged
      }
    }
    const slides = new Map()
    const chuteEdges = geo.edges.filter(e => e.kind === 'chute')
    // One flume per chute edge. Chutes run one way, so there is no slide back up.
    const flumes = new Map(chuteEdges.map((e, i) => [e.a + '>' + e.b, FLUMES[i % FLUMES.length]]))
    for (const p of pieces) {
      if (p.kind !== 'chute') continue
      const key = p.a + '>' + p.b
      p.flume = flumes.get(key)
      p.slide = slidePoints(p)
      if (!slides.has(key)) slides.set(key, [])
      const route = slides.get(key)
      route.push(...(route.length ? p.slide.slice(1) : p.slide))
    }
    planned = { geo, doors, pieces, slides }
    return planned
  }

  // ---- Small shared pieces -------------------------------------------------------

  // A strip on the ground from a to b, `width` tiles across, climbing from za to zb.
  function ribbon(pen, a, b, za, zb, width, color) {
    const [dx, dy] = [b.x - a.x, b.y - a.y]
    const len = Math.hypot(dx, dy) || 1
    const [nx, ny] = [(-dy / len) * width / 2, (dx / len) * width / 2]
    pen.poly([pen.pt(a.x + nx, a.y + ny, za), pen.pt(b.x + nx, b.y + ny, zb), pen.pt(b.x - nx, b.y - ny, zb), pen.pt(a.x - nx, a.y - ny, za)], color)
  }
  const along = (a, b, d) => { const len = Math.hypot(b.x - a.x, b.y - a.y) || 1; const t = clamp(d / len, 0, 1); return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t } }

  // The two Receiving Dock mouths are almost touching. Wind their coils
  // in opposite directions so both runs can be traced from the overview.
  const FLUMES = [
    { bank: 1, colors: [C.amber, C.magenta] },
    { bank: -1, colors: [C.cyan, C.blue] },
    { bank: -1, colors: [C.purple, C.magenta] },
    { bank: 1, colors: [C.blue, C.cyan] },
    { bank: -1, colors: [C.pass, C.cyan] },
    { bank: 1, colors: [C.purple, C.blue] },
  ]

  function slidePoints({ flume, from, to, inside, lift, lifts }) {
    if (inside !== null) return [[from.x, from.y, lift + 0.08], [to.x, to.y, lift + 0.08]]
    const dx = to.x - from.x, dy = to.y - from.y
    const length = Math.hypot(dx, dy)
    const turns = Math.max(1, Math.round(length / 7.5))
    const radius = Math.min(2.4, length / turns * 0.29)
    const steps = 48 * turns
    const points = []
    for (let i = 0; i <= steps; i++) {
      const t = i / steps
      const phase = t * turns * Math.PI * 2
      const advance = length * t + radius * Math.sin(phase)
      const bank = flume.bank * radius * (1 - Math.cos(phase))
      // Rise onto a trestle just outside the door, then spiral down to the bin.
      const rise = Math.sin(Math.min(1, t / 0.16) * Math.PI / 2) * (1 - t) * 1.8
      points.push([from.x + (dx * advance - dy * bank) / length,
        from.y + (dy * advance + dx * bank) / length,
        lifts[0] + (lifts[1] - lifts[0]) * t + rise + 0.08])
    }
    return points
  }

  // A flume as short molded sections, from outlet to inlet, each with the
  // trestle legs that stand under it. Drawn in this order, at a crossover the
  // higher, upstream section covers the lower one.
  function slideSections(piece) {
    const points = piece.slide
    const colors = piece.flume.colors
    const key = piece.a + '>' + piece.b
    const sections = []
    for (let end = points.length - 1; end > 0; end -= 6) {
      const start = Math.max(0, end - 6)
      const legs = []
      for (let i = start; i < end; i++) if (i % 16 === 8 && i < points.length - 1) legs.push(points[i])
      sections.push({ points: points.slice(start, end + 1), color: colors[Math.floor(start / 6) % 2], legs, key })
    }
    return sections
  }

  // Dim in both variants: a flume is lit by use, not by the district it stands
  // in. In a flume's own pass (bake's `flume`) that flume draws lit, and any
  // other cuts away what it covers of it.
  function drawSections(pen, sections) {
    const g = pen.g
    const dim = A.pen(g, pen.cam, 0)
    const by = (s) => {
      if (!pen.flume) return dim
      g.globalCompositeOperation = s.key === pen.flume ? 'source-over' : 'destination-out'
      return pen
    }
    for (const s of sections) {
      const p = by(s)
      for (const [x, y, z] of s.legs) {
        p.drum(x, y, 0, 0.19, 0.1, STEEL)
        p.drum(x, y, 0.1, 0.09, z - 0.1, mix(STEEL, C.white, 0.35))
      }
    }
    for (const s of sections) {
      const p = by(s)
      const { points, color } = s
      const underside = points.map(([x, y, z]) => [x, y, z - 0.14])
      p.line(underside, 16, p.tone(mix(color, C.steel, 0.65)))
      p.line(points, 15, p.tone(color))
      p.line(points, 5, p.tone(mix(color, C.white, 0.35)))
    }
    if (pen.flume) g.globalCompositeOperation = 'destination-out'
  }

  const drawSlide = (pen, piece) => drawSections(pen, slideSections(piece))

  // Whether a flume section stands in front of a district on screen. The
  // flumes climb well above the floor, so the order they bake in against the
  // districts matters: a section is in front where it overlaps the district on
  // screen and is not behind its back walls.
  const DISTRICT_TALL = 4 // z: high enough for anything a district puts up
  function standsInFront(points, r) {
    const sx = points.map(([x, y]) => (x - y) * A.HALF_W)
    const sy = points.flatMap(([x, y, z]) => [(x + y) * A.HALF_H, (x + y) * A.HALF_H - z * A.UP])
    const pad = 0.3 * A.HALF_W
    const overlaps = Math.max(...sx) + pad > (r.x - r.y - r.h) * A.HALF_W && Math.min(...sx) - pad < (r.x + r.w - r.y) * A.HALF_W
      && Math.max(...sy) > (r.x + r.y) * A.HALF_H - DISTRICT_TALL * A.UP && Math.min(...sy) < (r.x + r.w + r.y + r.h) * A.HALF_H
    if (!overlaps) return false
    const [x, y] = points[Math.floor(points.length / 2)]
    const behind = (x < r.x || y < r.y) && x < r.x + r.w && y < r.y + r.h
    return !behind
  }

  const PATHS = {
    belt: { bed: mix(C.lifted, C.blue, 0.3), top: mix(C.line, C.blue, 0.26), width: 0.66 },
    // The rescue cart's track: two thin rails, from the hub to wherever a job can get stuck.
    rescue: { rails: mix(C.line, C.lifted, 0.55), width: 0.34 },
  }

  function path(pen, piece, a, b, za, zb) {
    if (piece.slide) return drawSlide(pen, piece)
    const style = PATHS[piece.kind]
    if (!style) return
    if (style.rails) {
      const [dx, dy] = [b.x - a.x, b.y - a.y]
      const len = Math.hypot(dx, dy) || 1
      for (const side of [-1, 1]) {
        const [ox, oy] = [(-dy / len) * style.width / 2 * side, (dx / len) * style.width / 2 * side]
        ribbon(pen, { x: a.x + ox, y: a.y + oy }, { x: b.x + ox, y: b.y + oy }, za, zb, 0.07, pen.tone(style.rails))
      }
      return
    }
    ribbon(pen, a, b, za, zb, style.width, pen.tone(style.bed))
    ribbon(pen, a, b, za, zb, style.width * 0.66, pen.tone(style.top))
  }

  // The part of a path that crosses open ground, with a slope at each end that has a platform.
  function groundPath(pen, piece) {
    const { from, to, lifts } = piece
    const len = Math.hypot(to.x - from.x, to.y - from.y)
    const [ra, rb] = [lifts[0] ? Math.min(RAMP, len / 2) : 0, lifts[1] ? Math.min(RAMP, len / 2) : 0]
    const [a, b] = [along(from, to, ra), along(to, from, rb)]
    if (ra) path(pen, piece, from, a, lifts[0], 0)
    path(pen, piece, a, b, 0, 0)
    if (rb) path(pen, piece, b, to, 0, lifts[1])
  }

  function caption(pen, text, x, y, z, bright) {
    const g = pen.g
    const p = pen.pt(x, y, z)
    const px = clamp(12.5 * pen.k, 9, 15)
    g.font = `700 ${px}px ${SANS}`
    if ('letterSpacing' in g) g.letterSpacing = `${px * 0.09}px`
    g.textAlign = 'center'
    g.textBaseline = 'top'
    g.lineJoin = 'round'
    g.lineWidth = 4
    g.strokeStyle = alpha(C.black, 0.85)
    const top = p.y + 8 * pen.k
    g.strokeText(text.toUpperCase(), p.x, top)
    g.fillStyle = pen.light && bright ? C.text : C.muted
    g.fillText(text.toUpperCase(), p.x, top)
    if ('letterSpacing' in g) g.letterSpacing = '0px'
  }

  // A small sign that faces the viewer.
  function sign(pen, text, x, y, z, color) {
    pen.at(x, y, z, (g) => {
      g.font = `700 7px ${SANS}`
      g.textAlign = 'center'; g.textBaseline = 'middle'
      const w = g.measureText(text.toUpperCase()).width + 8
      g.beginPath(); rr(g, -w / 2, -5.5, w, 11, 3); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.2)); g.fill()
      g.fillStyle = pen.tone(color || C.muted)
      g.fillText(text.toUpperCase(), 0, 0.5)
    })
  }

  // ---- Sky, island, water ---------------------------------------------------------

  function sky(pen, size) {
    const g = pen.g
    const grad = g.createLinearGradient(0, 0, 0, size.h)
    grad.addColorStop(0, mix(C.void, C.cyan, 0.085))
    grad.addColorStop(0.5, C.void)
    grad.addColorStop(1, C.black)
    g.fillStyle = grad
    g.fillRect(0, 0, size.w, size.h)
    const rand = A.seeded(7)
    for (let i = 0; i < 150; i++) {
      g.fillStyle = alpha(C.text, 0.06 + rand() * 0.26)
      g.fillRect(rand() * size.w, rand() * size.h, 1 + rand(), 1 + rand())
    }
  }

  function inside(poly, p) {
    let hit = false
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [a, b] = [poly[i], poly[j]]
      if ((a.y > p.y) !== (b.y > p.y) && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) hit = !hit
    }
    return hit
  }

  function island(pen, size) {
    const g = pen.g
    const { geo } = plan()
    const k = pen.k
    const top = geo.outline.map((p) => pen.pt(p.x, p.y))
    const drop = geo.depth * A.UP * k
    const centre = OW.state.toTile(T.island.at[0], T.island.at[1])
    const mid = pen.pt(centre.x, centre.y)
    const rand = A.seeded(41)
    const ragged = top.map(() => 0.7 + rand() * 0.75)

    // The glow pooled under the island, and the dark keel that hangs below it.
    const under = g.createRadialGradient(mid.x, mid.y + drop, 0, mid.x, mid.y + drop, size.w * 0.55)
    under.addColorStop(0, alpha(C.blue, 0.2))
    under.addColorStop(0.5, alpha(C.purple, 0.07))
    under.addColorStop(1, alpha(C.purple, 0))
    g.fillStyle = under
    g.fillRect(0, 0, size.w, size.h)
    pen.poly(top.map((p, i) => ({ x: mid.x + (p.x - mid.x) * 0.8, y: mid.y + (p.y - mid.y) * 0.8 + drop * (1.3 + ragged[i] * 1.5) })), mix(C.charcoal, C.black, 0.45))

    // The cliff: each edge of the outline, dropped a ragged depth, in two strata.
    const low = Math.max(...top.map((p) => p.y))
    const face = g.createLinearGradient(0, mid.y, 0, low + drop * 1.4)
    face.addColorStop(0, mix(C.lifted, C.blue, 0.12)); face.addColorStop(0.55, C.steel); face.addColorStop(1, C.black)
    top.forEach((p, i) => {
      const j = (i + 1) % top.length
      const q = top[j]
      pen.poly([p, q, { x: q.x, y: q.y + drop * ragged[j] }, { x: p.x, y: p.y + drop * ragged[i] }], face)
      pen.poly([p, q, { x: q.x, y: q.y + drop * 0.3 }, { x: p.x, y: p.y + drop * 0.3 }], alpha(mix(C.lifted, C.white, 0.1), 0.5))
    })

    // The ground: flat tiles, a little lighter toward the middle.
    const ground = g.createRadialGradient(mid.x, mid.y, 0, mid.x, mid.y, size.w * 0.5)
    ground.addColorStop(0, mix(C.card, C.blue, 0.1)); ground.addColorStop(1, C.card)
    pen.poly(top, ground)
    g.save()
    g.beginPath(); top.forEach((p, i) => (i ? g.lineTo(p.x, p.y) : g.moveTo(p.x, p.y))); g.closePath(); g.clip()
    let [x0, x1, y0, y1] = [Infinity, -Infinity, Infinity, -Infinity]
    for (const p of geo.outline) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y) }
    pen.floor(0, () => {
      g.fillStyle = alpha(C.white, 0.022)
      for (let x = Math.floor(x0 / 2) * 2; x <= x1; x += 2) for (let y = Math.floor(y0 / 2) * 2; y <= y1; y += 2) if (((x + y) / 2) % 2) g.fillRect(x, y, 2, 2)
      g.strokeStyle = alpha(C.line, 0.6); g.lineWidth = 0.03
      g.beginPath()
      for (let x = Math.ceil(x0 / 2) * 2; x <= x1; x += 2) { g.moveTo(x, y0); g.lineTo(x, y1) }
      for (let y = Math.ceil(y0 / 2) * 2; y <= y1; y += 2) { g.moveTo(x0, y); g.lineTo(x1, y) }
      g.stroke()
    })

    // The harbor: a bay cut into the near edge.
    const bay = geo.harbor.bay.map((p) => pen.pt(p.x, p.y))
    const [shoreTop, shoreLow] = [Math.min(...bay.map((p) => p.y)), low]
    const water = g.createLinearGradient(0, shoreTop, 0, shoreLow)
    water.addColorStop(0, mix(C.blue, C.black, 0.42)); water.addColorStop(1, mix(C.blue, C.black, 0.66))
    pen.poly(bay, water)
    g.strokeStyle = alpha(mix(C.cyan, C.white, 0.4), 0.42); g.lineWidth = Math.max(1, 2 * k); g.lineJoin = 'round'
    g.beginPath(); bay.slice(1, -1).forEach((p, i) => (i ? g.lineTo(p.x, p.y) : g.moveTo(p.x, p.y))); g.stroke()
    g.restore()

    // A rim of light on the near edge of the ground.
    g.strokeStyle = alpha(mix(C.cyan, C.white, 0.5), 0.16); g.lineWidth = Math.max(1, 1.5 * k)
    g.beginPath()
    top.forEach((p, i) => { if (p.y > mid.y) { const q = top[(i + 1) % top.length]; g.moveTo(p.x, p.y); g.lineTo(q.x, q.y) } })
    g.stroke()

    // Where the bay meets the edge the water goes over it and thins out into mist.
    const falls = []
    geo.outline.forEach((p, i) => {
      const q = geo.outline[(i + 1) % geo.outline.length]
      const m = { x: centre.x + ((p.x + q.x) / 2 - centre.x) * 0.985, y: centre.y + ((p.y + q.y) / 2 - centre.y) * 0.985 }
      if (!inside(geo.harbor.bay, m)) return
      const [a, b] = [top[i], top[(i + 1) % top.length]]
      const reach = drop * 1.5
      const fall = g.createLinearGradient(0, Math.min(a.y, b.y), 0, Math.max(a.y, b.y) + reach)
      fall.addColorStop(0, alpha(mix(C.blue, C.cyan, 0.3), 0.5)); fall.addColorStop(0.35, alpha(C.blue, 0.2)); fall.addColorStop(1, alpha(C.blue, 0))
      pen.poly([a, b, { x: b.x, y: b.y + reach }, { x: a.x, y: a.y + reach }], fall)
      // Streaks in the falling water.
      for (let n = 0; n < 5; n++) {
        const f = rand()
        const [x, y] = [a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f]
        const streak = g.createLinearGradient(0, y, 0, y + reach * (0.5 + rand() * 0.5))
        streak.addColorStop(0, alpha(mix(C.cyan, C.white, 0.5), 0.34)); streak.addColorStop(1, alpha(C.cyan, 0))
        g.fillStyle = streak
        g.fillRect(x, y, Math.max(1, 1.6 * k), reach)
      }
      falls.push({ x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 })
    })
    const c = geo.harbor.caption
    caption(pen, geo.harbor.name, c.x, c.y, 0, false)
    return falls
  }

  // A few raw crystals growing out of the ground: what the factory is made of. Small and dull, so never mistaken for work.
  const OUTCROPS = [[-16.3, 14.2], [-9.2, 13.4], [15.6, 17.2], [-11.4, 24], [8.2, 27], [-16.2, 23.4], [1.6, 27.2], [-9.8, 32.6], [0.4, 3.6], [16.4, 25.6], [-2.2, 13.2]]
  function outcrops(pen) {
    const rand = A.seeded(99)
    for (const [u, v] of OUTCROPS) {
      const t = OW.state.toTile(u, v)
      pen.at(t.x, t.y, 0, (g) => {
        g.fillStyle = alpha(C.black, 0.35); g.beginPath(); g.ellipse(0, 0, 13, 4.5, 0, 0, Math.PI * 2); g.fill()
        for (let i = 0; i < 3; i++) {
          const [x, h, w] = [(i - 1) * 6 + rand() * 3, 9 + rand() * 12, 3.5 + rand() * 2.5]
          const tint = mix(mix(C.cyan, C.lifted, 0.72), C.charcoal, 0.25)
          g.fillStyle = pen.tone(mix(tint, C.white, 0.14)); g.beginPath(); g.moveTo(x - w, 0); g.lineTo(x - w * 0.6, -h * 0.8); g.lineTo(x, -h); g.lineTo(x, 1.5); g.fill()
          g.fillStyle = pen.tone(mix(tint, C.black, 0.3)); g.beginPath(); g.moveTo(x, -h); g.lineTo(x + w * 0.7, -h * 0.7); g.lineTo(x + w, 0); g.lineTo(x, 1.5); g.fill()
        }
      })
    }
  }

  // ---- Walls ------------------------------------------------------------------------

  // The arch of a doorway, as points along the wall: [along, up].
  function arch(c, z0) {
    const pts = [[c - DOOR.w / 2, z0]]
    const r = DOOR.w / 2
    for (let i = 0; i <= 8; i++) { const a = Math.PI - (i / 8) * Math.PI; pts.push([c + Math.cos(a) * r, z0 + DOOR.h - r + Math.sin(a) * r]) }
    pts.push([c + DOOR.w / 2, z0])
    return pts
  }

  // A district's back walls, with a doorway wherever a path goes through one.
  // -> what a product behind them is hidden by: the wall's face, less its doorways.
  function walls(pen, d, base, occluders) {
    const g = pen.g
    const { geo, doors } = plan()
    const r = d.rect
    const [z0, H, th] = [d.lift, d.wallHeight, geo.wall]
    const both = d.walls.includes('x') && d.walls.includes('y')
    const trim = 0.55 // the platform's corners are round; stop short of them
    const sides = []
    if (d.walls.includes('y')) sides.push({ side: 'y', at: r.y + th, from: r.x + (both ? th : trim), to: r.x + r.w - trim, face: mix(base, C.white, 0.05) })
    if (d.walls.includes('x')) sides.push({ side: 'x', at: r.x + th, from: r.y + (both ? th : trim), to: r.y + r.h - trim, face: mix(base, C.black, 0.3) })
    for (const w of sides) {
      const on = w.side === 'x' ? pen.wallX : pen.wallY
      const gaps = doors.get(d.id)[w.side].filter((c) => c - DOOR.w / 2 > w.from + 0.2 && c + DOOR.w / 2 < w.to - 0.2)
      on(w.at, () => {
        const shade = g.createLinearGradient(0, z0, 0, z0 + H)
        shade.addColorStop(0, pen.tone(mix(w.face, C.black, 0.28))); shade.addColorStop(0.2, pen.tone(w.face)); shade.addColorStop(1, pen.tone(mix(w.face, C.white, 0.07)))
        g.beginPath()
        g.rect(w.from, z0, w.to - w.from, H)
        for (const c of gaps) { arch(c, z0).forEach(([s, t], i) => (i ? g.lineTo(s, t) : g.moveTo(s, t))); g.closePath() }
        g.fillStyle = shade
        g.fill('evenodd')
        // Panel seams.
        g.fillStyle = alpha(C.black, 0.13)
        for (let s = Math.ceil(w.from / 2) * 2; s < w.to; s += 2) if (!gaps.some((c) => Math.abs(c - s) < DOOR.w / 2 + 0.1)) g.fillRect(s - 0.03, z0 + 0.1, 0.06, H - 0.2)
      })
      // The top of the wall, and the end that faces the viewer.
      pen.floor(z0 + H, () => {
        g.fillStyle = pen.tone(mix(base, C.white, 0.22))
        if (w.side === 'x') g.fillRect(r.x, w.from - (both ? th : 0), th, w.to - w.from + (both ? th : 0))
        else g.fillRect(w.from - (both ? th : 0), r.y, w.to - w.from + (both ? th : 0), th)
      })
      if (w.side === 'x') pen.wallY(w.to, () => { g.fillStyle = pen.tone(mix(base, C.white, 0.02)); g.fillRect(r.x, z0, th, H) })
      else pen.wallX(w.to, () => { g.fillStyle = pen.tone(mix(base, C.black, 0.36)); g.fillRect(r.y, z0, th, H) })
      const edge = w.side === 'x' ? [pen.pt(w.at, w.from, z0 + H), pen.pt(w.at, w.to, z0 + H)] : [pen.pt(w.from, w.at, z0 + H), pen.pt(w.to, w.at, z0 + H)]
      g.strokeStyle = pen.light ? alpha(C.white, 0.14) : alpha(mix(C.cyan, C.white, 0.35), 0.22); g.lineWidth = Math.max(1, 1.5 * pen.k)
      g.beginPath(); g.moveTo(edge[0].x, edge[0].y); g.lineTo(edge[1].x, edge[1].y); g.stroke()

      const P = w.side === 'x' ? (s, t) => pen.pt(w.at, s, t) : (s, t) => pen.pt(s, w.at, t)
      occluders.push({
        behind: w.side === 'x' ? (x) => x < w.at - 0.02 : (x, y) => y < w.at - 0.02,
        polys: [[P(w.from, z0), P(w.to, z0), P(w.to, z0 + H), P(w.from, z0 + H)], ...gaps.map((c) => arch(c, z0).map(([s, t]) => P(s, t)))],
      })
    }
  }

  // A round window: warm when the lights are on.
  function porthole(pen, side, at, s, z, radius = 0.42) {
    const g = pen.g
    const on = side === 'x' ? pen.wallX : pen.wallY
    on(at, () => {
      g.beginPath(); g.arc(s, z, radius * 1.22, 0, Math.PI * 2); g.fillStyle = pen.tone(mix(STEEL, C.white, 0.12)); g.fill()
      g.beginPath(); g.arc(s, z, radius, 0, Math.PI * 2); g.fillStyle = pen.emit(WARM, 0.12); g.fill()
      g.fillStyle = pen.tone(mix(STEEL, C.black, 0.1)); g.fillRect(s - radius, z - 0.035, radius * 2, 0.07)
    })
    const [x, y] = side === 'x' ? [at, s] : [s, at]
    pen.glow(x + 0.3, y + 0.3, z, 1.5, C.amber, 0.2)
  }

  // The crew's hatch: where robots come on shift and go off it.
  function hatch(pen, d) {
    const g = pen.g
    const h = d.hatch
    const z = d.lift
    if (h.side === 'floor') {
      pen.floor(z + 0.01, () => {
        g.beginPath(); rr(g, h.x - 0.48, h.y - 0.48, 0.96, 0.96, 0.2); g.fillStyle = pen.tone(mix(STEEL, C.white, 0.08)); g.fill()
        g.beginPath(); rr(g, h.x - 0.36, h.y - 0.36, 0.72, 0.72, 0.14); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.3)); g.fill()
      })
      return
    }
    const geo = plan().geo
    const [on, at, s] = h.side === 'x' ? [pen.wallX, d.rect.x + geo.wall, h.y] : [pen.wallY, d.rect.y + geo.wall, h.x]
    on(at, () => {
      const door = (grow) => { g.beginPath(); g.moveTo(s - 0.42 - grow, z); g.lineTo(s - 0.42 - grow, z + 1.05); g.arc(s, z + 1.05, 0.42 + grow, Math.PI, 0, true); g.lineTo(s + 0.42 + grow, z); g.closePath() }
      door(0.09); g.fillStyle = pen.tone(mix(STEEL, C.white, 0.1)); g.fill()
      door(0); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.25)); g.fill()
      g.beginPath(); g.arc(s, z + 1.72, 0.09, 0, Math.PI * 2); g.fillStyle = pen.emit(C.cyan, 0.5); g.fill()
    })
  }

  // ---- The districts ----------------------------------------------------------------

  // Each gets (pen, district, ctx): ctx.L(fx, fy) is a point in the district, ctx.z its floor.

  const ROOMS = {
    receiving(pen, d, { L, z, hue }) {
      const g = pen.g
      const geo = plan().geo
      // The waiting shelf, under the author's window.
      const [sx, sy] = L(0.08, 0.1)
      pen.block(sx, sy, z, d.rect.w * 0.48, 1.2, 0.5, mix(STEEL, C.amber, 0.1), { r: 0.16 })
      pen.floor(z + 0.5, () => { g.fillStyle = pen.emit(C.amber, 0.1); g.fillRect(sx + 0.15, sy + 0.08, d.rect.w * 0.48 - 0.3, 0.08) })
      const [wx] = L(0.3, 0)
      const wy = d.rect.y + geo.wall
      pen.wallY(wy, () => {
        g.beginPath(); rr(g, wx - 0.62, z + 1.12, 1.24, 1.05, 0.22); g.fillStyle = pen.tone(mix(STEEL, C.white, 0.14)); g.fill()
        g.beginPath(); rr(g, wx - 0.5, z + 1.22, 1.0, 0.85, 0.16); g.fillStyle = pen.emit(WARM, 0.12); g.fill()
      })
      pen.block(wx - 0.72, wy, z + 0.92, 1.44, 0.3, 0.16, mix(STEEL, C.white, 0.1), { r: 0.06 })
      pen.glow(wx, wy + 0.4, z + 1.6, 1.5, C.amber, 0.18)
      sign(pen, 'author', wx - 1.25, wy, z + 1.7, C.amber)
      porthole(pen, 'x', d.rect.x + geo.wall, L(0, 0.3)[1], z + 1.75)
      // The sorting bench, with a magnifier on a boom over it.
      const [bx, by] = L(0.13, 0.51)
      pen.block(bx, by, z, d.rect.w * 0.68, 1.2, 0.4, mix(STEEL, hue, 0.14), { r: 0.2 })
      pen.floor(z + 0.4, () => {
        g.fillStyle = alpha(C.black, 0.16)
        for (let x = bx + 0.4; x < bx + d.rect.w * 0.68 - 0.3; x += 0.42) g.fillRect(x, by + 0.14, 0.09, 0.92)
      })
      const [mx, my] = L(0.52, 0.47)
      pen.drum(mx, my, z, 0.08, 1.95, mix(STEEL, C.white, 0.1))
      pen.line([[mx, my, z + 1.95], [mx + 0.25, my + 0.75, z + 1.75]], 3, pen.tone(mix(STEEL, C.white, 0.1)))
      pen.at(mx + 0.25, my + 0.75, z + 1.5, (c) => {
        c.beginPath(); c.arc(0, 0, 8.5, 0, Math.PI * 2); c.fillStyle = alpha(C.cyan, pen.light ? 0.2 : 0.06); c.fill()
        c.lineWidth = 2.4; c.strokeStyle = pen.tone(mix(STEEL, C.white, 0.3)); c.stroke()
      })
      // The stamp table, the inspector's stool, a stack of crates, the scrap hatch.
      const [tx, ty] = L(0.7, 0.82)
      pen.block(tx - 0.4, ty - 0.35, z, 0.8, 0.7, 0.42, mix(STEEL, C.white, 0.04), { r: 0.12 })
      pen.block(tx - 0.16, ty - 0.14, z + 0.42, 0.32, 0.28, 0.2, mix(C.purple, C.white, 0.25), { r: 0.06, rim: false })
      const [ox, oy] = L(0.86, 0.62)
      pen.drum(ox, oy, z, 0.24, 0.32, mix(STEEL, C.white, 0.06))
      const [cx, cy] = L(0.86, 0.08)
      pen.block(cx, cy, z, 0.95, 0.95, 0.7, mix(STEEL, C.amber, 0.12), { r: 0.08 })
      pen.block(cx + 0.14, cy + 0.2, z + 0.7, 0.6, 0.6, 0.5, mix(STEEL, C.amber, 0.2), { r: 0.06 })
      const [hx, hy] = L(0.78, 0.92)
      pen.floor(z + 0.01, () => { g.beginPath(); rr(g, hx - 0.5, hy - 0.3, 1.0, 0.56, 0.14); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.35)); g.fill() })
      pen.pool(...L(0.46, 0.61), z + 0.4, 2.6, C.cyan, 0.1)
    },

    blueprint(pen, d, { L, z, hue }) {
      const g = pen.g
      const geo = plan().geo
      porthole(pen, 'y', d.rect.y + geo.wall, L(0.28, 0)[0], z + 1.2, 0.34)
      // A side table of rolled blueprints, and a bin of them.
      const [bx, by] = L(0.5, 0.1)
      pen.block(bx, by, z, 2.5, 0.95, 0.5, mix(STEEL, hue, 0.12), { r: 0.14 })
      for (let i = 0; i < 3; i++) pen.block(bx + 0.25, by + 0.14 + i * 0.25, z + 0.5, 1.7 - i * 0.3, 0.17, 0.16, mix('#93bbfa', C.white, 0.2 + i * 0.1), { r: 0.08, rim: false })
      const [rx, ry] = L(0.9, 0.42)
      pen.drum(rx, ry, z, 0.3, 0.5, mix(STEEL, hue, 0.2))
      for (const [ox, oy, h] of [[-0.1, -0.08, 0.95], [0.09, 0.02, 1.1], [-0.02, 0.1, 0.85]]) pen.drum(rx + ox, ry + oy, z + 0.3, 0.07, h, mix('#93bbfa', C.white, 0.3))
      // The drafting table: a grid that glows.
      const [tx, ty] = L(0.19, 0.4)
      const [tw, td] = [d.rect.w * 0.62, d.rect.h * 0.3]
      pen.block(tx, ty, z, tw, td, 0.5, mix(STEEL, hue, 0.2), { r: 0.22 })
      pen.floor(z + 0.5, () => {
        g.beginPath(); rr(g, tx + 0.14, ty + 0.14, tw - 0.28, td - 0.28, 0.14); g.fillStyle = pen.emit(mix(C.blue, C.charcoal, 0.42), 0.15); g.fill()
        g.strokeStyle = pen.emit('#93bbfa', 0.2); g.globalAlpha = 0.5; g.lineWidth = 0.025
        g.beginPath()
        for (let x = tx + 0.4; x < tx + tw - 0.2; x += 0.3) { g.moveTo(x, ty + 0.16); g.lineTo(x, ty + td - 0.16) }
        for (let y = ty + 0.4; y < ty + td - 0.2; y += 0.3) { g.moveTo(tx + 0.16, y); g.lineTo(tx + tw - 0.16, y) }
        g.stroke(); g.globalAlpha = 1
      })
      pen.pool(tx + tw / 2, ty + td / 2, z + 0.5, 2.4, C.blue, 0.2)
      // A lamp on a tall post, and the drafter's stool.
      const [lx, ly] = L(0.1, 0.56)
      pen.drum(lx, ly, z, 0.06, 1.75, mix(STEEL, C.white, 0.12))
      pen.at(lx, ly, z + 1.75, (c) => {
        c.beginPath(); c.moveTo(-3, -5); c.lineTo(9, -5); c.lineTo(13, 3); c.lineTo(-1, 3); c.closePath(); c.fillStyle = pen.tone(mix(STEEL, C.white, 0.2)); c.fill()
        c.beginPath(); c.ellipse(6, 3, 7, 2, 0, 0, Math.PI * 2); c.fillStyle = pen.emit(WARM, 0.1); c.fill()
      })
      pen.glow(lx + 0.5, ly + 0.5, z + 1.3, 1.6, C.amber, 0.2)
      const [sx, sy] = L(0.78, 0.8)
      pen.drum(sx, sy, z, 0.24, 0.32, mix(STEEL, C.white, 0.06))
      // A ladder up from the ground: the terrace stands a level above it.
      const fy = d.rect.y + d.rect.h + 0.02
      const [ax] = L(0.3, 1)
      pen.wallY(fy, () => {
        g.fillStyle = pen.tone(mix(STEEL, C.white, 0.2))
        g.fillRect(ax - 0.3, 0, 0.07, z + 0.25); g.fillRect(ax + 0.23, 0, 0.07, z + 0.25)
        for (let t = 0.16; t < z; t += 0.2) g.fillRect(ax - 0.3, t, 0.6, 0.05)
      })
    },

    forge(pen, d, { L, z, hue, pads }) {
      const g = pen.g
      const geo = plan().geo
      const r = d.rect
      porthole(pen, 'x', r.x + geo.wall, L(0, 0.42)[1], z + 2.05)
      porthole(pen, 'y', r.y + geo.wall, L(0.9, 0)[0], z + 2.05)
      // The tool wall.
      const [px] = L(0.36, 0)
      pen.wallY(r.y + geo.wall, () => {
        g.beginPath(); rr(g, px, z + 0.85, 3.4, 1.45, 0.14); g.fillStyle = pen.tone(mix(STEEL, C.white, 0.06)); g.fill()
        g.fillStyle = pen.tone(mix(STEEL, C.black, 0.45))
        for (let i = 0; i < 5; i++) {
          const x = px + 0.4 + i * 0.64
          g.fillRect(x - 0.035, z + 1.05, 0.07, 0.95)
          if (i % 2) g.fillRect(x - 0.17, z + 1.82, 0.34, 0.2)
          else { g.beginPath(); g.arc(x, z + 1.95, 0.16, 0, Math.PI * 2); g.fill() }
        }
      })
      // The forge: a furnace in the back corner, banked to embers when nobody is building.
      const [fx, fy] = [r.x + geo.wall + 0.15, r.y + geo.wall + 0.15]
      pen.block(fx, fy, z, 2.3, 2.0, 2.15, mix(STEEL, C.charcoal, 0.3), { r: 0.3 })
      pen.drum(fx + 1.15, fy + 0.9, z + 2.15, 0.36, 1.9, mix(STEEL, C.charcoal, 0.35))
      pen.wallY(fy + 2.0, () => {
        const mouth = (grow) => { g.beginPath(); g.moveTo(fx + 0.55 - grow, z + 0.3); g.lineTo(fx + 0.55 - grow, z + 0.95); g.arc(fx + 1.15, z + 0.95, 0.6 + grow, Math.PI, 0, true); g.lineTo(fx + 1.75 + grow, z + 0.3); g.closePath() }
        mouth(0.1); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.2)); g.fill()
        mouth(0); g.fillStyle = pen.emit(C.amber, 0.42); g.fill()
        g.beginPath(); g.arc(fx + 1.15, z + 0.72, 0.32, 0, Math.PI * 2); g.fillStyle = pen.emit(mix(C.amber, C.white, 0.55), 0.3); g.fill()
      })
      pen.glow(fx + 1.15, fy + 2.3, z + 0.8, 2.6, C.amber, 0.34, true)
      pen.pool(fx + 1.4, fy + 3.2, z, 3.2, C.amber, 0.2)
      // A small crane over the back of the floor.
      const [c0, c1] = [L(0.34, 0.16), L(0.74, 0.16)]
      pen.drum(c0[0], c0[1], z, 0.1, 2.6, mix(STEEL, C.white, 0.08))
      pen.line([[c0[0], c0[1], z + 2.6], [c1[0], c1[1], z + 2.6]], 5, pen.tone(mix(STEEL, C.white, 0.14)))
      const hook = [(c0[0] + c1[0]) / 2, c0[1]]
      pen.line([[hook[0], hook[1], z + 2.6], [hook[0], hook[1], z + 1.7]], 1.4, pen.tone(C.muted))
      pen.at(hook[0], hook[1], z + 1.7, (c) => { c.strokeStyle = pen.tone(C.muted); c.lineWidth = 2; c.beginPath(); c.arc(0, 3, 3, -0.4, Math.PI * 1.2); c.stroke() })
      pen.drum(c1[0], c1[1], z, 0.1, 2.6, mix(STEEL, C.white, 0.08))
      // The break table, where builders with nothing to build wait.
      const [bx, by] = L(0.875, 0.2)
      pen.drum(bx, by, z, 0.42, 0.4, mix(STEEL, hue, 0.16))
      // One bench per bay, with a vice on it.
      for (const p of pads) {
        const s = p.scale
        pen.block(p.x - 0.95 * s, p.y - 0.62 * s, z, 1.9 * s, 1.24 * s, 0.45, mix(STEEL, hue, 0.2), { r: 0.2 * s })
        pen.block(p.x - 0.86 * s, p.y - 0.5 * s, z + 0.45, 0.34 * s, 0.4 * s, 0.2, mix(STEEL, C.black, 0.25), { r: 0.05, rim: false })
        pen.pool(p.x, p.y, z + 0.45, 1.5 * s, C.purple, 0.12)
      }
      // The parts bin.
      const [qx, qy] = L(0.935, 0.55)
      pen.block(qx - 0.42, qy - 0.42, z, 0.84, 0.84, 0.42, mix(STEEL, C.black, 0.1), { r: 0.1 })
      pen.floor(z + 0.42, () => {
        g.beginPath(); rr(g, qx - 0.32, qy - 0.32, 0.64, 0.64, 0.07); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.2)); g.fill()
        for (const [ox, oy, c] of [[-0.14, -0.1, C.cyan], [0.1, 0.02, C.purple], [-0.02, 0.16, C.blue], [0.16, -0.16, mix(C.cyan, C.white, 0.4)]]) { g.beginPath(); g.arc(qx + ox, qy + oy, 0.08, 0, Math.PI * 2); g.fillStyle = pen.tone(c); g.fill() }
      })
    },

    gate(pen, d, { L, z }) {
      // The arch: two pillars and a lintel over the belt. Its lamps and beam are the renderer's.
      const [cx, cy] = L(0.5, 0.5)
      const tint = mix(STEEL, C.blue, 0.22)
      pen.block(cx - 0.75, cy - 0.5, z, 1.5, 1.0, 0.12, mix(STEEL, C.blue, 0.3), { r: 0.14 })
      pen.block(cx - 0.26, cy - GATE.half - 0.26, z, 0.52, 0.52, GATE.top, tint, { r: 0.1 })
      pen.block(cx - 0.32, cy - GATE.half - 0.34, z + GATE.top, 0.64, GATE.half * 2 + 0.68, 0.46, mix(tint, C.white, 0.06), { r: 0.12 })
      pen.block(cx - 0.26, cy + GATE.half - 0.26, z, 0.52, 0.52, GATE.top, tint, { r: 0.1 })
      pen.pool(cx, cy, z, 1.6, C.cyan, 0.12)
    },

    lens(pen, d, { L, z, hue, rings }) {
      const g = pen.g
      const geo = plan().geo
      porthole(pen, 'y', d.rect.y + geo.wall, L(0.36, 0)[0], z + 1.35, 0.36)
      porthole(pen, 'x', d.rect.x + geo.wall, L(0, 0.52)[1], z + 1.35, 0.36)
      // The great lens in the back corner.
      const [bx, by] = L(0.1, 0.1)
      pen.drum(bx, by, z, 0.46, 1.0, mix(STEEL, hue, 0.2))
      pen.at(bx, by, z + 1.75, (c) => {
        c.beginPath(); c.arc(0, 0, 19, 0, Math.PI * 2); c.fillStyle = pen.tone(mix(STEEL, C.white, 0.24)); c.fill()
        const glass = c.createRadialGradient(-5, -6, 1, 0, 0, 15)
        glass.addColorStop(0, pen.emit(mix(C.blue, C.white, 0.5), 0.2)); glass.addColorStop(1, pen.emit(mix(C.blue, C.purple, 0.55), 0.14))
        c.beginPath(); c.arc(0, 0, 15, 0, Math.PI * 2); c.fillStyle = glass; c.fill()
      })
      pen.glow(bx, by, z + 1.75, 1.7, mix(C.blue, C.purple, 0.4), 0.22)
      // One turntable per bay, with a base for each of the six lens stations around it.
      for (const ring of rings) {
        const s = ring.scale
        pen.drum(ring.x, ring.y, z, 0.98 * s, 0.16, mix(STEEL, hue, 0.26))
        pen.hoop(ring.x, ring.y, z + 0.16, 0.7 * s, pen.tone(mix(STEEL, C.white, 0.22)), 1.6)
        pen.hoop(ring.x, ring.y, z + 0.16, 0.34 * s, pen.tone(mix(STEEL, C.white, 0.22)), 1.2)
        for (const st of ring.stations) pen.disc(st.x, st.y, z + 0.01, 0.27 * s, pen.tone(mix(STEEL, C.white, 0.05)))
        pen.pool(ring.x, ring.y, z + 0.16, 1.9 * s, mix(C.blue, C.purple, 0.4), 0.13)
      }
    },

    tower(pen, d, { L, z, hue, occluders }) {
      const g = pen.g
      const r = d.rect
      // The tower: tall enough to pick out from across the island.
      const [tx, ty, tw] = [r.x + r.w - 2.75, r.y + 0.35, 2.2]
      const body = mix(STEEL, hue, 0.2)
      pen.block(tx, ty, z, tw, 2.2, 4.6, body, { r: 0.45 })
      pen.block(tx - 0.16, ty - 0.16, z + 4.6, tw + 0.32, 2.52, 0.3, mix(body, C.white, 0.1), { r: 0.5 })
      pen.block(tx + 0.35, ty + 0.35, z + 4.9, 1.5, 1.5, 0.55, body, { r: 0.4 })
      pen.drum(tx + 1.1, ty + 1.1, z + 5.45, 0.1, 1.15, mix(STEEL, C.white, 0.1))
      // The window the approver reads at, and a round one below it.
      pen.wallY(ty + 2.2, () => {
        g.beginPath(); rr(g, tx + 0.4, z + 3.25, 1.4, 0.8, 0.26); g.fillStyle = pen.tone(mix(STEEL, C.white, 0.16)); g.fill()
        g.beginPath(); rr(g, tx + 0.5, z + 3.35, 1.2, 0.6, 0.2); g.fillStyle = pen.emit(WARM, 0.2); g.fill()
        g.beginPath(); g.arc(tx + 1.1, z + 1.8, 0.3, 0, Math.PI * 2); g.fillStyle = pen.emit(WARM, 0.1); g.fill()
      })
      pen.glow(tx + 1.1, ty + 2.5, z + 3.6, 1.8, C.amber, 0.22)
      const T0 = pen.pt
      occluders.push({
        behind: (x, y) => (x < tx && y < ty + 2.2) || (y < ty && x < tx + tw),
        polys: [[T0(tx, ty + 2.2, z), T0(tx + tw, ty + 2.2, z), T0(tx + tw, ty, z), T0(tx + tw, ty, z + 5.4), T0(tx, ty, z + 5.4), T0(tx, ty + 2.2, z + 5.4)]],
      })
      // The stamp press: a bed, two posts and a beam. The stamp itself is the renderer's.
      const [cx, cy] = L(0.42, 0.67)
      pen.drum(cx, cy, z, 0.86, 0.25, mix(STEEL, hue, 0.28))
      pen.drum(cx - 1.05, cy - 0.12, z, 0.1, 2.5, mix(STEEL, C.white, 0.1))
      pen.pool(cx, cy, z + 0.25, 1.7, C.purple, 0.16)
      return { press: { x: cx, y: cy }, lamps: { x: tx + 1.1, y: ty + 1.1, z: z + 5.6 } }
    },

    mainline(pen, d, { L, z, hue }) {
      const g = pen.g
      const [bx, by] = L(0.06, 0.3)
      const [w, dd] = [d.rect.w * 0.82, d.rect.h * 0.36]
      pen.block(bx, by, z, w, dd, 0.12, mix(STEEL, hue, 0.26), { r: 0.2 })
      pen.floor(z + 0.12, () => {
        g.fillStyle = alpha(C.black, 0.17)
        for (let x = bx + 0.35; x < bx + w - 0.2; x += 0.4) g.fillRect(x, by + 0.14, 0.09, dd - 0.28)
      })
      const [cx, cy] = L(0.9, 0.72)
      pen.block(cx - 0.4, cy - 0.4, z, 0.8, 0.8, 0.6, mix(STEEL, C.amber, 0.12), { r: 0.08 })
      pen.block(cx - 1.25, cy - 0.3, z, 0.7, 0.7, 0.45, mix(STEEL, C.amber, 0.18), { r: 0.08 })
      for (const fx of [0.12, 0.34, 0.56]) { const [px, py] = L(fx, 0.93); pen.drum(px, py, z, 0.12, 0.3, mix(STEEL, C.white, 0.12)) }
      pen.pool(...L(0.47, 0.48), z, 2.6, C.blue, 0.12)
    },

    done(pen, d, { L, z, hue }) {
      const g = pen.g
      const geo = plan().geo
      const r = d.rect
      // The shelf wall, and a runner where the display cases stand.
      pen.wallX(r.x + geo.wall, () => {
        g.fillStyle = pen.tone(mix(STEEL, hue, 0.3))
        for (const t of [0.85, 1.55]) g.fillRect(r.y + 0.9, z + t, r.h - 2.1, 0.09)
      })
      pen.floor(z + 0.01, () => { g.beginPath(); rr(g, ...L(0.07, 0.08), r.w * 0.63, r.h * 0.86, 0.4); g.fillStyle = pen.tone(mix(FLOOR, hue, 0.34)); g.fill() })
      pen.pool(...L(0.4, 0.52), z, 3.2, C.purple, 0.14)
      // The ticket tower: where a delivered canister goes.
      const [tx, ty] = L(0.86, 0.12)
      pen.drum(tx, ty, z, 0.34, 2.3, mix(STEEL, hue, 0.18))
      pen.drum(tx, ty, z + 2.3, 0.42, 0.2, mix(STEEL, C.white, 0.14))
      sign(pen, 'ticket', tx, ty + 0.4, z + 1.25, mix(C.purple, C.white, 0.4))
      const [mx, my] = L(0.85, 0.61)
      pen.line([[tx, ty + 0.3, z + 0.5], [mx, my - 0.5, z + 0.5]], 7, pen.tone(mix(STEEL, C.white, 0.16)))
      pen.drum(mx, my, z, 0.6, 0.12, mix(STEEL, hue, 0.3))
      return { flag: { x: tx, y: ty, z: z + 2.5 } }
    },

    handoff(pen, d, { L, z }) {
      const g = pen.g
      const [cx, cy] = L(0.52, 0.58)
      // A calm pickup pad: rings, not hazard stripes.
      pen.disc(cx, cy, z + 0.01, 1.62, pen.tone(mix(FLOOR, C.amber, 0.12)))
      pen.hoop(cx, cy, z + 0.02, 1.45, pen.tone(mix(C.amber, FLOOR, 0.45)), 2)
      pen.hoop(cx, cy, z + 0.02, 1.05, pen.tone(mix(C.cyan, FLOOR, 0.6)), 1.4, [5, 6])
      const [bx, by] = L(0.16, 0.18)
      pen.drum(bx, by, z, 0.1, 2.0, mix(STEEL, C.white, 0.1))
      // The courier's cart.
      const [kx, ky] = L(0.84, 0.26)
      pen.block(kx - 0.5, ky - 0.36, z + 0.12, 1.0, 0.72, 0.36, mix(STEEL, C.amber, 0.2), { r: 0.12 })
      pen.floor(z + 0.02, () => { g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.2)); for (const [ox, oy] of [[-0.3, 0.36], [0.3, 0.36]]) { g.beginPath(); g.arc(kx + ox, ky + oy, 0.14, 0, Math.PI * 2); g.fill() } })
      pen.pool(cx, cy, z, 2.2, C.amber, 0.12)
      return { beacon: { x: bx, y: by, z: z + 2.0 } }
    },

    alarm(pen, d, { L, z, hue }) {
      const g = pen.g
      const geo = plan().geo
      const r = d.rect
      // The hazard pad. Its stripes are pink only when the bay is lit, and it is lit only when a job needs a human.
      const [px, py] = L(0.24, 0.3)
      const [w, dd] = [r.w * 0.6, r.h * 0.6]
      pen.floor(z + 0.01, () => {
        g.save()
        g.beginPath(); rr(g, px, py, w, dd, 0.5); g.clip()
        g.fillStyle = pen.tone(mix(C.charcoal, FLOOR, 0.5)); g.fillRect(px, py, w, dd)
        g.fillStyle = pen.light ? mix(hue, C.charcoal, 0.25) : A.dim(mix(STEEL, C.white, 0.1))
        for (let s = -dd; s < w; s += 0.9) { g.beginPath(); g.moveTo(px + s, py + dd); g.lineTo(px + s + 0.42, py + dd); g.lineTo(px + s + 0.42 + dd, py); g.lineTo(px + s + dd, py); g.fill() }
        g.beginPath(); rr(g, px + 0.4, py + 0.4, w - 0.8, dd - 0.8, 0.3); g.fillStyle = pen.tone(mix(FLOOR, C.charcoal, 0.3)); g.fill()
        g.restore()
      })
      // The beacon tower, the wall panel, the operator's desk.
      const [bx, by] = L(0.1, 0.2)
      pen.drum(bx, by, z, 0.14, 2.5, mix(STEEL, C.white, 0.08))
      pen.drum(bx, by, z + 2.5, 0.24, 0.16, mix(STEEL, C.white, 0.16))
      const [wx] = L(0.56, 0)
      const wy = r.y + geo.wall
      pen.wallY(wy, () => {
        g.beginPath(); rr(g, wx - 1.25, z + 0.75, 2.5, 1.2, 0.18); g.fillStyle = pen.tone(mix(STEEL, C.white, 0.12)); g.fill()
        g.beginPath(); rr(g, wx - 1.13, z + 0.87, 2.26, 0.96, 0.12); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.3)); g.fill()
      })
      const [dx, dy] = L(0.84, 0.56)
      pen.block(dx - 0.6, dy - 0.4, z, 1.2, 0.8, 0.5, mix(STEEL, C.white, 0.04), { r: 0.14 })
      pen.drum(dx + 0.35, dy - 0.2, z + 0.5, 0.05, 0.5, mix(STEEL, C.white, 0.2))
      pen.at(dx + 0.35, dy - 0.2, z + 1.05, (c) => { c.beginPath(); c.arc(0, 0, 4.2, 0, Math.PI * 2); c.fillStyle = pen.emit(WARM, 0.1); c.fill() })
      pen.glow(dx + 0.35, dy - 0.2, z + 1.05, 1.2, C.amber, 0.22)
      pen.pool(px + w / 2, py + dd / 2, z, 3, C.magenta, 0.12)
      return { beacon: { x: bx, y: by, z: z + 2.74 }, panel: { x: wx, y: wy, z: z + 1.35 }, pad: { x: px + w / 2, y: py + dd / 2 } }
    },

    scrap(pen, d, { L, z }) {
      const g = pen.g
      const [cx, cy] = L(0.5, 0.5)
      // The bin at the bottom of the chute.
      pen.block(cx - 1.25, cy - 1.25, z, 2.5, 2.5, 0.42, mix(STEEL, C.charcoal, 0.4), { r: 0.3 })
      pen.floor(z + 0.42, () => { g.beginPath(); rr(g, cx - 1.05, cy - 1.05, 2.1, 2.1, 0.22); g.fillStyle = pen.tone(mix(C.charcoal, C.black, 0.35)); g.fill() })
      const rand = A.seeded(5)
      for (let i = 0; i < 7; i++) {
        pen.at(cx - 0.8 + rand() * 1.6, cy - 0.8 + rand() * 1.6, z + 0.42, (c) => {
          const s = 4 + rand() * 4
          c.fillStyle = pen.tone(mix(C.faint, C.charcoal, 0.3 + rand() * 0.3))
          c.beginPath(); c.moveTo(-s, 1); c.lineTo(-s * 0.3, -s); c.lineTo(s * 0.8, -s * 0.5); c.lineTo(s, 2); c.fill()
        })
      }
    },

    unknown(pen, d, { L, z }) {
      const g = pen.g
      const r = d.rect
      // The error plate: a stage this page has never heard of.
      pen.floor(z + 0.01, () => {
        g.beginPath(); rr(g, r.x + 0.3, r.y + 0.3, r.w - 0.6, r.h - 0.6, 0.3)
        g.strokeStyle = pen.light ? C.magenta : A.dim(C.muted); g.lineWidth = 0.07; g.setLineDash([0.3, 0.2]); g.stroke(); g.setLineDash([])
      })
      const [sx, sy] = L(0.12, 0.2)
      pen.drum(sx, sy, z, 0.07, 1.6, mix(STEEL, C.white, 0.1))
      pen.at(sx, sy, z + 1.75, (c) => {
        c.beginPath(); rr(c, -8, -8, 16, 16, 4); c.fillStyle = pen.light ? C.magenta : A.dim(C.muted); c.fill()
        A.icon(c, 'question', 13, C.charcoal)
      })
    },
  }

  // Where a district's siren lamp sits: on the corner of its back walls, or on the gate's lintel.
  // The Alarm Bay and the tower have lamps of their own; the Hand-off Pad never has one.
  function sirenSpot(d, wall) {
    const r = d.rect
    if (d.id === 'alarm') return null
    if (d.id === 'gate') return { x: r.x + r.w / 2, y: r.y + r.h / 2, z: d.lift + GATE.top + 0.46 }
    if (d.walls.includes('x') && d.walls.includes('y')) return { x: r.x + wall / 2, y: r.y + wall / 2, z: d.lift + d.wallHeight }
    if (d.walls.includes('x')) return { x: r.x + wall / 2, y: r.y + 0.9, z: d.lift + d.wallHeight }
    return null
  }

  // Tall things that stand above a district's walls, for the area its light covers: [x, y, w, d, top].
  const TALL = { forge: (r, w) => [r.x + w, r.y + w, 2.6, 2.4, 4.9], tower: (r) => [r.x + r.w - 3, r.y + 0.1, 2.8, 2.8, 7.4] }

  function district(pen, d, world, out) {
    const g = pen.g
    const { geo, pieces } = plan()
    const r = d.rect
    const z = d.lift
    // The Alarm Bay shows no pink at all until a job needs a human.
    const hue = !pen.light && d.litOnly ? C.faint : A.hue(d.hue)
    const base = mix(STEEL, hue, 0.1)
    const L = (fx, fy) => [r.x + fx * r.w, r.y + fy * r.h]
    pen.block(r.x, r.y, 0, r.w, r.h, z, base, { r: 0.55, top: mix(FLOOR, hue, d.litOnly ? 0.2 : 0.16) })
    // Floor seams, and the paths that run across the floor to a station.
    pen.floor(z, () => {
      g.strokeStyle = alpha(C.black, 0.15); g.lineWidth = 0.035
      g.beginPath()
      for (let x = Math.ceil(r.x + 0.6); x < r.x + r.w - 0.5; x++) { g.moveTo(x, r.y + 0.4); g.lineTo(x, r.y + r.h - 0.4) }
      for (let y = Math.ceil(r.y + 0.6); y < r.y + r.h - 0.5; y++) { g.moveTo(r.x + 0.4, y); g.lineTo(r.x + r.w - 0.4, y) }
      g.stroke()
    })
    for (const kind of ['chute', 'rescue', 'belt']) for (const p of pieces) if (p.inside === d.id && p.kind === kind) path(pen, p, p.from, p.to, z + 0.01, z + 0.01)
    if (d.walls) walls(pen, d, base, out.occluders)
    hatch(pen, d)
    const ctx = { L, z, hue, pads: world.pads.filter((p) => p.district === d.id), rings: d.id === 'lens' ? world.rings : [], occluders: out.occluders }
    const fixtures = ROOMS[d.id] ? ROOMS[d.id](pen, d, ctx) : null
    if (fixtures) out.fixtures[d.id] = fixtures
    // The housing of its siren lamp. The lamp itself is the renderer's, and dark unless a job needs a human.
    const spot = sirenSpot(d, geo.wall)
    if (spot) {
      pen.drum(spot.x, spot.y, spot.z, 0.14, 0.1, mix(STEEL, C.white, 0.14))
      out.beacons.push({ x: spot.x, y: spot.y, z: spot.z + 0.1, district: d.id })
    }

    // What this district lights: its box up to the top of its walls, and anything taller in it.
    const hull = (x, y, w, dd, top, m) => [pen.pt(x - m, y + dd + m, -0.1), pen.pt(x + w + m, y + dd + m, -0.1), pen.pt(x + w + m, y - m, -0.1), pen.pt(x + w + m, y - m, top), pen.pt(x - m, y - m, top), pen.pt(x - m, y + dd + m, top)]
    const hulls = [hull(r.x, r.y, r.w, r.h, z + Math.max(d.wallHeight + 0.5, 2.9), 0.35)]
    if (TALL[d.id]) { const [x, y, w, dd, top] = TALL[d.id](r, geo.wall); hulls.push(hull(x, y, w, dd, z + top, 0.2)) }
    out.hulls.set(d.id, hulls)
  }

  // ---- Overhead: the rework rail, the tube ------------------------------------------

  function rail(pen) {
    const { geo } = plan()
    const g = pen.g
    const color = pen.tone(mix(STEEL, C.amber, 0.26))
    const post = pen.tone(mix(STEEL, C.white, 0.04))
    for (const e of geo.edges.filter((x) => x.kind === 'rail')) {
      const [p, q] = [geo.nodes.get(e.a), geo.nodes.get(e.b)]
      if (!p.z && !q.z) continue
      const lift = (n) => OW.state.liftAt(n.x, n.y)
      if (p.z && q.z) {
        // A pylon under each joint, then the rail itself with a lighter top edge.
        for (const n of [p, q]) pen.line([[n.x, n.y, n.z], [n.x, n.y, lift(n)]], 3.4, post)
        pen.line([[p.x, p.y, p.z], [q.x, q.y, q.z]], 5.5, color)
        pen.line([[p.x, p.y, p.z + 0.05], [q.x, q.y, q.z + 0.05]], 1.4, pen.tone(mix(C.amber, C.white, 0.2)), [7, 9])
      } else {
        // A hoist: the mast at each end of the rail.
        const n = p.z ? p : q
        pen.line([[n.x, n.y, n.z], [n.x, n.y, lift(n)]], 4.2, post)
        pen.disc(n.x, n.y, lift(n) + 0.01, 0.34, pen.tone(mix(STEEL, C.amber, 0.2)))
      }
    }
    for (const [name, n] of geo.nodes) {
      if (!name.startsWith('rail') || !n.z) continue
      const p = pen.pt(n.x, n.y, n.z)
      g.fillStyle = pen.tone(mix(C.amber, C.black, 0.2))
      g.beginPath(); g.ellipse(p.x, p.y, 6.5 * pen.k, 3.4 * pen.k, 0, 0, Math.PI * 2); g.fill()
    }
  }

  // The pneumatic tube from the tracker: in over the island's edge and down onto the sorting bench.
  function tube(pen) {
    const { geo } = plan()
    const g = pen.g
    const [a, b] = [geo.nodes.get('tube'), geo.nodes.get('intake')]
    const lift = OW.state.liftAt(b.x, b.y)
    const out = { x: a.x + (a.x - b.x) * 0.5, y: a.y + (a.y - b.y) * 0.5 }
    const end = along(b, a, 1.9)
    const pts = [[out.x, out.y, a.z - 0.5], [a.x, a.y, a.z], [end.x, end.y, lift + 1.25]]
    for (const t of [0.3, 0.72]) {
      const [x, y] = [a.x + (end.x - a.x) * t, a.y + (end.y - a.y) * t]
      pen.line([[x, y, OW.state.liftAt(x, y)], [x, y, a.z + (lift + 1.25 - a.z) * t]], 2.6, pen.tone(mix(STEEL, C.white, 0.06)))
    }
    const [p0, p1, p2] = pts.map(([x, y, z]) => pen.pt(x, y, z))
    const glass = g.createLinearGradient(p0.x, p0.y, p1.x, p1.y)
    glass.addColorStop(0, alpha(C.cyan, 0)); glass.addColorStop(1, alpha(mix(C.cyan, C.lifted, pen.light ? 0.35 : 0.75), 0.75))
    g.lineCap = 'round'; g.lineJoin = 'round'
    g.strokeStyle = glass; g.lineWidth = Math.max(2, 13 * pen.k)
    g.beginPath(); g.moveTo(p0.x, p0.y); g.lineTo(p1.x, p1.y); g.stroke()
    g.strokeStyle = alpha(mix(C.cyan, C.lifted, pen.light ? 0.35 : 0.75), 0.75)
    g.beginPath(); g.moveTo(p1.x, p1.y); g.lineTo(p2.x, p2.y); g.stroke()
    g.strokeStyle = alpha(C.white, pen.light ? 0.3 : 0.1); g.lineWidth = Math.max(1, 2.2 * pen.k)
    g.beginPath(); g.moveTo(p1.x - 2 * pen.k, p1.y - 4 * pen.k); g.lineTo(p2.x - 2 * pen.k, p2.y - 4 * pen.k); g.stroke()
    pen.drum(end.x, end.y, lift + 0.95, 0.3, 0.36, mix(STEEL, C.cyan, 0.2))
    caption(pen, 'tracker', a.x, a.y, 0, false)
  }

  // The harbor's fixed parts: a pier and a bollard per dock, and the crane at the quay.
  function quay(pen, world) {
    const { geo } = plan()
    for (const dock of world.docks) {
      pen.block(dock.x - 0.28, dock.y - 0.9, 0, 0.56, 1.5, 0.14, mix(STEEL, C.white, 0.08), { r: 0.1 })
      pen.drum(dock.x, dock.y - 0.72, 0.14, 0.13, 0.36, dock.color && pen.light ? dock.color : mix(STEEL, C.white, 0.2))
    }
    const d = geo.nodes.get('dock')
    const [mx, my] = [d.x + 1.1, d.y - 1.1]
    pen.block(mx - 0.4, my - 0.4, 0, 0.8, 0.8, 0.3, mix(STEEL, C.blue, 0.2), { r: 0.14 })
    pen.drum(mx, my, 0.3, 0.13, 3.0, mix(STEEL, C.white, 0.1))
    pen.line([[mx - 0.5, my + 0.5, 3.0], [d.x + 0.5, d.y + 0.5, 3.35]], 5, pen.tone(mix(STEEL, C.blue, 0.3)))
    pen.line([[mx, my, 3.7], [d.x + 0.5, d.y + 0.5, 3.35]], 1.3, pen.tone(C.muted))
    pen.line([[mx, my, 3.3], [mx, my, 3.7]], 3, pen.tone(mix(STEEL, C.white, 0.1)))
    pen.disc(d.x, d.y, 0.01, 0.62, pen.tone(mix(STEEL, C.blue, 0.26)))
    return { crane: { x: d.x + 0.5, y: d.y + 0.5, z: 3.35 }, dock: { x: d.x, y: d.y } }
  }

  // ---- bake -----------------------------------------------------------------------------

  // Draw the whole of the scenery with this pen. -> what the renderer needs to know about it.
  // `flume` (a chute edge, `a>b`): the pass for that flume's own layer, on a lit pen without
  // glows. Only that flume is drawn; everything else erases what it covers of it.
  function bake(pen, world, size, guard, { flume = null } = {}) {
    if (flume) { pen = { ...pen, flume }; pen.g.globalCompositeOperation = 'destination-out' }
    const { geo, pieces } = plan()
    const out = { occluders: [], hulls: new Map(), fixtures: {}, falls: [], belts: [], beacons: [] }
    if (!pen.light) guard('the sky', () => sky(pen, size))
    guard('the island', () => { out.falls = island(pen, size) })
    guard('the outcrops', () => outcrops(pen))
    const order = [...world.districts].sort((p, q) => (p.rect.x + p.rect.y) - (q.rect.x + q.rect.y))
    // Each section of a flume over open ground bakes right after the last
    // district it stands in front of, or with the paths if it is in front of none.
    const flumes = new Map([[null, []], ...order.map((d) => [d.id, []])])
    for (const p of pieces) {
      if (p.inside !== null || !p.slide) continue
      for (const s of slideSections(p)) {
        let last = null
        for (const d of order) if (standsInFront(s.points, d.rect)) last = d.id
        flumes.get(last).push(s)
      }
    }
    guard('the paths', () => {
      for (const kind of ['chute', 'rescue', 'belt']) for (const p of pieces) if (p.inside === null && p.kind === kind && !p.slide) groundPath(pen, p)
      drawSections(pen, flumes.get(null))
      // Where paths meet off a district: a node dot, as on a map.
      for (const [name, n] of geo.nodes) {
        if (n.station || n.z || name.startsWith('rail')) continue
        pen.disc(n.x, n.y, 0.01, 0.5, pen.tone(mix(STEEL, C.blue, 0.2)))
        pen.disc(n.x, n.y, 0.02, 0.26, pen.tone(mix(STEEL, C.white, 0.2)))
      }
    })
    guard('the quay', () => { out.fixtures.quay = quay(pen, world) })
    for (const d of order) {
      guard(`district ${d.id}`, () => district(pen, d, world, out))
      if (flumes.get(d.id).length) guard(`the flumes after ${d.id}`, () => drawSections(pen, flumes.get(d.id)))
    }
    // The names go on after the flumes, so a flume standing in front never hides one.
    guard('the district names', () => { for (const d of order) caption(pen, d.name, d.caption.x, d.caption.y, 0, true) })
    guard('the rework rail', () => rail(pen))
    guard('the tube', () => tube(pen))
    // The stretches of belt that visibly move: open ground, between the slopes.
    for (const p of pieces) {
      if (p.kind !== 'belt' || p.inside !== null) continue
      const len = Math.hypot(p.to.x - p.from.x, p.to.y - p.from.y)
      const [ra, rb] = [p.lifts[0] ? Math.min(RAMP, len / 2) : 0, p.lifts[1] ? Math.min(RAMP, len / 2) : 0]
      if (len - ra - rb > 0.6) out.belts.push({ a: along(p.from, p.to, ra), b: along(p.to, p.from, rb), edge: `${p.a}>${p.b}` })
    }
    if (flume) pen.g.globalCompositeOperation = 'source-over'
    return out
  }

  OW.scene = { bake, plan, caption, sign, GATE }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
