/* Opal Works: products. One object per job, and the thing you click.

   A code job is a crystal that is cut into a gem in the Opal mark's shape; each
   stage the job clears lights one facet in that stage's hue. A files job is a
   canister of stacked discs that light the same way. A job that delivers both
   is a gem with a canister chained to it. What the job is like rides on it:

     risk        high: a crate with hazard stripes; medium: one amber strap
     surfaces    ui: a painted band; security: a padlock; db: a small cylinder
     rescoped    a corner cut off the crystal
     round > 1   one patch (a tape cross) per extra round
     repo        a pennant in the repo's color, the board's color for it
     reopened    a RETURN sticker
     split       a small parcel per other repo, in that repo's color
     cost        a faint counter above it, its cost and its tokens in turn
     escalated   a placard with the cause's shape: a padlock (or a key), a
                 bolt, a cog, a fork, a burst

   Verdicts are seals: a check for PASS, a wrench for CHANGES, an X for a failed
   gate; a reviewer on trial gets an outline, not a fill. Never color alone.

   Everything here draws around (0, 0), the product's spot on the floor, in
   pixels at zoom 1 with y down. Job titles never reach this file: only the
   job's number is written, on the canvas. */
(function (OW) {
  const A = OW.art
  const { C, mix, alpha, rr, icon, clamp } = A
  const T = OW.tables
  const MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
  const SANS = '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'

  // One hue per stage cleared, in T.facets' order: the district's hue.
  const FACET = {
    intake: C.cyan, spec: C.blue, build: C.purple, gate: mix(C.cyan, C.blue, 0.5),
    review: mix(C.blue, C.purple, 0.5), approve: '#b79bfd', merging: '#8cf6ff',
  }
  const HUES = T.facets.map((f) => FACET[f] || C.cyan)
  const GLASS = mix(C.lifted, C.steel, 0.25)
  const TAPE = mix(C.text, C.amber, 0.22)
  const MAX_PATCHES = 5

  const lerp = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
  function fill(g, points, color) {
    g.beginPath()
    points.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])))
    g.closePath()
    g.fillStyle = color
    g.fill()
  }
  // A rejected job's product has had the color taken out of it.
  const faded = (hex) => mix(mix(hex, C.faint, 0.82), C.black, 0.25)

  // ---- What it stands on --------------------------------------------------------

  function base(view) {
    if (view.stage === 'rejected') return 'none'
    if (view.done) return view.compact ? 'none' : 'plinth'
    if (view.risk === 'high' || view.stage === 'handoff') return 'crate'
    return 'pallet'
  }
  const TOP = { none: 0, pallet: 5, crate: 11, plinth: 13 }

  function pallet(g, view) {
    const side = g.createLinearGradient(-24, 0, 24, 0)
    side.addColorStop(0, mix(C.lifted, C.white, 0.05)); side.addColorStop(1, C.steel)
    g.fillStyle = side
    g.beginPath(); g.ellipse(0, 0, 24, 9.5, 0, 0, Math.PI * 2); g.fill()
    g.fillRect(-24, -5, 48, 5)
    g.fillStyle = mix(C.lifted, C.white, 0.16)
    g.beginPath(); g.ellipse(0, -5, 24, 9.5, 0, 0, Math.PI * 2); g.fill()
    if (view.surfaces.includes('ui')) {
      // ui: a band of paint around the rim.
      g.strokeStyle = '#8cf6ff'; g.lineWidth = 2.2
      g.beginPath(); g.ellipse(0, -4.2, 23.2, 9, 0, 0.12, Math.PI - 0.12); g.stroke()
    }
    if (view.risk === 'medium') {
      // Medium risk: one amber strap, with its buckle.
      fill(g, [[-3.5, 3.6], [3.5, 3.6], [3.5, 9.6], [-3.5, 9.6]], C.amber)
      fill(g, [[-3.5, 5.6], [3.5, 5.6], [3.5, 7.4], [-3.5, 7.4]], mix(C.amber, C.black, 0.45))
    }
  }

  function stripes(g, face, a, b) {
    g.save()
    g.beginPath(); face.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]))); g.closePath(); g.clip()
    g.fillStyle = a; g.fillRect(-30, -30, 60, 50)
    g.fillStyle = b
    for (let x = -60; x < 40; x += 9) fill(g, [[x, 16], [x + 4.5, 16], [x + 24.5, -24], [x + 20, -24]], b)
    g.restore()
  }

  function crate(g, view) {
    const left = [[-23, -11], [0, 0], [0, 11], [-23, 0]]
    const right = [[0, 0], [23, -11], [23, 0], [0, 11]]
    if (view.risk === 'high') {
      // High risk: hazard stripes. Amber, not magenta: this is care, not an alarm.
      stripes(g, left, C.charcoal, C.amber)
      stripes(g, right, C.charcoal, mix(C.amber, C.black, 0.32))
    } else {
      fill(g, left, mix(C.lifted, C.amber, 0.16)); fill(g, right, mix(C.steel, C.amber, 0.1))
      for (const face of [left, right]) fill(g, [lerp(face[0], face[3], 0.42), lerp(face[1], face[2], 0.42), lerp(face[1], face[2], 0.58), lerp(face[0], face[3], 0.58)], alpha(C.black, 0.25))
    }
    fill(g, [[0, -22], [23, -11], [0, 0], [-23, -11]], mix(C.lifted, C.white, 0.14))
    if (view.surfaces.includes('ui')) {
      g.strokeStyle = '#8cf6ff'; g.lineWidth = 2.2; g.lineJoin = 'round'
      g.beginPath(); g.moveTo(-22, -10.4); g.lineTo(0, 0.6); g.lineTo(22, -10.4); g.stroke()
    }
    if (view.stage === 'handoff') {
      // Ready for pickup: a tag on a string.
      g.strokeStyle = C.muted; g.lineWidth = 0.9
      g.beginPath(); g.moveTo(-15, -6); g.lineTo(-19, 4); g.stroke()
      g.save(); g.translate(-20, 9); g.rotate(-0.25)
      g.beginPath(); rr(g, -6, -5, 12, 10, 2.5); g.fillStyle = C.amber; g.fill()
      g.beginPath(); g.arc(0, -2.2, 1.3, 0, Math.PI * 2); g.fillStyle = C.charcoal; g.fill()
      g.restore()
    }
  }

  function plinth(g) {
    fill(g, [[-15, -13], [0, -5.5], [0, 7.5], [-15, 0]], mix(C.lifted, C.purple, 0.3))
    fill(g, [[0, -5.5], [15, -13], [15, 0], [0, 7.5]], mix(C.steel, C.purple, 0.22))
    fill(g, [[0, -20.5], [15, -13], [0, -5.5], [-15, -13]], mix(C.lifted, C.purple, 0.5))
  }

  // ---- The crystal, the gem, the canister --------------------------------------

  // Rough and uncut: what comes down the tube.
  function crystal(g, o, ink) {
    const tint = ink(o.facets >= 1 ? mix(C.blue, C.lifted, 0.42) : mix(C.cyan, C.lifted, 0.58))
    let [a, b, c, d, e, f, bottom] = [[-15, -3], [-20, -18], [-10, -36], [5, -40], [17, -24], [13, -5], [-1, 0]]
    const m = [-2, -20]
    let top = [c, d, e, m]
    if (o.view.rescoped) {
      // Rescoped: intake cut it down to size.
      const [d1, d2] = [lerp(d, c, 0.55), lerp(d, e, 0.5)]
      top = [c, d1, d2, e, m]
      fill(g, [d1, d2, lerp(d, m, 0.3)], mix(tint, C.white, 0.75))
    }
    fill(g, [a, b, c, m], mix(tint, C.white, 0.16))
    fill(g, top, mix(tint, C.white, 0.34))
    fill(g, [e, f, bottom, m], mix(tint, C.black, 0.32))
    fill(g, [bottom, a, m], mix(tint, C.black, 0.12))
  }

  // Lighter above and to the left, darker below and to the right: a cut stone.
  const SHADE = [0.14, -0.04, -0.3, -0.16, 0.08, 0.3]
  // Clockwise from the upper left: intake, spec, build, gate, review, approve. The table in the middle is the merge.
  const FACET_OF_STAGE = [5, 0, 1, 2, 3, 4]
  const shaded = (hex, s) => (s >= 0 ? mix(hex, C.white, s) : mix(hex, C.black, -s))

  function gem(g, o, ink) {
    const R = 21
    const cy = -R - 4
    let outer = [0, 1, 2, 3, 4, 5].map((i) => { const a = ((-90 + 60 * i) * Math.PI) / 180; return [Math.cos(a) * R, cy + Math.sin(a) * R] })
    const inner = outer.map((p) => [p[0] * 0.46, cy + (p[1] - cy) * 0.46])
    const lit = new Array(6).fill(null)
    for (let s = 0; s < Math.min(6, o.facets); s++) lit[FACET_OF_STAGE[s]] = HUES[s]
    const last = o.facets > 0 ? HUES[Math.min(o.facets, 7) - 1] : null
    if (last && !o.faded && o.glow !== false) {
      const glow = g.createRadialGradient(0, cy, 2, 0, cy, 36)
      glow.addColorStop(0, alpha(last, 0.16 + 0.03 * o.facets)); glow.addColorStop(1, alpha(last, 0))
      g.save(); g.globalCompositeOperation = 'lighter'; g.fillStyle = glow; g.fillRect(-36, cy - 36, 72, 72); g.restore()
    }
    const cut = o.view.rescoped ? [lerp(outer[1], outer[0], 0.45), lerp(outer[1], outer[2], 0.45)] : null
    for (let i = 0; i < 6; i++) {
      const j = (i + 1) % 6
      let [p, q] = [outer[i], outer[j]]
      if (cut && j === 1) q = cut[0]
      if (cut && i === 1) p = cut[1]
      const color = lit[i] ? shaded(lit[i], SHADE[i]) : shaded(GLASS, SHADE[i] * 0.55)
      fill(g, [p, q, inner[j], inner[i]], ink(color))
    }
    // Rescoped: the corner intake cut off, bright where the cut is fresh.
    if (cut) fill(g, [cut[0], cut[1], inner[1]], ink(mix(lit[0] || GLASS, C.white, 0.7)))
    const table = o.facets >= 7 ? mix(HUES[6], C.white, 0.35) : last ? mix(GLASS, last, 0.3) : mix(GLASS, C.white, 0.08)
    fill(g, inner, ink(table))
    if (o.facets >= 7 && !o.faded) {
      const tw = o.calm ? 0.8 : 0.55 + 0.45 * Math.sin(o.t * 2.1 + o.phase * 6)
      g.save(); g.globalAlpha *= tw; g.translate(-7, cy - 9); icon(g, 'star', 9, C.white); g.restore()
    }
    patches(g, o, [[-9, cy + 9], [9, cy + 7], [-1, cy - 13], [10, cy - 8], [-11, cy - 6]])
  }

  function patches(g, o, spots) {
    const n = Math.min(MAX_PATCHES, Math.max(0, o.view.round - 1))
    for (let i = 0; i < n; i++) {
      const s = i === n - 1 ? A.pop(o.patchPop) : 1
      g.save(); g.translate(spots[i][0], spots[i][1]); g.rotate(0.3 + i * 0.9); g.scale(s, s)
      icon(g, 'patch', 9.5, o.faded ? C.faint : TAPE)
      g.restore()
    }
  }

  // Blank with a paper label at first; then seven stacked discs that light like the gem's facets.
  function canister(g, o, ink) {
    const [w, h, ry] = [13, 35, 5]
    const side = (a, b) => { const s = g.createLinearGradient(-w, 0, w, 0); s.addColorStop(0, ink(a)); s.addColorStop(1, ink(b)); return s }
    if (o.raw) {
      g.fillStyle = side(mix(C.lifted, C.white, 0.2), C.steel)
      g.beginPath(); g.ellipse(0, 0, w, ry, 0, 0, Math.PI * 2); g.fill()
      g.fillRect(-w, -h, w * 2, h)
      g.beginPath(); rr(g, -8.5, -26, 17, 13, 2); g.fillStyle = ink(mix(C.text, C.lifted, 0.12)); g.fill()
      g.fillStyle = ink(C.faint)
      g.fillRect(-5.5, -22, 11, 1.6); g.fillRect(-5.5, -18.5, 7, 1.6)
    } else {
      const dh = h / 7
      for (let i = 0; i < 7; i++) {
        const on = i < o.facets
        const y = -i * dh
        g.fillStyle = on ? side(mix(HUES[i], C.white, 0.22), mix(HUES[i], C.black, 0.4)) : side(mix(GLASS, C.white, 0.1), mix(GLASS, C.black, 0.35))
        g.beginPath(); g.ellipse(0, y, w, ry, 0, 0, Math.PI); g.fill()
        g.fillRect(-w, y - dh, w * 2, dh)
        g.fillStyle = alpha(C.black, 0.28)
        g.beginPath(); g.ellipse(0, y - dh, w, ry, 0, 0, Math.PI); g.ellipse(0, y - dh - 0.9, w, ry, 0, Math.PI, 0, true); g.fill()
      }
    }
    g.fillStyle = ink(o.raw ? mix(C.lifted, C.white, 0.3) : mix(GLASS, C.white, 0.3))
    g.beginPath(); g.ellipse(0, -h, w, ry, 0, 0, Math.PI * 2); g.fill()
    if (!o.raw) {
      // Sealed: a wax seal on the lid, and a tag with how many files are in it.
      g.fillStyle = ink('#93bbfa'); g.beginPath(); g.ellipse(0, -h, 5, 2.2, 0, 0, Math.PI * 2); g.fill()
      const n = o.view.filesCount
      if (n !== null && !o.small) {
        g.strokeStyle = C.muted; g.lineWidth = 0.8
        g.beginPath(); g.moveTo(w - 1, -h + 2); g.lineTo(w + 5, -h + 8); g.stroke()
        g.beginPath(); rr(g, w + 1.5, -h + 7, 12, 10, 2.5); g.fillStyle = ink(mix(C.text, C.lifted, 0.1)); g.fill()
        g.fillStyle = C.charcoal; g.font = `700 8px ${MONO}`; g.textAlign = 'center'; g.textBaseline = 'middle'
        g.fillText(String(Math.min(n, 99)), w + 7.5, -h + 12.4)
      }
    }
    if (o.view.kind === 'files') patches(g, o, [[-5, -9], [6, -19], [-4, -28], [5, -6], [0, -15]])
  }

  function item(g, o) {
    const ink = o.faded ? faded : (hex) => hex
    const kind = o.view.kind
    const float = o.raw || kind === 'files' || o.faded || o.calm ? 0 : Math.sin(o.t * 1.7 + o.phase * 6) * 1.4
    if (kind === 'files') return canister(g, o, ink)
    if (kind === 'both') {
      g.save(); g.translate(-9, float); g.scale(0.84, 0.84); (o.raw ? crystal : gem)(g, o, ink); g.restore()
      // The chain between them.
      if (!o.raw) { g.fillStyle = ink(C.muted); for (let i = 0; i < 4; i++) { g.beginPath(); g.arc(3 + i * 3.4, -7 + Math.sin((i / 3) * Math.PI) * 3, 1.3, 0, Math.PI * 2); g.fill() } }
      g.save(); g.translate(20, 1); g.scale(0.62, 0.62); canister(g, { ...o, small: true }, ink); g.restore()
      if (o.raw) fill(g, [[11, -14], [29, -14], [29, -11], [11, -11]], ink(C.amber))
      return
    }
    g.save(); g.translate(0, float)
    ;(o.raw ? crystal : gem)(g, o, ink)
    g.restore()
  }

  const height = (view, raw) => TOP[base(view)] + (view.kind === 'files' ? 42 : raw ? 44 : 52)

  // ---- The product: base, item, and what is tied to it --------------------------

  // o: { view, facets, raw, t, phase, calm, selected, pulse, patchPop, carried, blink, glow }
  // (glow false: no soft light around it, when the page is giving things up for speed)
  function body(g, o) {
    const view = o.view
    const kind = base(view)
    o = { ...o, faded: view.stage === 'rejected', phase: o.phase || 0, patchPop: o.patchPop === undefined ? 1 : o.patchPop }
    if (!o.carried) {
      g.fillStyle = alpha(C.black, 0.42)
      g.beginPath(); g.ellipse(0, 1, 27, 10.5, 0, 0, Math.PI * 2); g.fill()
      if (view.live) {
        // The board's pulse on a running card, here a ring under a running product.
        g.strokeStyle = alpha(C.cyan, 0.22 + 0.5 * o.pulse); g.lineWidth = 2
        g.beginPath(); g.ellipse(0, 1, 31 + 3 * o.pulse, 13 + 1.5 * o.pulse, 0, 0, Math.PI * 2); g.stroke()
      }
      if (view.stage === 'needs-human' || !view.known) {
        g.strokeStyle = alpha(C.magenta, 0.75); g.lineWidth = 2
        g.beginPath(); g.ellipse(0, 1, 31, 13, 0, 0, Math.PI * 2); g.stroke()
      }
    }
    if (o.selected) {
      g.save()
      g.strokeStyle = C.cyan; g.lineWidth = 3
      if (o.glow !== false) { g.shadowColor = C.cyan; g.shadowBlur = 12 }
      g.beginPath(); g.ellipse(0, 1, 37, 16.5, 0, 0, Math.PI * 2); g.stroke()
      g.restore()
    }
    if (view.repoColor) {
      // The repo's pennant, behind the product.
      g.strokeStyle = C.muted; g.lineWidth = 1.3; g.lineCap = 'round'
      g.beginPath(); g.moveTo(19, -TOP[kind] + 1); g.lineTo(19, -TOP[kind] - 44); g.stroke()
      fill(g, [[19.6, -TOP[kind] - 44], [33, -TOP[kind] - 39.5], [19.6, -TOP[kind] - 35]], view.repoColor)
    }
    if (view.stage === 'needs-human') {
      // Why it is waiting for a person, as a shape on a placard: it stays for as long as the job does.
      const cause = OW.alarm.cause(view.cause ? view.cause.kind : 'unknown')
      const key = Boolean(view.cause && view.cause.keyNeeded)
      g.strokeStyle = C.muted; g.lineWidth = 1.4; g.lineCap = 'round'
      g.beginPath(); g.moveTo(-23, -TOP[kind] + 2); g.lineTo(-23, -TOP[kind] - 30); g.stroke()
      g.save(); g.translate(-23, -TOP[kind] - 37)
      g.beginPath(); rr(g, -9.5, -9, 19, 18, 5); g.fillStyle = C.magenta; g.fill()
      g.globalAlpha *= key ? 0.45 + 0.55 * (o.blink === undefined ? 1 : o.blink) : 1
      icon(g, key ? 'key' : cause.icon, 14, C.charcoal)
      g.restore()
    }
    if (kind === 'pallet') pallet(g, view)
    else if (kind === 'crate') crate(g, view)
    else if (kind === 'plinth') plinth(g)

    g.save()
    g.translate(0, -TOP[kind])
    if (o.faded) { g.translate(3, 2); g.rotate(0.42) }
    item(g, o)
    g.restore()

    if (kind === 'plinth') {
      // Under glass, on the Done Shelf.
      g.beginPath(); rr(g, -19, -TOP[kind] - 58, 38, 58, 17)
      g.fillStyle = alpha(C.text, 0.055); g.fill()
      g.strokeStyle = alpha(C.white, 0.34); g.lineWidth = 1.4; g.lineCap = 'round'
      g.beginPath(); g.arc(-2, -TOP[kind] - 41, 17, Math.PI * 1.02, Math.PI * 1.36); g.stroke()
    }
    if (!o.faded && kind !== 'none') {
      const y = kind === 'crate' ? 1 : 4
      if (view.surfaces.includes('security')) {
        g.save(); g.translate(kind === 'crate' ? -12 : -17, y); icon(g, 'lock', 10, mix(C.text, C.lifted, 0.12)); g.restore()
      }
      if (view.surfaces.includes('db')) {
        // db: a small cylinder badge.
        g.save(); g.translate(kind === 'crate' ? 12 : 17, y)
        for (let i = 0; i < 3; i++) { g.fillStyle = i % 2 ? '#93bbfa' : C.blue; g.beginPath(); g.ellipse(0, 3 - i * 3, 4.6, 2.1, 0, 0, Math.PI * 2); g.fill() }
        g.restore()
      }
    }
    if (view.reopen && !view.done) {
      // Back from QA: a RETURN sticker, slapped on at an angle.
      g.save(); g.translate(-24, 12); g.rotate(-0.2)
      g.beginPath(); rr(g, -13, -4.5, 26, 9, 2); g.fillStyle = mix(C.text, C.lifted, 0.08); g.fill()
      g.fillStyle = C.charcoal; g.font = `800 6px ${SANS}`; g.textAlign = 'center'; g.textBaseline = 'middle'
      g.fillText('RETURN', 0, 0.4)
      g.restore()
    }
    if (!view.done) {
      // The other repos' parts: small parcels, in those repos' colors.
      view.splitColors.slice(0, 3).forEach((color, i) => {
        g.save(); g.translate(31 + i * 9, 5 - i * 2.5)
        const c = color || C.muted
        fill(g, [[-5, -6], [0, -3.5], [0, 3], [-5, 0.5]], mix(c, C.black, 0.25))
        fill(g, [[0, -3.5], [5, -6], [5, 0.5], [0, 3]], mix(c, C.black, 0.5))
        fill(g, [[0, -8.5], [5, -6], [0, -3.5], [-5, -6]], c)
        g.restore()
      })
    }
  }

  // ---- Seals: the board's chips, as stamps ---------------------------------------

  // The current round's gate and reviews, as the board's row of chips reads.
  function sealsOf(view) {
    const v = view.verdicts
    if (!view.round || !v || view.stage === 'rejected') return []
    const out = [{ name: 'gate', label: 'gate', verdict: v.gate, advisory: false }]
    if (v.gate === 'PASS') {
      for (const r of view.reviewers) out.push({ name: r, label: OW.data.SHORT[r] || r, verdict: v.reviews[r] || 'pending', advisory: view.advisory.includes(r) })
    }
    return out
  }

  // One seal, `s` across. waiting: the verdict this seal stands for is being worked on now.
  function seal(g, verdict, advisory, s, waiting) {
    const color = verdict === 'PASS' ? C.pass : verdict === 'CHANGES' ? C.amber : verdict === 'FAIL' || verdict === 'invalid' ? C.magenta : waiting ? C.cyan : C.faint
    const settled = verdict === 'PASS' || verdict === 'CHANGES' || verdict === 'FAIL'
    g.save()
    g.lineWidth = Math.max(1, s * 0.13)
    g.beginPath(); g.arc(0, 0, s * 0.5, 0, Math.PI * 2)
    if (settled && !advisory) {
      g.fillStyle = color; g.fill()
    } else {
      // On trial, or not in yet: an outline, not a fill.
      g.fillStyle = alpha(C.charcoal, 0.85); g.fill()
      if (advisory || !settled) g.setLineDash([s * 0.22, s * 0.16])
      g.strokeStyle = color; g.stroke()
      g.setLineDash([])
    }
    const ink = settled && !advisory ? C.charcoal : color
    icon(g, verdict === 'PASS' ? 'check' : verdict === 'CHANGES' ? 'wrench' : verdict === 'FAIL' ? 'x' : verdict === 'invalid' ? 'question' : 'dot', s * 0.92, ink)
    g.restore()
  }

  // A chip as on the board: a seal and the reviewer's short name.
  function chip(g, entry, k, waiting, side) {
    const px = clamp(9.5 * k, 8, 13)
    const s = px * 1.25
    g.font = `600 ${px}px ${MONO}`
    const w = g.measureText(entry.label).width
    const total = s + 4 + w + 6
    const x0 = side < 0 ? -total : 0
    g.beginPath(); rr(g, x0, -s / 2 - 2, total, s + 4, (s + 4) / 2)
    g.fillStyle = alpha(C.charcoal, 0.82); g.fill()
    g.save(); g.translate(x0 + s / 2 + 2, 0); seal(g, entry.verdict, entry.advisory, s, waiting); g.restore()
    g.fillStyle = entry.verdict === 'PASS' ? C.pass : entry.verdict === 'CHANGES' ? C.amber : entry.verdict === 'FAIL' || entry.verdict === 'invalid' ? C.magenta : waiting ? C.text : C.muted
    g.textAlign = 'left'; g.textBaseline = 'middle'
    g.fillText(entry.label, x0 + s + 5, 0.5)
  }

  // ---- What is written over a product --------------------------------------------

  // What the counter shows at page time ms: the cost, then the tokens, counterMs each, on one clock for every job.
  function counter(view, ms) {
    if (view.done) return null
    if (view.status === 'partial' || view.status === 'unavailable') return { kind: 'status', text: view.status }
    if (!(view.cost > 0)) return null
    if (Number.isFinite(view.tokens) && Math.floor(ms / T.timing.counterMs) % 2 === 1) return { kind: 'tokens', text: `${OW.data.shortTokens(view.tokens)} tokens` }
    return { kind: 'cost', text: view.cost < 0.005 ? '<$0.01' : `$${view.cost.toFixed(2)}` }
  }

  // Drawn in screen pixels around the product's spot; k is how large the product is drawn.
  function overlay(g, o) {
    const view = o.view
    const k = o.k
    const top = -height(view, o.raw) * k
    g.textAlign = 'center'
    g.lineJoin = 'round'
    // Never color alone: a job that waits on a person says so with a mark.
    const mark = !view.known ? 'question' : view.stage === 'needs-info' ? 'question' : view.stage === 'needs-human' ? 'bang' : view.stage === 'rejected' ? 'x' : null
    let y = top - 6 * k
    if (mark) {
      const s = clamp(17 * k, 11, 22)
      const color = !view.known || view.stage === 'needs-human' ? C.magenta : view.stage === 'needs-info' ? C.amber : C.muted
      const beat = view.stage === 'needs-info' && !o.calm ? 1 + 0.07 * Math.sin(o.t * 1.6) : 1
      g.save(); g.translate(0, y - s * 0.55); g.scale(beat, beat)
      // A speech bubble.
      g.beginPath(); rr(g, -s * 0.62, -s * 0.62, s * 1.24, s * 1.24, s * 0.42)
      g.moveTo(-s * 0.16, s * 0.6); g.lineTo(0, s * 0.92); g.lineTo(s * 0.2, s * 0.6); g.closePath()
      g.fillStyle = color; g.fill()
      icon(g, mark, s * 0.86, C.charcoal)
      g.restore()
      y -= s * 1.6
    }
    const shown = counter(view, o.ms)
    if (shown) {
      // The counter: faint, and it only moves when the cost does. The tokens reading is a plain cut, with no coin.
      const px = clamp(9 * k, 8, 12)
      const text = shown.text
      g.font = `500 ${px}px ${MONO}`
      const w = g.measureText(text).width
      const lift = (1 - A.easeOut(clamp(o.coinPop === undefined ? 1 : o.coinPop, 0, 1))) * 7
      const x = shown.kind === 'cost' ? -w / 2 + px * 0.42 : -w / 2
      g.globalAlpha = 0.72
      if (shown.kind === 'cost') {
        g.fillStyle = C.amber
        g.beginPath(); g.arc(-w / 2 - px * 0.2, y - px * 0.4 - lift, px * 0.33, 0, Math.PI * 2); g.fill()
      }
      g.textBaseline = 'alphabetic'; g.textAlign = 'left'
      g.lineWidth = 3; g.strokeStyle = alpha(C.black, 0.8)
      g.strokeText(text, x, y - lift)
      g.fillStyle = C.muted
      g.fillText(text, x, y - lift)
      g.globalAlpha = 1
      g.textAlign = 'center'
    }
    const px = clamp(11 * k, 8, 13)
    g.font = `600 ${px}px ${MONO}`
    g.textBaseline = 'top'
    g.lineWidth = 3
    g.strokeStyle = alpha(C.black, 0.9)
    const below = (view.reopen && !view.done ? 19 : 13) * k
    g.strokeText(view.num, 0, below)
    g.fillStyle = view.stage === 'needs-human' || !view.known ? C.magenta : view.stage === 'rejected' ? C.muted : C.text
    g.fillText(view.num, 0, below)
    // A finished job's verdicts are in the list and its panel; on the shelf it is a number under glass.
    const seals = view.done ? [] : sealsOf(view)
    if (seals.length) {
      const s = clamp(8.5 * k, 7, 11)
      const gap = s * 1.22
      const x0 = -((seals.length - 1) * gap) / 2
      seals.forEach((e, i) => {
        const fresh = o.sealPop && o.sealPop.name === e.name ? A.pop(o.sealPop.t) : 1
        g.save(); g.translate(x0 + i * gap, below + px + 3 + s / 2); g.scale(fresh, fresh)
        seal(g, e.verdict, e.advisory, s, e.verdict === 'pending' && (e.name === 'gate' ? view.stage === 'gate' : view.stage === 'review'))
        g.restore()
      })
    }
  }

  OW.goods = { body, overlay, counter, seal, chip, sealsOf, height, base, HUES, FACET }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
