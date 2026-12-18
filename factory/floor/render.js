/* Opal Works, layer 3: render and animation.

   Draws the island on one canvas and moves things toward where the world state
   says they are. It is never the source of truth: every pose here is on its
   way to a target from state.js.

   The scenery (scene.js) is drawn once per layout into two offscreen canvases,
   dim and lit; each frame the dim one is laid down and each district's lit
   area is faded in over it by how much work it has. The scrap flumes are
   baked dim in both, so no district lights them: each is lit on its own, by
   use, faded in from a layer of its own while a job slides down it, then out
   again. Over that, in depth order:
   the products, the crew, the people and the set pieces that change with the
   jobs. A product behind a wall is clipped by the wall, so the scenery never
   has to be redrawn. Over each product sits a transparent button, so a job can
   be hovered, focused, tabbed to and opened like any other control.

   Nothing here invents progress. Crews loop a motion while their stage runs;
   everything else happens because a poll saw it: a stage change, a gate
   result, a verdict, a decision, a new round, a cost that moved.

   When a job comes to need a human, the island has an accident (one per
   cause), a siren (a slowly turning cone of light, never a strobe) and a
   rescue: a cart carries the product to the Alarm Bay, where the alarm settles
   to a slow pulse for as long as the job waits. The timing of all of it is in
   alarm.js. When the factory can't be read the power goes out; when it can
   again, the lights come back left to right. The Tour camera moves in on
   whatever just happened, and an escalation always takes it; the Follow
   camera stays with one job. Outside the kiosk the camera can also be moved by
   hand (wheel, pinch, drag, double-click, keys): the view then holds until a
   camera is chosen or the Tour's next shot takes it back, and a hand on the
   Follow camera makes it the Map view. The arithmetic is camera.js's.

   Asked for less motion (the system's setting, or the Menu's), nothing shakes,
   bursts or travels: the camera cuts, the crew stand at their posts, and what
   happened is said by the product's place, its seals, a still beacon and the
   HUD. When frames come slowly the page gives things up in the order
   quality.js steps through: particles, then glow, then resolution.

   The renderer makes no sound. It says when a sound belongs (onSound), at the
   moment the thing it goes with is seen. */
(function (OW) {
  const T = OW.tables
  const TM = T.timing
  const AL = T.alarm
  const PW = T.power
  const TOUR = T.tour
  const FREE = T.free
  const CAM = OW.camera
  const CLOSEST = Math.max(TOUR.zoom, FREE.maxZoom) // as far in as any camera goes
  const ALARM = OW.alarm
  const A = OW.art
  const G = OW.goods
  const K = OW.cast
  const P = OW.props
  const { C, mix, alpha, clamp, ease } = A
  const { HALF_W, HALF_H, UP } = A
  const PRODUCT = 1.36 // how large a product is drawn, against the shapes in goods.js
  const ROBOT = 1.3
  const HANG = 1.9 // how far below the rework rail a product hangs
  const REVIEWER = new Map(T.reviewers.map((r, i) => [r.name, { ...r, index: i }]))
  const TRAIL = ['intake', 'spec', 'build', 'gate', 'review', 'approve', 'merging']

  const warned = new Set()
  function guard(what, draw) {
    try { draw() } catch (err) {
      if (!warned.has(what)) { warned.add(what); console.warn(`Opal Works: could not draw ${what}`, err) }
    }
  }

  function inside(poly, x, y) {
    let hit = false
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [a, b] = [poly[i], poly[j]]
      if ((a.y > y) !== (b.y > y) && x < ((b.x - a.x) * (y - a.y)) / (b.y - a.y) + a.x) hit = !hit
    }
    return hit
  }

  // create() -> the renderer, or null where a canvas can't be drawn on (the
  // page then shows the list instead).
  function create({ canvas, layer, places = null, still = false, reduced = false, camera = 'overview', free = false, quality = 'auto', onHover, onOpen, onDistrict = () => {}, onSound = () => {}, onHand = () => {} }) {
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    const geo = OW.state.geometry()
    const queue = OW.motion.createQueue()
    // Frozen for a screenshot, or asked for less motion: no ambient movement, no bursts, no travelling camera.
    let calm = still || reduced
    // What the page is drawing at: everything, or less of it to keep the frame rate (quality.js).
    const governor = OW.quality.createGovernor({ mode: still ? 'high' : quality })
    let q = governor.state()
    const sound = (name, opts) => guard('a sound', () => onSound(name, opts))
    const sprites = new Map() // job -> its product on screen
    const names = new Map() // district -> the button over its name
    const actors = new Map() // crew key -> a robot on screen
    const people = new Map() // who -> a person on screen
    const lights = new Map() // district -> how lit it is, 0..1
    const flumes = new Map([...OW.scene.plan().slides.keys()].map((key) => [key, 0])) // chute edge -> how lit its flume is, 0..1
    const reverse = new Map() // belt -> until when it runs backward
    const incidents = new Map() // job -> a live escalation: when the poll saw it, why, and where on the floor
    const power = new Map() // district -> how much of its light the power gives it, floor..1
    const juice = { on: true, since: -Infinity, run: 1 } // the power: on, or out because the factory can't be read
    const tour = { mode: camera, shot: null, follow: null } // the camera: overview, tour (and what it is watching) or follow (and whom)
    const look = { f: 1, cx: 0, cy: 0 } // the camera: how far in, and which point of the overview is mid-screen
    const fps = { at: 0, frames: 0, value: 0, work: 0, workMs: 0 } // frames a second, and the script's share of each
    let effects = []
    const particles = []
    const dimScene = document.createElement('canvas')
    const litScene = document.createElement('canvas')
    const flumeLayers = new Map() // chute edge -> its flume lit, on a canvas of its own: made when it first lights, dropped at each bake
    let baked = null
    let world = null
    let snapshot = null
    let home = { zoom: 1, ox: 0, oy: 0 } // the overview, fitted to the window
    let cam = home // where the camera is now
    let hand = null // the view someone moved the camera to by hand, held until a camera is chosen; null when nobody has
    let bakeScale = 1 // the scenery is baked this much larger than the screen, for a camera to move in on
    let haze = 0 // the island's shift toward magenta while the siren is on
    const wash = { canvas: document.createElement('canvas'), box: null } // that shift, drawn once at the overview's size
    let jolt = { x: 0, y: 0 } // the shake at the moment of an accident
    let size = { w: 0, h: 0, dpr: 1 }
    let pen = null
    let sceneKey = null
    let selected = null
    let raf = 0
    let lastFrame = 0
    let amb = 0 // seconds of ambient time: what loops and breathes runs on it
    const t0 = performance.now()
    const cues = { gatePass: -Infinity, gateFail: -Infinity, slam: -Infinity, slamColor: C.purple, approved: -Infinity, flagUp: 0, boatsAway: new Map() }
    const shimmer = []
    const motes = []

    const screen = (x, y, z = 0) => ({
      x: (x - y) * HALF_W * cam.zoom + cam.ox,
      y: ((x + y) * HALF_H - z * UP) * cam.zoom + cam.oy,
    })

    // ---- Camera: the overview, fitted to the window; the Tour moves in from it ----

    // The scenery is baked for the overview. Where the camera has moved in, the
    // baked canvases are drawn through this transform; everything else is drawn
    // fresh at the camera's own zoom.
    const homeSpace = () => ctx.setTransform(size.dpr * look.f, 0, 0, size.dpr * look.f, size.dpr * (size.w / 2 - look.cx * look.f + jolt.x), size.dpr * (size.h / 2 - look.cy * look.f + jolt.y))
    const screenSpace = () => ctx.setTransform(size.dpr, 0, 0, size.dpr, 0, 0)
    const toHome = (p) => ({ x: (p.x - size.w / 2 - jolt.x) / look.f + look.cx, y: (p.y - size.h / 2 - jolt.y) / look.f + look.cy })
    const homePoint = (x, y, z = 0) => ({ x: (x - y) * HALF_W * home.zoom + home.ox, y: ((x + y) * HALF_H - z * UP) * home.zoom + home.oy })

    function aim() {
      cam = { zoom: home.zoom * look.f, ox: (home.ox - look.cx) * look.f + size.w / 2 + jolt.x, oy: (home.oy - look.cy) * look.f + size.h / 2 + jolt.y }
      pen = A.pen(ctx, cam, 1, { glows: q.glow })
    }

    // Where a camera looks to see a product, in the overview.
    // Asked for less motion, it looks at where the product belongs, not at it on its way: a cut, then stillness.
    const sight = (s) => (calm ? homePoint(s.target.x, s.target.y, s.target.z + 0.9) : homePoint(s.x, s.y, s.z + 0.9))

    function fit() {
      // Never more than two device pixels to one: past that it costs frames and shows nothing. Less, when frames are short.
      const dpr = Math.min(window.devicePixelRatio || 1, 2) * q.scale
      const w = canvas.clientWidth
      const h = canvas.clientHeight
      // A view moved to by hand is kept while the window is the size it was: only the resolution changed.
      const held = hand !== null && w === size.w && h === size.h
      size = { w, h, dpr }
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr)
      // Sharp when a camera is in close, as far as memory allows: always, where it can be moved by hand.
      // On a wall display the overview alone is baked one to one.
      bakeScale = free || tour.mode !== 'overview' ? clamp(Math.sqrt(TOUR.maxBakePixels / Math.max(1, w * h * dpr * dpr)), 1, free ? CLOSEST : TOUR.zoom) : 1
      for (const c of [dimScene, litScene]) { c.width = Math.round(w * dpr * bakeScale); c.height = Math.round(h * dpr * bakeScale) }
      let [x0, x1, y0, y1] = [Infinity, -Infinity, Infinity, -Infinity]
      for (const p of geo.outline) {
        const [sx, sy] = [(p.x - p.y) * HALF_W, (p.x + p.y) * HALF_H]
        x0 = Math.min(x0, sx); x1 = Math.max(x1, sx); y0 = Math.min(y0, sy); y1 = Math.max(y1, sy)
      }
      y1 += geo.depth * UP * 1.5
      y0 -= 3.4 * UP // the walls along the far edge stand above the ground
      // Room for the HUD: the title plate above, the pills below.
      const inset = { top: clamp(h * 0.035, 8, 40), bottom: clamp(h * 0.04, 8, 44), side: clamp(w * 0.015, 8, 28) }
      const zoom = Math.max(0.05, Math.min((w - inset.side * 2) / (x1 - x0), (h - inset.top - inset.bottom) / (y1 - y0)))
      home = {
        zoom,
        ox: w / 2 - ((x0 + x1) / 2) * zoom,
        oy: inset.top + (h - inset.top - inset.bottom) / 2 - ((y0 + y1) / 2) * zoom,
      }
      if (!held) { hand = null; look.f = 1; look.cx = w / 2; look.cy = h / 2 }
      aim()
      sceneKey = null
      wash.box = null
      place()
    }

    // The Tour camera: hold the overview; move in on what just happened; go back.
    // The Follow camera: stay with one job, wherever it goes.
    // Moved by hand, the camera holds that view instead.
    // The view never leaves the overview's frame, so it never leaves the island.
    function stepCamera(now, dt) {
      let want = { f: 1, cx: size.w / 2, cy: size.h / 2 }
      let s = null
      if (hand) want = hand
      else if (tour.mode === 'tour' && tour.shot) {
        const shot = tour.shot
        s = sprites.get(shot.job)
        const busy = s && !s.leaving && (s.transit || s.ceremony || s.hold || s.wait || queue.state(s.id) !== null)
        if (busy) shot.until = Math.max(shot.until, now + TOUR.lingerMs)
        if (!s || s.leaving || now >= shot.until) { tour.shot = null; s = null }
      } else if (tour.mode === 'follow') {
        s = sprites.get(tour.follow)
        if (s && (s.leaving || s.wait)) s = null
      }
      if (s) want = CAM.focus(sight(s), size, TOUR.zoom)
      // Asked for less motion: the camera cuts, it doesn't travel.
      const pull = calm ? 1 : 1 - Math.exp(-dt / TOUR.easeMs)
      const before = `${look.f},${look.cx},${look.cy},${jolt.x},${jolt.y}`
      look.f += (want.f - look.f) * pull; look.cx += (want.cx - look.cx) * pull; look.cy += (want.cy - look.cy) * pull
      // There, near enough. A view moved to by hand at the same zoom is travelled to, not jumped to.
      if (Math.abs(look.f - want.f) < 0.002 && (!hand || Math.hypot(look.cx - want.cx, look.cy - want.cy) < 0.5)) { look.f = want.f; look.cx = want.cx; look.cy = want.cy }
      // Keep the view inside the overview's frame while it is on its way.
      Object.assign(look, CAM.clamp(look, size, CLOSEST))
      jolt = { x: 0, y: 0 }
      if (!calm) for (const inc of incidents.values()) { const j = ALARM.shake(now - inc.t0); jolt.x += j.x; jolt.y += j.y }
      if (before !== `${look.f},${look.cx},${look.cy},${jolt.x},${jolt.y}`) aim()
    }

    // ---- The camera, moved by hand ---------------------------------------------

    // `change` makes the new view from the one held (or, with none, the one on screen). The camera eases to
    // it; `direct` (a drag, a pinch) moves the camera itself as well, so the island stays under the finger.
    function byHand(change, direct = false) {
      const next = change(hand || look)
      // Out at the overview already, and still there: nothing was moved.
      if (next.f === 1 && !hand && look.f === 1) return
      tour.shot = null
      // All the way out is the overview again, not a view to hold.
      hand = next.f === 1 ? null : next
      if (direct) { Object.assign(look, change(look)); aim() }
      // A hand on the Follow camera: it is the Map view from here.
      if (tour.mode === 'follow') { tour.mode = 'overview'; onHand() }
      schedule()
    }

    // Move in on what was double-clicked: a product, or the district under the pointer (or under its name). The sea is nothing.
    function focusOn(target, p) {
      const b = target && target.closest ? target.closest('.product, .district') : null
      let to = null
      if (b && b.dataset.job) {
        const s = sprites.get(b.dataset.job)
        if (s) to = sight(s)
      } else if (baked) {
        const h = toHome(p)
        const d = b ? baked.hulls.get(b.dataset.district) : [...baked.hulls.values()].find((x) => x.hulls.some((poly) => inside(poly, h.x, h.y)))
        if (d) to = { x: (d.x0 + d.x1) / 2, y: (d.y0 + d.y1) / 2 }
      }
      if (to) byHand(() => CAM.focus(to, size, FREE.maxZoom))
    }

    // The wheel, the pointers and the double-click, on the island and the buttons over it: never on the HUD.
    function byPointer() {
      const pointers = new Map() // pointer -> where it is on the canvas
      let press = null // the first pointer down: where, on what, and whether it has become a drag
      let tap = null // the last tap of a finger or a pen: where and when
      let swallow = false // the click that ends a drag is not a click
      const at = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top } }
      // Two fingers: the point between them, and how far apart they are.
      const pinch = () => { const [a, b] = [...pointers.values()]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, span: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)) } }

      function down(e) {
        if (e.pointerType === 'mouse' && e.button !== 0) return
        swallow = false
        const p = at(e)
        pointers.set(e.pointerId, p)
        if (pointers.size === 1) press = { ...p, target: e.target, dragged: false }
        else if (press) press.dragged = true
        // The drag goes on when the pointer leaves the island, or the window.
        try { e.target.setPointerCapture(e.pointerId) } catch { /* the pointer is already gone */ }
      }

      function move(e) {
        const was = pointers.get(e.pointerId)
        if (!was || !press) return
        const p = at(e)
        if (pointers.size === 1) {
          pointers.set(e.pointerId, p)
          if (!press.dragged && !CAM.dragged(press, p, FREE.dragPx)) return
          // From where the press began, the first time: what was under the pointer then stays under it.
          const from = press.dragged ? was : press
          press.dragged = true
          return byHand((v) => CAM.pan(v, p.x - from.x, p.y - from.y, size, FREE.maxZoom), true)
        }
        // Two fingers pinch and carry the island with them; a third is ignored.
        if ([...pointers.keys()].indexOf(e.pointerId) > 1) return
        const a = pinch()
        pointers.set(e.pointerId, p)
        const b = pinch()
        byHand((v) => CAM.pan(CAM.zoomAt(v, a, (v.f * b.span) / a.span, size, FREE.maxZoom), b.x - a.x, b.y - a.y, size, FREE.maxZoom), true)
      }

      function up(e) {
        if (!pointers.delete(e.pointerId) || pointers.size || !press) return
        const p = at(e)
        if (press.dragged) {
          // The click a browser sends next, if it sends one, comes before any timer.
          tap = null
          swallow = true
          setTimeout(() => { swallow = false }, 0)
        } else if (e.type === 'pointerup' && e.pointerType !== 'mouse') {
          // A second tap, soon after the first and in the same place: a double-click by finger.
          const twice = tap !== null && e.timeStamp - tap.t <= FREE.doubleTapMs && !CAM.dragged(tap, p, FREE.dragPx)
          tap = twice ? null : { ...p, t: e.timeStamp }
          if (twice) focusOn(press.target, p)
        }
        press = null
      }

      for (const el of [canvas, layer, places]) {
        if (!el) continue
        el.addEventListener('wheel', (e) => {
          // The island zooms, not the page: a trackpad's pinch arrives as a wheel with Ctrl held.
          e.preventDefault()
          const d = e.deltaY * (e.deltaMode === 1 ? FREE.wheelLinePx : e.deltaMode === 2 ? size.h : 1)
          const p = at(e)
          byHand((v) => CAM.zoomAt(v, p, v.f * Math.exp(-d * (e.ctrlKey ? FREE.pinchRate : FREE.wheelRate)), size, FREE.maxZoom))
        }, { passive: false })
        el.addEventListener('pointerdown', down)
        el.addEventListener('dblclick', (e) => focusOn(e.target, at(e)))
        el.addEventListener('click', (e) => {
          if (!swallow) return
          swallow = false
          e.stopPropagation()
          e.preventDefault()
        }, true)
      }
      for (const type of ['pointermove', 'pointerup', 'pointercancel']) window.addEventListener(type, type === 'pointermove' ? move : up)
    }
    if (free) byPointer()

    // ---- Scenery: baked once per layout, in two variants ---------------------

    // What the scenery depends on. When it changes, the scenery is drawn again.
    const layoutKey = () => world.districts.map((d) => d.id).join(',')
      + '|' + world.pads.map((p) => `${p.station}${p.slot}:${p.x.toFixed(2)},${p.y.toFixed(2)},${p.scale.toFixed(2)}`).join(';')
      + '|' + world.docks.map((d) => d.color || '-').join(',')

    function bake() {
      let info = null
      for (const [scene, light] of [[dimScene, 0], [litScene, 1]]) {
        const g = scene.getContext('2d')
        g.setTransform(size.dpr * bakeScale, 0, 0, size.dpr * bakeScale, 0, 0)
        g.clearRect(0, 0, size.w, size.h)
        info = OW.scene.bake(A.pen(g, home, light), world, size, guard)
      }
      flumeLayers.clear()
      // Where each occluder is on screen, so a product only checks the ones near it.
      for (const o of info.occluders) {
        const pts = o.polys[0]
        o.box = { x0: Math.min(...pts.map((p) => p.x)), x1: Math.max(...pts.map((p) => p.x)), y0: Math.min(...pts.map((p) => p.y)), y1: Math.max(...pts.map((p) => p.y)) }
      }
      // A belt's moving dashes are clipped by the walls in front of it. Most belts have none: find the few that do, once.
      for (const b of info.belts) {
        const [p, r] = [homePoint(b.a.x, b.a.y, 0.025), homePoint(b.b.x, b.b.y, 0.025)]
        b.box = { x0: Math.min(p.x, r.x) - 4, x1: Math.max(p.x, r.x) + 4, y0: Math.min(p.y, r.y) - 4, y1: Math.max(p.y, r.y) + 4 }
        b.walls = info.occluders.filter((o) => o.box.x1 > b.box.x0 && o.box.x0 < b.box.x1 && o.box.y1 > b.box.y0 && o.box.y0 < b.box.y1).flatMap((o) => o.polys)
      }
      for (const [id, hulls] of info.hulls) {
        const all = hulls.flat()
        info.hulls.set(id, { hulls, x0: Math.floor(Math.min(...all.map((p) => p.x))), y0: Math.floor(Math.min(...all.map((p) => p.y))), x1: Math.ceil(Math.max(...all.map((p) => p.x))), y1: Math.ceil(Math.max(...all.map((p) => p.y))) })
      }
      baked = info
      // Glints on the harbor's water, and dust in the air: placed once, drifting forever.
      const rand = A.seeded(23)
      shimmer.length = 0
      const bay = geo.harbor.bay
      const [bx0, bx1, by0, by1] = [Math.min(...bay.map((p) => p.x)), Math.max(...bay.map((p) => p.x)), Math.min(...bay.map((p) => p.y)), Math.max(...bay.map((p) => p.y))]
      for (let i = 0; i < 400 && shimmer.length < 18; i++) {
        const [x, y] = [bx0 + rand() * (bx1 - bx0), by0 + rand() * (by1 - by0)]
        if (inside(bay, x, y) && inside(geo.outline, x + 0.8, y + 0.8) && inside(geo.outline, x - 0.4, y + 0.4)) shimmer.push({ x, y, len: 0.35 + rand() * 0.6, phase: rand() * 6.3 })
      }
      motes.length = 0
      for (let i = 0; i < 46; i++) motes.push({ x: rand(), y: rand(), size: 0.8 + rand() * 1.4, speed: 0.004 + rand() * 0.008, phase: rand() * 6.3 })
    }

    // A flume, lit, and only what of it can be seen: baked the first time it lights after the
    // scenery was, on a canvas cut to its box. It lines up pixel for pixel with the baked scenery.
    function flumeLayer(key) {
      if (flumeLayers.has(key)) return flumeLayers.get(key)
      const px = size.dpr * bakeScale
      const reach = 20 * home.zoom + 2 // the widest stroke and the trestle legs
      const ends = OW.scene.plan().slides.get(key).flatMap(([x, y, z]) => [homePoint(x, y, z), homePoint(x, y, 0)])
      const x0 = Math.floor(Math.max(0, Math.min(...ends.map((p) => p.x)) - reach) * px) / px
      const y0 = Math.floor(Math.max(0, Math.min(...ends.map((p) => p.y)) - reach) * px) / px
      const x1 = Math.min(size.w, Math.max(...ends.map((p) => p.x)) + reach)
      const y1 = Math.min(size.h, Math.max(...ends.map((p) => p.y)) + reach)
      let layer = null
      if (x1 > x0 && y1 > y0) {
        const canvas = document.createElement('canvas')
        canvas.width = Math.ceil((x1 - x0) * px); canvas.height = Math.ceil((y1 - y0) * px)
        const g = canvas.getContext('2d')
        g.setTransform(px, 0, 0, px, -x0 * px, -y0 * px)
        OW.scene.bake(A.pen(g, home, 1, { glows: false }), world, size, guard, { flume: key })
        layer = { canvas, x: x0, y: y0, w: canvas.width / px, h: canvas.height / px }
      }
      flumeLayers.set(key, layer)
      return layer
    }

    function trace(g, poly) {
      poly.forEach((p, i) => (i ? g.lineTo(p.x, p.y) : g.moveTo(p.x, p.y)))
      g.closePath()
    }

    // A clip that leaves out these shapes of the baked scenery (walls, the tower), wherever the camera is.
    // `box` (in the overview's pixels) is all that will be drawn in: the clip is cut down to it first, so
    // the mask the browser builds is the size of one product, not of the screen.
    function clipAround(polys, box) {
      homeSpace()
      if (box) { ctx.beginPath(); ctx.rect(box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0); ctx.clip() }
      ctx.beginPath()
      ctx.rect(-64, -64, size.w + 128, size.h + 128)
      for (const poly of polys) trace(ctx, poly)
      screenSpace()
      ctx.clip('evenodd')
    }

    // Draw something that may be behind a wall or the tower: the scenery clips it.
    // `reach` is how far from `at` it draws to either side and below, `up` how far above.
    function occluded(x, y, at, reach, draw, up = reach * 2.6) {
      const h = toHome(at)
      const r = reach / look.f
      const hits = baked.occluders.filter((o) => o.behind(x, y) && h.x + r > o.box.x0 && h.x - r < o.box.x1 && h.y + r * 0.4 > o.box.y0 && h.y - r * 2 < o.box.y1)
      if (!hits.length) return draw()
      ctx.save()
      clipAround(hits.flatMap((o) => o.polys), { x0: h.x - r * 1.6, x1: h.x + r * 1.6, y0: h.y - up / look.f, y1: h.y + r })
      draw()
      ctx.restore()
    }

    // ---- Particles: sparks, smoke, mist. A capped pool; when it is full, no more are made.

    function emit(kind, x, y, z, n = 1) {
      if (calm) return
      // Fewer of them when frames are short: a share of each burst, and a smaller pool.
      const count = Math.floor(n * q.particles + Math.random())
      for (let i = 0; i < count && particles.length < TM.maxParticles * q.particles; i++) {
        const r = Math.random
        if (kind === 'spark') particles.push({ kind, x, y, z, vx: (r() - 0.5) * 1.6, vy: (r() - 0.5) * 1.6, vz: 1.2 + r() * 2.2, g: -4.5, life: 0, max: 0.45 + r() * 0.5, size: 1.2 + r() * 1.2, color: r() < 0.5 ? C.amber : mix(C.amber, C.white, 0.5) })
        else if (kind === 'ember') particles.push({ kind, x: x + (r() - 0.5) * 0.5, y: y + (r() - 0.5) * 0.3, z, vx: (r() - 0.5) * 0.25, vy: 0.2 + r() * 0.3, vz: 0.5 + r() * 0.7, g: 0, life: 0, max: 1.2 + r() * 1.3, size: 1 + r(), color: C.amber })
        else if (kind === 'smoke') particles.push({ kind, x, y, z, vx: 0.12 + (r() - 0.5) * 0.1, vy: -0.12 + (r() - 0.5) * 0.1, vz: 0.5 + r() * 0.25, g: 0, life: 0, max: 2.6 + r() * 1.4, size: 5 + r() * 4, color: C.faint })
        else if (kind === 'mist') particles.push({ kind, x: x + (r() - 0.5) * 1.2, y: y + (r() - 0.5) * 1.2, z: z - r() * 1.2, vx: (r() - 0.5) * 0.2, vy: (r() - 0.5) * 0.2, vz: -0.4 - r() * 0.4, g: 0, life: 0, max: 1.6 + r() * 1.2, size: 2.5 + r() * 3, color: mix(C.blue, C.white, 0.5) })
      }
    }

    function stepParticles(dt) {
      const s = dt / 1000
      for (let i = particles.length - 1; i >= 0; i--) {
        const p = particles[i]
        p.life += s
        if (p.life >= p.max) { particles[i] = particles[particles.length - 1]; particles.pop(); continue }
        p.vz += p.g * s
        p.x += p.vx * s; p.y += p.vy * s; p.z += p.vz * s
      }
    }

    function drawParticles() {
      ctx.save()
      for (const p of particles) {
        const at = screen(p.x, p.y, p.z)
        const f = p.life / p.max
        const glowing = p.kind === 'spark' || p.kind === 'ember'
        ctx.globalCompositeOperation = glowing ? 'lighter' : 'source-over'
        ctx.globalAlpha = glowing ? 1 - f : (p.kind === 'smoke' ? 0.16 : 0.09) * Math.sin(f * Math.PI)
        ctx.fillStyle = p.color
        const r = p.size * cam.zoom * (glowing ? 1 : 1 + f * 1.4)
        ctx.beginPath(); ctx.arc(at.x, at.y, Math.max(0.6, r), 0, Math.PI * 2); ctx.fill()
      }
      ctx.restore()
    }

    // ---- Effects: short, and only ever because a poll saw something ------------

    // An effect lives for `ms` and draws itself from how far through it is (0..1).
    // `depth` puts it among the products and crew; without one it draws over them.
    // One with a `t0` still to come waits for it.
    function effect(e) {
      if (calm && !e.plain) return
      effects.push({ t0: performance.now(), ...e })
      if (effects.length > TM.maxEffects) effects.shift()
    }

    const ring = (x, y, z, color, ms = 800) => effect({ ms, draw: (f) => {
      const at = screen(x, y, z)
      ctx.strokeStyle = alpha(color, 1 - f)
      ctx.lineWidth = Math.max(1, 3 * cam.zoom * (1 - f))
      ctx.beginPath(); ctx.ellipse(at.x, at.y, (24 + 40 * A.easeOut(f)) * cam.zoom, (10 + 17 * A.easeOut(f)) * cam.zoom, 0, 0, Math.PI * 2); ctx.stroke()
    } })

    // A letter from one place to another, in an arc.
    function letter(from, to) {
      const heading = Math.atan2(screen(to.x, to.y, to.z).y - screen(from.x, from.y, from.z).y, screen(to.x, to.y, to.z).x - screen(from.x, from.y, from.z).x)
      effect({ ms: TM.letterMs, draw: (f) => {
        const e = ease(f)
        P.plane(pen, from.x + (to.x - from.x) * e, from.y + (to.y - from.y) * e, from.z + (to.z - from.z) * e + Math.sin(f * Math.PI) * 1.4, heading - Math.cos(f * Math.PI) * 0.35, Math.min(1, 4 * f, 4 * (1 - f)))
      } })
    }

    const gateAt = () => { const d = geo.districts.get('gate'); return { x: d.rect.x + d.rect.w / 2, y: d.rect.y + d.rect.h / 2, z: d.lift, ...OW.scene.GATE } }
    const authorAt = () => { const p = world.people.find((x) => x.who === 'author'); const d = geo.districts.get('receiving'); return p ? { x: p.x, y: p.y + 0.4, z: d.lift + 1.9 } : { x: d.rect.x + 0.3 * d.rect.w, y: d.rect.y + 0.4, z: d.lift + 1.9 } }

    // ---- Products -----------------------------------------------------------

    function addButton(s) {
      const b = document.createElement('button')
      b.type = 'button'
      b.className = 'product'
      b.dataset.job = s.id
      b.addEventListener('click', () => onOpen(s.id))
      b.addEventListener('mouseenter', () => onHover(s.id))
      b.addEventListener('mouseleave', () => onHover(null))
      b.addEventListener('focus', () => onHover(s.id))
      b.addEventListener('blur', () => onHover(null))
      // Job order, so Tab walks the jobs the way the list reads.
      const after = [...layer.children].find((el) => el.dataset.job > s.id)
      layer.insertBefore(b, after || null)
      s.button = b
    }

    function label(s) {
      const v = s.view
      const seals = G.sealsOf(v).map((e) => `${e.label} ${e.verdict}${e.advisory ? ' (advisory)' : ''}`).join(', ')
      const text = `${v.num}, ${v.title}. ${v.districtName}${s.target.racked ? ', on the rack beside the bays' : ''}, ${v.known ? v.stage : `unknown stage ${v.stage}`}`
        + (v.stage === 'needs-human' && v.cause && v.cause.text ? `: ${v.cause.text}` : '')
        + (v.round ? `, round ${v.round}` : '') + (seals ? `. ${seals}` : '')
      if (s.button.getAttribute('aria-label') !== text) s.button.setAttribute('aria-label', text)
    }

    // Each district's name, painted into the scenery, has a button over it: it lists the jobs there.
    function syncNames() {
      if (!places) return
      const here = new Set(world.districts.map((d) => d.id))
      for (const [id, b] of names) if (!here.has(id)) { b.remove(); names.delete(id) }
      for (const d of world.districts) {
        let b = names.get(d.id)
        if (!b) {
          b = document.createElement('button')
          b.type = 'button'
          b.className = 'district'
          b.dataset.district = d.id
          b.addEventListener('click', () => onDistrict(d.id, b))
          places.appendChild(b)
          names.set(d.id, b)
        }
        const text = `${d.name}: ${d.count === 1 ? '1 job' : `${d.count} jobs`}. List ${d.count === 1 ? 'it' : 'them'}`
        if (b.getAttribute('aria-label') !== text) { b.setAttribute('aria-label', text); b.title = text }
      }
    }

    function place() {
      for (const [id, b] of names) {
        // Where scene.js's caption() put the name: under the district's front edge.
        const d = geo.districts.get(id)
        const p = screen(d.caption.x, d.caption.y, 0)
        const px = clamp(12.5 * home.zoom, 9, 15) * look.f
        const [w, h] = [d.name.length * px * 0.78 + 14, px * 1.7]
        const css = `translate(${(p.x - w / 2).toFixed(1)}px, ${(p.y + 8 * home.zoom * look.f - px * 0.3).toFixed(1)}px)`
        if (b.dataset.css !== css) { b.style.transform = css; b.dataset.css = css }
        const dims = `${w.toFixed(0)}x${h.toFixed(0)}`
        if (b.dataset.dims !== dims) { b.style.width = `${w.toFixed(0)}px`; b.style.height = `${h.toFixed(0)}px`; b.dataset.dims = dims }
      }
      for (const s of sprites.values()) {
        const p = screen(s.x, s.y, s.z)
        const k = cam.zoom * s.scale * PRODUCT
        const [w, h] = [Math.max(26, 62 * k), Math.max(30, 78 * k)]
        const css = `translate(${(p.x - w / 2).toFixed(1)}px, ${(p.y - h * 0.82).toFixed(1)}px)`
        if (s.css !== css) { s.button.style.transform = css; s.css = css }
        const dims = `${w.toFixed(0)}x${h.toFixed(0)}`
        if (s.dims !== dims) { s.button.style.width = `${w.toFixed(0)}px`; s.button.style.height = `${h.toFixed(0)}px`; s.dims = dims }
        // Not on stage yet (waiting to come down the tube) or on its way out: not a control.
        const off = s.leaving || s.wait
        if (s.off !== off) { s.button.hidden = off; s.off = off }
      }
    }

    function remove(s) {
      s.button.remove()
      sprites.delete(s.id)
      queue.drop(s.id)
    }

    function settle(s) {
      s.transit = null
      s.ceremony = null
      s.carried = null
      s.hold = null
      s.jump = false
      s.x = s.target.x; s.y = s.target.y; s.scale = s.target.scale
      s.extra = s.target.stand || 0
      s.lift = s.target.z
      s.z = s.lift + s.extra
    }

    // A move's turn has come. A rescue waits for its accident to play, and a job
    // a person has resolved waits for the operator to walk in; anything else goes.
    function startTransit(item, now) {
      const s = sprites.get(item.job)
      if (!s || s.leaving) return queue.finish(item.job)
      const inc = incidents.get(item.job)
      const resolved = item.from === 'needs-human' || (item.from === 'handoff' && item.to === 'merged')
      const until = item.to === 'needs-human' && inc ? inc.t0 + AL.rescueDelayMs
        : resolved && !calm && !item.arrive && s.alpha > 0 ? operator(s, item, now) : 0
      if (until > now) { s.hold = { until, item }; return }
      go(item, now)
    }

    function go(item, now) {
      const s = sprites.get(item.job)
      if (!s || s.leaving) return queue.finish(item.job)
      const arriving = item.arrive === true
      // To the Alarm Bay and back out of it, a product rides the rescue cart.
      const cart = !arriving && (item.to === 'needs-human' || item.from === 'needs-human')
      let plan = arriving ? OW.motion.arrival() : OW.motion.plan(item.from, item.to)
      if (plan && arriving && item.to !== 'intake') {
        const rest = OW.motion.plan('intake', item.to)
        plan = rest ? { hops: rest.hops + 1, legs: [...plan.legs, ...rest.legs].slice(0, TM.maxHops), snap: rest.hops + 1 > TM.maxHops } : null
      }
      if (!plan) {
        // No way to walk it (an unknown stage, a move the factory doesn't make): put it there.
        queue.finish(item.job)
        s.wait = false
        s.jump = s.alpha > 0
        if (!s.jump) settle(s)
        return
      }
      let names = plan.legs.flatMap((leg, i) => (i ? leg.slice(1) : leg))
      // A job that merges stops at the quay: the crew gather round it, and it leaves by boat.
      const quay = item.to === 'merged' && plan.hops === 1 && !plan.snap && !calm ? names.indexOf('dock') : -1
      if (quay !== -1) names = names.slice(0, quay + 1)
      // No gathering at the quay (less motion, or a merge seen late): the jingle goes with the move itself.
      else if (item.to === 'merged') sound('jingle')
      const pts = names.flatMap((n, i) => {
        const slide = OW.scene.plan().slides.get(names[i - 1] + '>' + n)
        const node = geo.nodes.get(n)
        const rail = n.startsWith('rail') && node.z ? node.z : 0
        // Off the end of a flume it is in the bin, not back up on a cart deck.
        const stop = { x: node.x, y: node.y, e: rail ? rail - HANG : slide ? 0 : cart ? P.CART_DECK : node.z, rail }
        return slide ? [...slide.map(([x, y, z]) => ({ x, y, z, e: 0, rail: 0 })), stop] : [stop]
      })
      if (arriving && item.returning && world.people.some((p) => p.who === 'driver')) {
        // A reopened ticket comes off the return truck, not down the tube.
        const d = world.people.find((p) => p.who === 'driver')
        pts.splice(0, pts.length, { x: d.x - 0.2, y: d.y, e: 0.9, rail: 0 })
      }
      if (arriving) { s.x = pts[0].x; s.y = pts[0].y; s.lift = 0; s.extra = pts[0].e } else pts.unshift({ x: s.x, y: s.y, e: s.extra, rail: 0 })
      if (!plan.snap && quay === -1) pts.push({ x: s.target.x, y: s.target.y, e: s.target.stand || 0, rail: 0 })
      const at = [0]
      for (let i = 1; i < pts.length; i++) at.push(at[i - 1] + Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y) + Math.abs(pts[i].e - pts[i - 1].e) * 0.8)
      const slow = s.view.risk === T.product.slowRisk ? T.product.slowBy : 1
      const walk = OW.motion.duration(at[at.length - 1], plan.hops) * slow
      // The rescue is part of the alarm: it keeps the alarm's time, whatever the product weighs.
      const ms = item.to === 'needs-human' && incidents.has(s.id) ? clamp(walk, AL.rescueMinMs, AL.rescueMaxMs) : walk
      // Where a flume starts: the cart tips its load in there and goes no further.
      const mouth = pts.findIndex((p) => p.z !== undefined)
      s.wait = false
      s.transit = { pts, at, total: at[at.length - 1], t0: now, ms, scale0: s.scale, snap: plan.snap, after: quay !== -1 ? 'merge' : null, cart, to: item.to, lands: arriving && plan.hops === 1, mouth: mouth === -1 ? null : mouth, chutes: OW.motion.chutes(names) }
    }

    // The rescue cart, left where it set its load down.
    function cartLeaves({ x, y }) {
      effect({ ms: 700, depth: () => x + y - 0.02, draw: (f) => P.cart(pen, x, y, OW.state.liftAt(x, y), 1 - f, 0.4) })
    }

    // A person resolved a job: the operator walks in, deals with it and gives a
    // thumbs-up. -> when the product may move. People only ever come onto the
    // floor because a human acted.
    function operator(s, item, now) {
      const d = OW.state.districtAt(s.x, s.y) || geo.districts.get('alarm')
      const [px, py] = [s.x + 1.05, s.y + 0.25]
      const far = Math.hypot(d.hatch.x - px, d.hatch.y - py) || 1
      const door = { x: px + ((d.hatch.x - px) / far) * 2.4, y: py + ((d.hatch.y - py) / far) * 2.4 }
      const [sx, sy] = [s.x, s.y]
      const how = item.to === 'rejected' ? 'reject' : item.to === 'build' ? 'fix' : 'ok'
      const total = AL.operatorMs + 1500
      const acts = [AL.operatorMs * 0.45, AL.operatorMs * 0.82] // at the product: from when, until when
      const where = (ms) => {
        const walked = 1 - ease(clamp(ms / acts[0], 0, 1)) + ease(clamp((ms - AL.operatorMs - 500) / 1000, 0, 1))
        return { x: px + (door.x - px) * walked, y: py + (door.y - py) * walked, walked }
      }
      effect({ ms: total, depth: (f) => { const p = where(f * total); return p.x + p.y + 0.3 }, draw: (f) => {
        const ms = f * total
        const p = where(ms)
        const leaving = ms > AL.operatorMs + 500
        const acting = ms >= acts[0] && ms < acts[1]
        const at = screen(p.x, p.y, d.lift)
        ctx.save()
        ctx.globalAlpha = clamp((1 - p.walked) * 3, 0, 1)
        ctx.translate(at.x, at.y)
        // Toward the product on the way in; toward the door on the way out.
        const facing = leaving ? (door.x - door.y) - (px - py) : (sx - sy) - (p.x - p.y)
        ctx.scale(cam.zoom * ROBOT * (facing < 0 ? -1 : 1), cam.zoom * ROBOT)
        K.person(ctx, {
          who: 'operator', seed: 'operator', t: amb, light: 1, walking: p.walked > 0.02,
          arm: acting ? 1.25 + 0.4 * Math.sin((ms / 1000) * 2.2 * Math.PI * 2) : ms >= acts[1] && !leaving ? 2.5 : null,
          thumb: ms >= acts[1] && !leaving,
          prop: how === 'reject' ? 'stamp' : how === 'fix' ? 'wrench' : null, hold: how === 'fix' ? 'clipboard' : null,
        })
        ctx.restore()
      } })
      // The tap of the wrench, or the stamp: a ring where it lands.
      sound(how === 'reject' ? 'stamp' : 'seal', { delayMs: acts[1] - 150 })
      effect({ t0: now + acts[1] - 150, ms: 800, draw: (f) => {
        const at = screen(sx, sy, s.z + 0.6)
        ctx.strokeStyle = alpha(how === 'reject' ? C.muted : C.text, 0.8 * (1 - f))
        ctx.lineWidth = Math.max(1, 2.5 * cam.zoom * (1 - f))
        ctx.beginPath(); ctx.ellipse(at.x, at.y, (14 + 30 * A.easeOut(f)) * cam.zoom, (6 + 13 * A.easeOut(f)) * cam.zoom, 0, 0, Math.PI * 2); ctx.stroke()
      } })
      return now + AL.operatorMs
    }

    // The merge: a circle of the crew that worked on it, then the crane, then the boat.
    function beginCeremony(s, now) {
      const v = s.view
      const dock = world.docks.find((d) => d.repo === v.repo) || world.docks[0]
      const berth = { x: dock.x + 0.85, y: dock.y + 0.85 }
      s.ceremony = { t0: now, x: s.x, y: s.y, bx: berth.x, by: berth.y, dock }
      sound('merge')
      const roles = [{ role: 'builder', prop: 'hammer', tier: T.crew.tiers.opus },
        ...v.reviewers.filter((r) => REVIEWER.has(r)).map((r) => ({ role: `reviewer-${r}`, prop: REVIEWER.get(r).prop, tier: OW.state.tier(v.models[r]) })),
        { role: 'approver', prop: 'stamp', tier: T.crew.tiers.opus }].slice(0, 8)
      const total = TM.circleMs + TM.craneMs * 0.6
      const [cx, cy] = [s.x, s.y]
      roles.forEach((r, i) => {
        // Around the back and the sides, so nobody stands between the viewer and the product.
        const a = Math.PI * (0.58 + (1.34 * (i + 0.5)) / roles.length)
        const [ux, uy] = [Math.cos(a), Math.sin(a)]
        const recipe = K.recipe(`${r.role}:${v.num}`)
        effect({ ms: total, depth: () => cx + cy + (ux + uy) * 1.75, at: () => ({ x: cx + ux * 1.75, y: cy + uy * 1.75 }), draw: (f) => {
          const t = f * total
          const walkIn = clamp(t / 900, 0, 1)
          const walkOut = clamp((t - TM.circleMs) / (total - TM.circleMs), 0, 1)
          const dist = 1.75 + (1 - ease(walkIn)) * 2.4 + ease(walkOut) * 2.4
          const moving = walkIn < 1 || walkOut > 0
          const at = screen(cx + ux * dist, cy + uy * dist, 0)
          ctx.save()
          ctx.globalAlpha = Math.min(walkIn * 2, 1, (1 - walkOut) * 2)
          ctx.translate(at.x, at.y)
          const facing = ((cx - cy) - (cx + ux * dist - cy - uy * dist)) * (walkOut > 0 ? -1 : 1)
          ctx.scale(cam.zoom * ROBOT * (facing < 0 ? -1 : 1), cam.zoom * ROBOT)
          K.robot(ctx, { recipe, prop: r.prop, tier: r.tier, advisory: false, light: 1, t: amb, pose: K.pose(moving ? 'walk' : 'cheer', amb, recipe.phase * 3) })
          ctx.restore()
        } })
      })
      effect({ ms: total, depth: () => cx + cy - 0.6, at: () => ({ x: cx - 0.5, y: cy - 0.5 }), draw: (f) => {
        const level = Math.min(1, f * 6, (1 - f) * 5)
        P.lantern(pen, cx - 0.62, cy - 0.62, 0, amb, level, calm)
        if (Math.random() < 0.35) emit('spark', cx - 0.62, cy - 0.62, 1.4)
      } })
    }

    function sail(s, c) {
      const v = s.view
      const cargo = { view: { ...v, kind: v.kind === 'both' ? 'code' : v.kind, compact: true, done: true, stage: 'merged', live: false, repoColor: null, reopen: null, splitColors: [] }, facets: 7, raw: false }
      const from = { x: c.bx, y: c.by }
      const to = geo.harbor.exit
      cues.boatsAway.set(c.dock.repo, performance.now() + TM.boatMs + 900)
      sound('jingle')
      effect({ ms: TM.boatMs, plain: true, depth: (f) => from.x + from.y + (to.x + to.y - from.x - from.y) * ease(f) + 0.5, draw: (f) => {
        const e = ease(f)
        P.boat(pen, from.x + (to.x - from.x) * e, from.y + (to.y - from.y) * e, c.dock.color, Math.sin(amb * 2) * 1.2, 1 - clamp((f - 0.62) / 0.38, 0, 1), (g) => {
          g.scale(0.5, 0.5)
          G.body(g, { ...cargo, t: amb, calm, selected: false, pulse: 0, carried: true, glow: q.glow })
        })
      } })
    }

    function step(s, now, dt) {
      const fade = dt / TM.fadeMs
      if (s.hold && now >= s.hold.until) { const { item } = s.hold; s.hold = null; go(item, now) }
      const tr = s.transit
      s.carried = null
      let slideHeight
      if (tr) {
        const f = clamp((now - tr.t0) / tr.ms, 0, 1)
        const d = ease(f) * tr.total
        let i = 1
        while (i < tr.at.length - 1 && tr.at[i] < d) i++
        const span = tr.at[i] - tr.at[i - 1]
        const t = span ? (d - tr.at[i - 1]) / span : 1
        const [a, b] = [tr.pts[i - 1], tr.pts[i]]
        s.x = a.x + (b.x - a.x) * t
        s.y = a.y + (b.y - a.y) * t
        s.extra = a.e + (b.e - a.e) * t
        // On a flume, and on the step onto or off one, it follows the flume's own height.
        if (a.z !== undefined || b.z !== undefined) {
          const [za, zb] = [a, b].map((p) => p.z ?? OW.state.liftAt(p.x, p.y) + p.e)
          slideHeight = za + (zb - za) * t
        }
        // On its way to the quay to merge it stays full size: it shrinks into its case later.
        if (tr.after !== 'merge') s.scale = tr.scale0 + (s.target.scale - tr.scale0) * f
        if (a.rail || b.rail) s.carried = { top: Math.max(a.rail, b.rail), ground: true }
        // The cart tips a rejected job into the flume at its mouth and stays behind.
        else if (tr.cart && tr.mouth !== null && d >= tr.at[tr.mouth]) { if (!tr.tipped) { tr.tipped = true; cartLeaves(tr.pts[tr.mouth]) } }
        else if (tr.cart) s.carried = { cart: tr.to === 'rejected' && tr.mouth === null ? 1 - clamp((f - 0.35) / 0.2, 0, 1) : 1 }
        if (f >= 1) {
          s.transit = null
          queue.finish(s.id)
          if (tr.cart && tr.to !== 'rejected') cartLeaves(s)
          if (tr.lands) sound('thunk') // a parcel, onto the sorting bench
          if (tr.after === 'merge') beginCeremony(s, now)
          else {
            s.jump = tr.snap
            if (s.target.station === 'rejected') { const b0 = s.target; effect({ ms: 1200, draw: (g) => pen.glow(b0.x, b0.y, b0.z + 0.4, 2.2, C.muted, 0.4 * (1 - g)) }) }
          }
        }
      } else if (s.ceremony) {
        const c = s.ceremony
        const el = now - c.t0
        if (el < TM.circleMs) { s.x = c.x; s.y = c.y; s.extra = 0.12 } else if (el < TM.circleMs + TM.craneMs) {
          const f = (el - TM.circleMs) / TM.craneMs
          const over = ease(clamp((f - 0.28) / 0.46, 0, 1))
          s.x = c.x + (c.bx - c.x) * over
          s.y = c.y + (c.by - c.y) * over
          s.extra = 0.12 + 2.0 * ease(clamp(f / 0.34, 0, 1)) - 1.75 * ease(clamp((f - 0.72) / 0.28, 0, 1))
          s.carried = { top: 3.3, ground: false }
        } else {
          // Onto the boat and away; a gem goes into a case on the Done Shelf.
          sail(s, c)
          s.alpha = 0
          settle(s)
        }
      } else if (s.jump) {
        // Out here, back in where it belongs.
        s.alpha = Math.max(0, s.alpha - fade * 2)
        if (s.alpha === 0) settle(s)
      } else if (!s.wait && queue.state(s.id) === null) {
        const pull = 1 - Math.exp(-dt / (TM.settleMs / 3))
        s.x += (s.target.x - s.x) * pull
        s.y += (s.target.y - s.y) * pull
        s.scale += (s.target.scale - s.scale) * pull
        s.extra += ((s.target.stand || 0) - s.extra) * pull
        if (Math.abs(s.target.x - s.x) + Math.abs(s.target.y - s.y) < 0.01) { s.x = s.target.x; s.y = s.target.y; s.scale = s.target.scale }
      }
      const lift = OW.state.liftAt(s.x, s.y)
      s.lift += (lift - s.lift) * (1 - Math.exp(-dt / 90))
      s.z = slideHeight ?? (s.lift + s.extra)
      if (s.leaving) {
        s.alpha = Math.max(0, s.alpha - fade)
        if (s.alpha === 0) remove(s)
      } else if (!s.jump && !s.wait) {
        s.alpha = Math.min(1, s.alpha + fade)
      }
    }

    const since = (at, ms) => clamp((performance.now() - at) / ms, 0, 1)

    function drawProduct(s) {
      const at = screen(s.x, s.y, s.z)
      const k = cam.zoom * s.scale * PRODUCT
      const now = performance.now()
      const inc = incidents.get(s.id)
      // Wedged where the accident happened, until the cart comes for it.
      const stuck = inc && s.hold ? clamp(1 - (now - inc.t0) / AL.accidentMs, 0, 1) : 0
      const draw = () => {
        if (s.carried && s.carried.cart !== undefined) { if (s.carried.cart > 0) P.cart(pen, s.x, s.y, s.lift, s.alpha * s.carried.cart, inc ? ALARM.sirenBeacon(now - inc.t0) : 0.4) } else if (s.carried) P.trolley(pen, s.x, s.y, s.carried.top, s.z + (G.height(s.view, s.target.raw) * s.scale * PRODUCT) / UP, s.carried.ground ? null : mix(C.lifted, C.blue, 0.4))
        ctx.save()
        ctx.globalAlpha = s.alpha
        ctx.translate(at.x, at.y)
        ctx.scale(k, k)
        if (stuck) ctx.rotate(0.1 * stuck * Math.sin(((now - inc.t0) / 1000) * 1.5 * Math.PI * 2))
        G.body(ctx, { view: s.view, facets: s.target.facets, raw: s.target.raw, t: amb, phase: s.phase, calm, selected: selected === s.id, pulse: calm ? 0.5 : 0.5 + 0.5 * Math.sin((amb * 1000 / TM.pulseMs) * Math.PI * 2), patchPop: since(s.pops.patch, 600), carried: Boolean(s.carried), blink: calm ? 1 : 0.5 + 0.5 * Math.cos((now / 1000) * AL.keyBlinkHz * Math.PI * 2), glow: q.glow })
        ctx.restore()
      }
      // Hanging from the rail or the crane it reaches a long way up.
      occluded(s.x, s.y, at, 60 * k, draw, Math.max(156 * k, s.carried ? 4.4 * UP * cam.zoom : 0))
    }

    function drawOverlay(s, ms) {
      const at = screen(s.x, s.y, s.z)
      ctx.save()
      ctx.globalAlpha = s.alpha
      ctx.translate(at.x, at.y)
      G.overlay(ctx, { view: s.view, raw: s.target.raw, k: cam.zoom * s.scale * PRODUCT, t: amb, calm, ms, coinPop: since(s.pops.coin, TM.coinMs), sealPop: s.pops.seal && since(s.pops.seal.at, TM.sealMs) < 1 ? { name: s.pops.seal.name, t: since(s.pops.seal.at, TM.sealMs) } : null })
      ctx.restore()
    }

    // ---- Crew: robots that come on shift when a stage starts and go off it when it ends

    const hatchOf = (district) => geo.districts.get(district).hatch
    // How lit a district is: by its work, and by whether there is power at all.
    const lightOf = (district) => (lights.get(district) || 0) * (power.has(district) ? power.get(district) : 1)

    function syncCrew(animate) {
      const now = performance.now()
      const want = new Map(world.crew.slice(0, T.crew.max).map((m) => [m.key, m]))
      for (const [key, m] of want) {
        let a = actors.get(key)
        if (!a) {
          const h = hatchOf(m.district)
          // Asked for less motion, a robot is simply at its post: it fades in there, and nobody walks.
          const walks = animate && !calm
          a = { key, m, recipe: K.recipe(m.seed), x: walks ? h.x : m.x, y: walks ? h.y : m.y, alpha: animate ? 0 : 1, state: walks ? 'enter' : 'work', glyph: null, until: 0, lookUntil: 0, lookAt: null, born: now }
          actors.set(key, a)
        }
        a.m = m
        if (a.state === 'leave' || a.state === 'salute' || a.state === 'freeze') a.state = 'enter' // back on shift before it had left
        // An accident on this floor: everyone on it stops and looks.
        for (const inc of incidents.values()) if (inc.site.district === m.district && now - inc.t0 < 200) { a.lookAt = inc.site; a.lookUntil = inc.t0 + AL.accidentMs }
      }
      for (const a of actors.values()) {
        if (want.has(a.key) || a.state === 'leave' || a.state === 'salute' || a.state === 'freeze') continue
        if (!animate) { actors.delete(a.key); continue }
        // Its job just came to need a human: it freezes, then helps load the cart, then goes.
        const inc = incidents.get(a.m.job)
        if (inc && !a.m.offDuty) { a.state = 'freeze'; a.glyph = 'bang'; a.until = inc.t0 + AL.rescueDelayMs + 300; a.lookAt = inc.site; continue }
        // A reviewer whose verdict is in shows it and salutes before walking out.
        const v = a.m.reviewer && snapshot.byId.get(a.m.job)
        const verdict = v && v.verdicts ? v.verdicts.reviews[a.m.reviewer] : null
        a.glyph = verdict === 'PASS' ? 'check' : verdict === 'CHANGES' ? 'wrench' : null
        a.state = a.glyph ? 'salute' : 'leave'
        a.until = now + TM.saluteMs
      }
    }

    function stepCrew(now, dt) {
      const walk = (TM.walkTilesPerSecond * dt) / 1000
      for (const a of [...actors.values()]) {
        const leaving = a.state === 'leave'
        if (a.state === 'salute') { if (now >= a.until) a.state = 'leave'; continue }
        if (a.state === 'freeze') { if (now >= a.until) { a.state = 'leave'; a.glyph = null }; a.moving = false; continue }
        const fade = dt / TM.crewFadeMs
        if (calm) {
          // Less motion: at its post, or fading out where it stood.
          a.moving = false
          if (leaving) { a.alpha = Math.max(0, a.alpha - fade); if (a.alpha === 0) actors.delete(a.key); continue }
          a.x = a.m.x; a.y = a.m.y
          a.alpha = Math.min(1, a.alpha + fade)
          a.state = 'work'
          continue
        }
        const goal = leaving ? hatchOf(a.m.district) : a.m
        const [dx, dy] = [goal.x - a.x, goal.y - a.y]
        const dist = Math.hypot(dx, dy)
        a.moving = dist > 0.03
        if (a.moving) { const stride = Math.min(dist, walk); a.x += (dx / dist) * stride; a.y += (dy / dist) * stride; a.heading = dx - dy }
        if (leaving) {
          if (dist < 0.9) a.alpha = Math.max(0, a.alpha - fade)
          if (a.alpha === 0 || !a.moving) actors.delete(a.key)
        } else {
          a.alpha = Math.min(1, a.alpha + fade)
          if (!a.moving && a.state === 'enter') a.state = 'work'
        }
        // A builder's hammer throws sparks off the bench where it lands.
        if (a.state === 'work' && a.m.motion === 'hammer' && !a.moving) {
          const strike = K.pose('hammer', amb + a.recipe.phase * 3, a.recipe.phase).strike
          if (a.struck !== undefined && strike !== a.struck) emit('spark', a.m.toward.x - 0.3, a.m.toward.y + 0.5, a.m.z + 0.7, 3)
          a.struck = strike
        } else a.struck = undefined
      }
    }

    function drawActor(a) {
      const m = a.m
      const at = screen(a.x, a.y, m.z)
      const working = a.state === 'work' && !a.moving
      const now = performance.now()
      const startled = a.state !== 'freeze' && a.lookUntil > now && !calm
      const motion = a.state === 'freeze' ? (a.until - now < 800 ? 'lift' : 'freeze') : startled ? 'freeze' : a.state === 'salute' ? 'salute' : a.moving ? 'walk' : working ? m.motion : 'stand'
      // Face the way it walks; at work, face the product; after an accident, face that.
      const toward = a.state === 'freeze' || startled ? a.lookAt : m.toward
      const facing = a.moving ? a.heading : (toward.x - toward.y) - (a.x - a.y)
      const k = cam.zoom * ROBOT * (m.offDuty ? 1 : Math.max(0.8, m.scale))
      occluded(a.x, a.y, at, 40 * k, () => {
        ctx.save()
        ctx.globalAlpha = a.alpha
        ctx.translate(at.x, at.y)
        ctx.scale(k * (facing < 0 ? -1 : 1), k)
        K.robot(ctx, { recipe: a.recipe, prop: a.state === 'freeze' ? null : m.prop, tier: m.tier, advisory: m.advisory, light: lightOf(m.district), t: amb + a.recipe.phase * 3, glyph: startled ? 'bang' : a.glyph, pose: K.pose(motion, amb + a.recipe.phase * 3, a.recipe.phase) })
        ctx.restore()
      })
    }

    // ---- People: there when a human is involved, and only then -----------------

    function stepPeople(dt) {
      const want = new Map(world.people.map((p) => [p.who, p]))
      for (const [who, p] of want) {
        const a = people.get(who) || { who, alpha: still ? 1 : 0 }
        a.p = p
        people.set(who, a)
      }
      const fade = dt / TM.fadeMs
      for (const a of [...people.values()]) {
        const here = want.has(a.who)
        a.alpha = clamp(a.alpha + (here ? fade : -fade), 0, 1)
        if (!here && a.alpha === 0) people.delete(a.who)
      }
    }

    function drawPerson(a) {
      const p = a.p
      const author = a.who === 'author'
      const at = screen(p.x, p.y + (author ? 0.42 : 0), p.z + (author ? 1.08 : 0))
      ctx.save()
      ctx.globalAlpha = a.alpha
      ctx.translate(at.x, at.y)
      ctx.scale(cam.zoom * ROBOT, cam.zoom * ROBOT)
      // People are the only ones who look back at the viewer and wave.
      const waving = !calm && (amb + A.hash(a.who) % 7) % 7 < 1.4
      K.person(ctx, { who: a.who, seed: a.who, t: amb, light: Math.max(0.35, lightOf(p.district)), waving, half: author, prop: author ? 'letter' : a.who === 'courier' ? 'parcel' : null })
      ctx.restore()
    }

    // ---- The alarm: an accident, a siren, a rescue, and then calm --------------------

    // How loud the siren is now, 0..1: the loudest of the escalations still playing.
    function sirenNow(now) {
      let level = 0
      for (const inc of incidents.values()) level = Math.max(level, ALARM.siren(now - inc.t0))
      return level
    }

    // A poll saw a job come to need a human. Whatever its product was doing, it
    // stops where it is, and the accident for its cause plays there. The siren
    // and the rescue follow on the alarm's clock.
    function escalate(e, now) {
      const s = sprites.get(e.job)
      if (!s || s.leaving) return
      sound('alarm')
      // Asked for less motion: no shake, no bursts. The settled alarm says it all.
      if (s.wait || calm) return
      if (queue.state(s.id) === 'active') queue.finish(s.id)
      s.transit = null; s.ceremony = null; s.hold = null; s.jump = false
      const kind = s.view.cause ? s.view.cause.kind : 'unknown'
      const cause = ALARM.cause(kind)
      const here = OW.state.districtAt(s.x, s.y)
      const site = { x: s.x, y: s.y, z: s.lift, district: here ? here.id : null }
      const key = Boolean(s.view.cause && s.view.cause.keyNeeded)
      incidents.set(s.id, { t0: now, kind, site })

      const total = AL.sirenDelayMs + AL.sirenMs
      const hoist = geo.nodes.get('rail-0')
      const extra = { gate: gateAt(), hoist: { x: hoist.x, y: hoist.y, z: OW.state.liftAt(hoist.x, hoist.y) }, flashHz: TM.flashHz, calm }
      effect({ ms: total, depth: () => site.x + site.y + 3, draw: (f) => P.accident(cause.accident, pen, site, clamp((f * total) / AL.accidentMs, 0, 1), Math.min(1, (1 - f) * 5), { ...extra, ms: f * total }) })
      // The cause, as a shape and in words, over the place it happened.
      effect({ ms: total, draw: (f) => P.incidentSign(pen, site.x + 1.7, site.y - 1.7, site.z + 2.4, key ? 'key' : cause.icon, key ? cause.keySign : cause.sign, Math.min(1, (f * total) / 250, (1 - f) * 5), key ? 0.5 + 0.5 * Math.cos(((f * total) / 1000) * AL.keyBlinkHz * Math.PI * 2) : 1) })
      emit('spark', site.x + 0.4, site.y + 0.4, site.z + 0.8, 28)
      emit('smoke', site.x + 0.3, site.y + 0.3, site.z + 1, 5)

      // The rescue cart, up the track from the hub, there as the accident ends.
      const hub = geo.nodes.get('hub')
      const far = Math.hypot(hub.x - site.x, hub.y - site.y) || 1
      const [ux, uy] = [(hub.x - site.x) / far, (hub.y - site.y) / far]
      const roll = 800
      effect({ t0: now + AL.rescueDelayMs - roll, ms: roll, depth: (f) => site.x + site.y + (ux + uy) * (1 - A.easeOut(f)) * 3.2 - 0.05, draw: (f) => {
        const d = (1 - A.easeOut(f)) * 3.2
        const [x, y] = [site.x + ux * d, site.y + uy * d]
        P.cart(pen, x, y, OW.state.liftAt(x, y), Math.min(1, f * 3), ALARM.sirenBeacon(performance.now() - now))
      } })
    }

    // The wash toward magenta covers most of the screen. Shading it afresh every
    // frame is the one thing here a machine without a graphics card can't keep
    // up with, so it is drawn once, at the overview's size, and laid down from
    // that: pixel for pixel, unless the camera has moved in.
    function bakeWash() {
      const centre = OW.state.toTile(T.island.at[0], T.island.at[1])
      const c = homePoint(centre.x, centre.y)
      const r = T.island.radius[0] * HALF_W * 2 * home.zoom * 1.12
      // On whole device pixels, as far as memory allows: past a 4K screen's worth it is stretched.
      const px = Math.min(size.dpr, Math.sqrt(TOUR.maxBakePixels / Math.max(1, r * 2 * r * 1.24)))
      const [w, h] = [Math.max(1, Math.ceil(r * 2 * px)), Math.max(1, Math.ceil(r * 1.24 * px))]
      wash.canvas.width = w; wash.canvas.height = h
      const g = wash.canvas.getContext('2d')
      g.setTransform(w / 2, 0, 0, h / 2, w / 2, h / 2)
      const light = g.createRadialGradient(0, 0, 0, 0, 0, 1)
      light.addColorStop(0, alpha(C.magenta, 1)); light.addColorStop(0.62, alpha(C.magenta, 0.7)); light.addColorStop(1, alpha(C.magenta, 0))
      g.fillStyle = light
      g.fillRect(-1, -1, 2, 2)
      const x = Math.round((c.x - r) * size.dpr) / size.dpr
      const y = Math.round((c.y - r * 0.62) * size.dpr) / size.dpr
      wash.box = { x, y, w: w / px, h: h / px }
    }

    // The siren's light, over the island: a wash toward magenta that comes up
    // gently, and one cone of light turning slowly about the Alarm Bay's beacon.
    // Nothing here covers the screen and changes fast. See alarm.js for the limits.
    function drawAlarm(now) {
      const loud = sirenNow(now)
      // The wash is the first of the siren's light to go when frames are short; the cone and the lamps still say it.
      if (haze > 0.002 && q.glow) {
        if (!wash.box) bakeWash()
        homeSpace()
        ctx.globalAlpha = haze
        ctx.imageSmoothingEnabled = false // a soft gradient: nothing to smooth, and smoothing is what costs
        ctx.drawImage(wash.canvas, wash.box.x, wash.box.y, wash.box.w, wash.box.h)
        ctx.imageSmoothingEnabled = true
        ctx.globalAlpha = 1
        screenSpace()
      }
      const lamp = baked.fixtures.alarm ? baked.fixtures.alarm.beacon : null
      if (loud > 0.01 && lamp && !calm) {
        ctx.save()
        ctx.beginPath(); trace(ctx, geo.outline.map((p) => screen(p.x, p.y))); ctx.clip()
        P.cone(pen, lamp, ALARM.cone(now - t0), AL.coneWidth, T.island.radius[0] * 1.9, AL.coneAlpha * loud * juice.run)
        ctx.restore()
      }
    }

    // ---- Power: the factory can't be read, so the lights go down -------------------------

    // Each district's share of the power. Out: all down together, to a glimmer.
    // Back: up again district by district, left to right across the screen.
    function stepPower(now, dt, snapNow) {
      const all = [...geo.districts.values()]
      const across = all.map((d) => (d.rect.x + d.rect.w / 2) - (d.rect.y + d.rect.h / 2))
      const [lo, hi] = [Math.min(...across), Math.max(...across)]
      let sum = 0
      all.forEach((d, i) => {
        const was = power.has(d.id) ? power.get(d.id) : 1
        const level = snapNow ? (juice.on ? 1 : PW.floor) : ALARM.power(was, juice.on, now - juice.since, (across[i] - lo) / (hi - lo || 1), dt)
        power.set(d.id, level)
        sum += level
      })
      // With the power out nothing runs: the belts, the crews' loops and the embers all slow to a stop.
      juice.run = clamp((sum / all.length - PW.floor) / (1 - PW.floor), 0, 1)
    }

    function setPower(on) {
      if (juice.on === on) return
      juice.on = on
      juice.since = performance.now()
      schedule()
    }

    // ---- Lights ------------------------------------------------------------------

    function stepLights(dt, snapNow) {
      const here = new Set(world.districts.map((d) => d.id))
      for (const d of world.districts) {
        const goal = d.lit ? 1 : 0
        const was = lights.has(d.id) ? lights.get(d.id) : snapNow ? goal : 0
        lights.set(d.id, snapNow ? goal : was + clamp(goal - was, -dt / TM.lightMs, dt / TM.lightMs))
      }
      for (const id of lights.keys()) if (!here.has(id)) lights.delete(id)
    }

    // A flume is lit while a job slides down it, from the start of its move to the end, and never while idle.
    function stepFlumes(dt, snapNow) {
      const used = new Set()
      for (const s of sprites.values()) if (s.transit) for (const key of s.transit.chutes) used.add(key)
      for (const [key, was] of flumes) {
        const goal = used.has(key) ? 1 : 0
        flumes.set(key, snapNow ? goal : was + clamp(goal - was, -dt / TM.lightMs, dt / TM.lightMs))
      }
    }

    // ---- What the jobs say about the set pieces -------------------------------------

    const at = (station) => (world.slots[station] || []).filter(Boolean)
    const settled = (id) => { const s = sprites.get(id); return s && !s.transit && !s.jump && !s.wait && !s.ceremony && queue.state(id) === null }

    // The arch's lamps say what the gate said about the product under it: ticking
    // while it runs, then green or pink for as long as that product stays.
    function gateMode(now) {
      const under = at('gate').filter(settled).map((id) => snapshot.byId.get(id).verdicts)
      if (now - cues.gateFail < 1600 || under.some((v) => v && v.gate === 'FAIL')) return 'fail'
      if (now - cues.gatePass < 2400 || under.some((v) => v && v.gate === 'PASS')) return 'pass'
      return under.length ? 'run' : 'off'
    }

    function fixtures(list, now) {
      const F = baked.fixtures
      const lensZ = geo.districts.get('lens').lift
      for (const ring of world.rings) {
        const view = ring.job ? snapshot.byId.get(ring.job) : null
        const here = ring.job && settled(ring.job)
        for (const st of ring.stations) {
          list.push({ depth: st.x + st.y, draw: () => {
            if (!st.routed) return P.dustSheet(pen, st, ring, lensZ, lightOf('lens'))
            P.lensPost(pen, st, ring, lensZ, st.staffed && here)
            if (st.staffed && here) P.beam(pen, { x: st.x, y: st.y, z: lensZ + 1.0 * ring.scale }, { x: ring.x, y: ring.y, z: lensZ + 0.9 * ring.scale }, view.kind === 'files', amb, calm ? 0.8 : 0.75 + 0.25 * Math.sin(amb * 3 + st.x))
          } })
        }
      }
      const gate = gateAt()
      const mode = gateMode(now)
      list.push({ depth: gate.x + gate.y - gate.half - 0.2, draw: () => {
        P.gateLamps(pen, gate, mode, amb)
        if (mode === 'run') P.scan(pen, gate, calm ? 0.5 : 0.5 + 0.5 * Math.sin(amb * 2.2), C.cyan, 0.8)
        if (mode === 'pass') { const f = since(cues.gatePass, TM.sweepMs); if (f < 1) P.scan(pen, gate, Math.sin(f * Math.PI), C.pass, 1.3) }
      } })
      if (F.tower) {
        const approving = at('approve').some(settled)
        const slam = since(cues.slam, TM.stampMs)
        const down = slam < 1 ? (slam < 0.22 ? ease(slam / 0.22) : slam < 0.6 ? 1 : 1 - ease((slam - 0.6) / 0.4)) : approving ? 0.3 + (calm ? 0 : 0.07 * Math.sin(amb * 1.3)) : 0
        list.push({ depth: F.tower.press.x + F.tower.press.y + 0.2, draw: () => P.press(pen, F.tower.press, geo.districts.get('tower').lift, down, slam < 1 ? cues.slamColor : mix(C.purple, C.white, 0.3)) })
        // The top lamp goes magenta when the approver hands the call to a person, and with every siren.
        const escalated = snapshot.jobs.some((v) => v.stage === 'needs-human' && v.cause && v.cause.kind === 'approver')
        list.push({ depth: F.tower.lamps.x + F.tower.lamps.y + 3, draw: () => P.lampStack(pen, F.tower.lamps, ['pilot', approving ? 'run' : 'off', now - cues.approved < 3500 ? 'pass' : escalated || sirenNow(now) > 0.05 ? 'human' : 'off'], amb) })
      }
      const loud = sirenNow(now)
      if (F.alarm) {
        const waiting = world.alarm.waiting
        // The settled alarm: one slow pulse per waiting job, in a row, then a pause. Never faster than once a second.
        // While the siren is on, the lamp turns instead. Asked for less motion: a still lamp.
        const slow = calm ? (waiting.length ? 0.85 : 0) : ALARM.settledBeacon(now - t0, waiting.length)
        const level = (slow + (ALARM.sirenBeacon(now - t0) - slow) * loud) * (0.3 + 0.7 * juice.run)
        list.push({ depth: F.alarm.beacon.x + F.alarm.beacon.y, draw: () => P.beacon(pen, F.alarm.beacon, C.magenta, level) })
        if (waiting.length) {
          list.push({ depth: F.alarm.panel.x + F.alarm.panel.y + 0.2, draw: () => P.panel(pen, F.alarm.panel, waiting.slice(0, 2).map((id) => snapshot.byId.get(id).num).join(' '), Math.max(0, waiting.length - 2)) })
          // A faint haze over the pad, and a steady lamp at each slot with a job on it.
          list.push({ depth: F.alarm.pad.x + F.alarm.pad.y - 3, draw: () => pen.glow(F.alarm.pad.x, F.alarm.pad.y, geo.districts.get('alarm').lift + 0.5, 4.6, C.magenta, 0.09 * lightOf('alarm')) })
          for (const id of waiting) {
            const p = world.byId.get(id)
            if (p && settled(id)) list.push({ depth: p.x + p.y - 0.6, draw: () => P.padLamp(pen, p.x + 0.95 * p.scale, p.y - 0.55 * p.scale, p.z, 0.9 * (0.3 + 0.7 * juice.run)) })
          }
        }
      }
      // A siren lamp on each district: dark unless the siren is on, and then turning, each out of step with the next.
      baked.beacons.forEach((b, i) => list.push({ depth: b.x + b.y + 0.4, draw: () => P.beacon(pen, b, C.magenta, calm ? 0 : loud * ALARM.sirenBeacon(now - t0 + i * 230), 0.66) }))
      if (F.handoff) {
        const waiting = at('handoff').length
        const color = mix(C.amber, C.cyan, calm ? 0.3 : 0.5 + 0.5 * Math.sin(amb * 0.9))
        list.push({ depth: F.handoff.beacon.x + F.handoff.beacon.y, draw: () => P.beacon(pen, F.handoff.beacon, color, waiting ? 0.7 + (calm ? 0 : 0.2 * Math.sin(amb * 1.8)) : 0) })
      }
      if (F.done) list.push({ depth: F.done.flag.x + F.done.flag.y, draw: () => P.flag(pen, F.done.flag, cues.flagUp, amb, calm) })
      // The rack beside the bays: a mat under each job on it, and a sign that says how many.
      for (const p of world.products) {
        if (!p.racked || !settled(p.id)) continue
        list.push({ depth: p.x + p.y - 0.4, draw: () => {
          pen.disc(p.x, p.y, p.z + 0.02, 0.5 * (p.scale / T.product.rackScale), pen.tone(mix(C.steel, C.white, 0.12)))
          pen.hoop(p.x, p.y, p.z + 0.03, 0.5 * (p.scale / T.product.rackScale), mix(C.lifted, C.white, 0.25), 1.2)
        } })
      }
      for (const rack of world.racks) {
        // At the head of the row, and large enough to read from across a room, whatever the zoom.
        list.push({ depth: rack.x + rack.y, draw: () => {
          const at = screen(rack.x, rack.y, rack.z + 0.45)
          const px = Math.max(10, 12 * cam.zoom)
          const text = `+${rack.count} more`
          ctx.save()
          ctx.font = `700 ${px}px ui-monospace, Menlo, Consolas, monospace`
          ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
          const w = ctx.measureText(text).width + px * 1.2
          // Its right end is at the head of the row, so it never lies over the first job there.
          ctx.beginPath(); A.rr(ctx, at.x - w, at.y - px * 0.9, w, px * 1.8, px * 0.5); ctx.fillStyle = alpha(C.charcoal, 0.9); ctx.fill()
          ctx.fillStyle = C.text
          ctx.fillText(text, at.x - w / 2, at.y + 0.5)
          ctx.restore()
        } })
      }
      // The round counter on each bench with a job on it.
      const forge = geo.districts.get('forge')
      for (const pad of world.pads) {
        if (pad.station !== 'build' || pad.free) continue
        const view = snapshot.byId.get(world.slots.build[pad.slot])
        if (view && view.round) list.push({ depth: pad.x + pad.y + 0.9, draw: () => P.plate(pen, pad.x + 0.62 * pad.scale, pad.y + 0.66 * pad.scale, forge.lift + 0.22, view.round, view.roundLimit) })
      }
      for (const dock of world.docks) {
        const away = cues.boatsAway.get(dock.repo) || 0
        const back = clamp((now - away) / 900, 0, 1)
        if (back > 0) list.push({ depth: dock.x + dock.y + 1.7, draw: () => P.boat(pen, dock.x + 0.85, dock.y + 0.85, dock.color, calm ? 0 : Math.sin(amb * 1.4 + dock.x) * 1.3, back, null) })
      }
      const driver = people.get('driver')
      if (driver) list.push({ depth: driver.p.x + driver.p.y - 0.4, draw: () => P.truck(pen, driver.p.x - 1.5, driver.p.y + 0.1, 0, driver.alpha) })
    }

    // ---- The path trail of the job in focus -------------------------------------------

    function trail() {
      const s = sprites.get(selected)
      if (!s) return
      const v = s.view
      const ends = v.kind === 'files' ? ['handoff', 'delivered'] : v.kind === 'both' ? ['handoff', 'merged'] : ['merged']
      const line = [...TRAIL, ...ends]
      const cleared = s.target.facets
      const node = (name) => { const n = geo.nodes.get(name); return { x: n.x, y: n.y, z: OW.state.liftAt(n.x, n.y) } }
      const walk = (from, to, color, dash) => {
        const names = OW.motion.route(from, to)
        if (!names) return
        const pts = names.flatMap((name, i) => {
          if (name.startsWith('rail')) return []
          const slide = OW.scene.plan().slides.get(names[i - 1] + '>' + name)
          if (slide) return slide
          const n = node(name)
          return [[n.x, n.y, n.z + 0.03]]
        })
        pen.line(pts, 2.4, color, dash)
      }
      for (let i = 1; i < line.length; i++) {
        const done = i < cleared || (i === cleared && line[i] === v.station) || (v.done && v.stage !== 'rejected')
        walk(line[i - 1], line[i], done ? alpha(C.cyan, 0.8) : alpha(C.muted, 0.5), done ? null : [3, 7])
      }
      // Off the main line: waiting on someone, or scrapped.
      if (!line.includes(v.station)) walk(line[clamp(cleared, 0, TRAIL.length - 1)], v.station, alpha(v.stage === 'needs-human' || !v.known ? C.magenta : C.amber, 0.8), [3, 6])
      if (v.round > 1) {
        // The rework loop it has been round, with a patch for each time.
        const rail = OW.motion.route('review', 'build').filter((n) => n.startsWith('rail') && geo.nodes.get(n).z).map((n) => { const p = geo.nodes.get(n); return [p.x, p.y, p.z + 0.12] })
        pen.line(rail, 3, alpha(C.amber, 0.9), [5, 5])
        const mid = geo.nodes.get('rail-2')
        pen.at(mid.x, mid.y, mid.z + 0.75, (g) => {
          g.beginPath(); A.rr(g, -13, -8, 26, 16, 5); g.fillStyle = alpha(C.charcoal, 0.9); g.fill()
          g.save(); g.translate(-5, 0); A.icon(g, 'patch', 9, mix(C.text, C.amber, 0.22)); g.restore()
          g.fillStyle = C.amber; g.font = '700 8px ui-monospace, Menlo, Consolas, monospace'; g.textAlign = 'left'; g.textBaseline = 'middle'
          g.fillText(`${v.round - 1}`, 2, 0.5)
        })
      }
      line.forEach((name, i) => {
        const n = node(name)
        const here = name === v.station
        const done = i < cleared || (v.done && v.stage !== 'rejected')
        if (here) return // the product's own glowing ring marks where it is
        if (done) pen.disc(n.x, n.y, n.z + 0.04, 0.2, C.cyan)
        else { pen.disc(n.x, n.y, n.z + 0.04, 0.2, alpha(C.charcoal, 0.9)); pen.hoop(n.x, n.y, n.z + 0.04, 0.2, C.muted, 1.5) }
      })
    }

    // ---- A frame ------------------------------------------------------------------------

    function ambient(dt) {
      if (calm) return
      const forge = geo.districts.get('forge')
      const lit = lightOf('forge')
      const [fx, fy] = [forge.rect.x + geo.wall + 1.3, forge.rect.y + geo.wall + 2.2]
      // Embers from the forge mouth, smoke from its chimney: more when it is working.
      const run = juice.run * (dt / 16)
      if (Math.random() < (0.02 + 0.2 * lit) * run) emit('ember', fx, fy, forge.lift + 0.7)
      if (Math.random() < 0.05 * lit * run) emit('smoke', fx, fy - 1.2, forge.lift + 4.1)
      for (const f of baked.falls) if (Math.random() < 0.035 * run) emit('mist', f.x, f.y, -0.6)
      // Smoke where something just went wrong, for as long as the siren is on; sparks while the accident plays.
      const now = performance.now()
      for (const inc of incidents.values()) {
        const ms = now - inc.t0
        if (ms < AL.sirenDelayMs + AL.sirenMs && Math.random() < 0.09 * (dt / 16)) emit('smoke', inc.site.x + 0.4, inc.site.y + 0.4, inc.site.z + 1.1)
        if (ms < AL.accidentMs && inc.kind !== 'approver' && Math.random() < 0.3 * (dt / 16)) emit('spark', inc.site.x + 0.5, inc.site.y + 0.5, inc.site.z + 0.9, 2)
      }
      const up = world.products.some((p) => p.station === 'delivered') ? 1 : 0
      cues.flagUp += clamp(up - cues.flagUp, -dt / 700, dt / 700)
    }

    function drawGround() {
      // The belts move at a walking pace, even when empty.
      const now = performance.now()
      const run = (b) => pen.floor(0.025, (g) => {
        g.lineCap = 'round'
        g.lineWidth = 0.09
        g.strokeStyle = alpha(mix(C.blue, C.white, 0.35), 0.75)
        g.setLineDash([0.16, 0.62])
        g.lineDashOffset = -amb * 0.9 * ((reverse.get(b.edge) || 0) > now ? -1 : 1)
        g.beginPath(); g.moveTo(b.a.x, b.a.y); g.lineTo(b.b.x, b.b.y); g.stroke()
      })
      for (const b of baked.belts) {
        if (!b.walls.length) { run(b); continue }
        ctx.save()
        clipAround(b.walls, b.box)
        run(b)
        ctx.restore()
      }
      // Glints on the water.
      ctx.save()
      ctx.lineCap = 'round'
      ctx.lineWidth = Math.max(0.75, 1.5 * cam.zoom)
      for (const s of shimmer) {
        const [a, b] = [screen(s.x - s.len / 2, s.y + s.len / 2), screen(s.x + s.len / 2, s.y - s.len / 2)]
        ctx.strokeStyle = alpha(mix(C.cyan, C.white, 0.5), 0.1 + 0.26 * (0.5 + 0.5 * Math.sin(amb * 1.1 + s.phase)))
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke()
      }
      ctx.restore()
    }

    function drawAir() {
      // Dust adrift in the dark, and a maintenance drone on its rounds. Decoration: small, slow, dull.
      ctx.save()
      ctx.fillStyle = C.text
      for (const m of motes) {
        const x = ((m.x + amb * m.speed) % 1) * size.w
        const y = ((m.y + Math.sin(amb * 0.1 + m.phase) * 0.012 + 1) % 1) * size.h
        ctx.globalAlpha = 0.06 + 0.07 * (0.5 + 0.5 * Math.sin(amb * 0.6 + m.phase))
        ctx.fillRect(x, y, m.size, m.size)
      }
      ctx.restore()
      if (!calm) {
        const [a, b] = [geo.nodes.get('rail-1'), geo.nodes.get('rail-3u')]
        const f = 0.5 - 0.5 * Math.cos(amb * 0.07)
        P.drone(pen, a.x + (b.x - a.x) * f - 1.4, a.y + (b.y - a.y) * f - 1.2, 4.4, amb)
      }
    }

    function draw(now) {
      const key = layoutKey()
      if (key !== sceneKey) { bake(); sceneKey = key }
      ctx.globalAlpha = 1
      if (jolt.x || jolt.y) {
        // Mid-shake the scenery doesn't quite cover the canvas: put the void behind it.
        ctx.setTransform(1, 0, 0, 1, 0, 0)
        ctx.fillStyle = C.void
        ctx.fillRect(0, 0, canvas.width, canvas.height)
      }
      homeSpace()
      ctx.drawImage(dimScene, 0, 0, dimScene.width, dimScene.height, 0, 0, size.w, size.h)
      // Each district's lights, as far up as its work has brought them, breathing a little.
      const px = size.dpr * bakeScale
      for (const d of world.districts) {
        const level = lightOf(d.id)
        const h = baked.hulls.get(d.id)
        if (level < 0.01 || !h) continue
        ctx.save()
        ctx.beginPath()
        for (const poly of h.hulls) trace(ctx, poly)
        ctx.clip()
        ctx.globalAlpha = level * (calm ? 1 : 0.955 + 0.045 * Math.sin(amb * 0.8 + d.rect.x))
        const [x, y, w, hh] = [Math.max(0, h.x0), Math.max(0, h.y0), Math.min(size.w, h.x1) - Math.max(0, h.x0), Math.min(size.h, h.y1) - Math.max(0, h.y0)]
        if (w > 0 && hh > 0) ctx.drawImage(litScene, x * px, y * px, w * px, hh * px, x, y, w, hh)
        ctx.restore()
      }
      // Each flume a job is sliding down, lit over whatever district it stands in. Every flume ends
      // at the Scrap Heap, so it has the Scrap Heap's share of the power.
      const scrapPower = power.has('scrap') ? power.get('scrap') : 1
      for (const [key, level] of flumes) {
        const layer = level < 0.01 ? null : flumeLayer(key)
        if (!layer) continue
        ctx.globalAlpha = level * scrapPower
        ctx.drawImage(layer.canvas, layer.x, layer.y, layer.w, layer.h)
      }
      ctx.globalAlpha = 1
      screenSpace()
      guard('the ground', drawGround)
      guard('the trail', trail)

      // Everything that stands on the island, back to front.
      const list = []
      for (const s of sprites.values()) if (s.alpha > 0) list.push({ depth: s.x + s.y, draw: () => drawProduct(s) })
      for (const a of actors.values()) list.push({ depth: a.x + a.y, draw: () => drawActor(a) })
      for (const a of people.values()) list.push({ depth: a.p.x + a.p.y + 0.6, draw: () => drawPerson(a) })
      guard('the set pieces', () => fixtures(list, now))
      const over = []
      for (const e of effects) {
        if (now < e.t0) continue
        const f = clamp((now - e.t0) / e.ms, 0, 1)
        if (e.depth) list.push({ depth: e.depth(f), draw: () => e.draw(f) })
        else over.push(() => e.draw(f))
      }
      list.sort((a, b) => a.depth - b.depth)
      for (const item of list) guard('something on the island', item.draw)
      guard('the particles', drawParticles)
      guard('the siren', () => drawAlarm(now))
      for (const fn of over) guard('an effect', fn)

      // What is written: the board's chips at the lens stations and the gate, then each product's own.
      guard('the chips', () => {
        const lensZ = geo.districts.get('lens').lift
        for (const ring of world.rings) {
          if (!ring.job) continue
          for (const st of ring.stations) {
            if (!st.routed) continue
            const side = st.side
            const p = screen(st.stand.x, st.stand.y, lensZ)
            ctx.save()
            ctx.translate(p.x + side * 21 * cam.zoom * ring.scale, p.y - 26 * cam.zoom * ring.scale)
            G.chip(ctx, { label: st.short, verdict: st.verdict, advisory: st.advisory }, cam.zoom * ring.scale, st.staffed, side)
            ctx.restore()
          }
        }
        const gate = gateAt()
        const mode = gateMode(now)
        if (mode !== 'off') {
          const p = screen(gate.x + 0.3, gate.y - gate.half - 0.4, gate.z + gate.top + 0.9)
          ctx.save(); ctx.translate(p.x, p.y)
          G.chip(ctx, { label: 'gate', verdict: mode === 'pass' ? 'PASS' : mode === 'fail' ? 'FAIL' : 'pending', advisory: false }, cam.zoom, mode === 'run', 1)
          ctx.restore()
        }
      })
      // One clock for every counter, so they all switch together; a frozen floor always shows the cost.
      const ms = still ? 0 : performance.now() - t0
      for (const s of sprites.values()) if (s.alpha > 0 && !s.target.plain) guard('a label', () => drawOverlay(s, ms))
      guard('the air', drawAir)
      if (juice.run < 0.999) {
        // The power is out: what is left of the light is a glimmer.
        ctx.fillStyle = alpha(C.black, PW.veil * (1 - juice.run))
        ctx.fillRect(0, 0, size.w, size.h)
      }
    }

    function frame(now) {
      raf = 0
      if (!world) return
      const began = performance.now()
      // A long gap means frames were stopped (a window out of sight): the rate across it says nothing.
      if (now - lastFrame > 1000) { governor.rest(now); fps.at = now; fps.frames = 0; fps.work = 0 }
      const dt = clamp(now - lastFrame, 0, 100)
      lastFrame = now
      fps.frames++
      if (now - fps.at >= 1000) {
        fps.value = Math.round((fps.frames * 1000) / (now - fps.at))
        fps.workMs = fps.work / fps.frames
        fps.at = now; fps.frames = 0; fps.work = 0
        // Once a second: are frames coming fast enough to go on drawing all of this?
        if (!still && governor.sample(fps.value, now) !== q.level) retune()
      }
      stepPower(now, dt, false)
      // Ambient time: what loops and breathes runs on it, and it stops when the power does.
      if (!calm) amb += (dt / 1000) * juice.run
      for (const [id, inc] of incidents) {
        const s = sprites.get(id)
        const over = now - inc.t0 >= ALARM.totalMs
        if (!over && !(!s || s.leaving || s.target.station !== 'needs-human')) continue
        incidents.delete(id)
        // Resolved while its siren was still on: the siren stops with it.
        if (!over && !incidents.size) sound('quiet')
      }
      haze = calm ? 0 : ALARM.ambient(haze, sirenNow(now), dt)
      const { started, skipped } = queue.tick(now)
      for (const item of started) startTransit(item, now)
      for (const item of skipped) {
        const s = sprites.get(item.job)
        if (s) { s.wait = false; s.jump = s.alpha > 0; if (!s.jump) settle(s) }
      }
      for (const s of [...sprites.values()]) step(s, now, dt)
      stepCrew(now, dt)
      stepPeople(dt)
      stepLights(dt, false)
      stepFlumes(dt, false)
      stepCamera(now, dt)
      effects = effects.filter((e) => now - e.t0 < e.ms)
      if (baked) ambient(dt)
      stepParticles(dt)
      draw(now)
      place()
      fps.work += performance.now() - began
      schedule()
    }

    // The governor moved a level (or someone chose another quality): draw at it from now on.
    function retune() {
      const before = q
      q = governor.state()
      if (particles.length > TM.maxParticles * q.particles) particles.length = Math.floor(TM.maxParticles * q.particles)
      if (q.scale !== before.scale) { fit(); if (world) { draw(performance.now()); place() } } else aim()
    }

    // Frames only while the tab can be seen.
    function schedule() {
      if (!raf && !document.hidden) raf = requestAnimationFrame(frame)
    }

    function snap() {
      queue.clear()
      effects = []
      particles.length = 0
      sound('quiet')
      // Frames stopped while the tab was away: the rate measured before then says nothing about now.
      governor.rest(performance.now())
      fps.at = performance.now(); fps.frames = 0; fps.work = 0
      // No replay: an alarm that is already on is shown settled, with no accident and no siren.
      incidents.clear()
      haze = 0
      tour.shot = null
      jolt = { x: 0, y: 0 }
      // A view moved to by hand stays; any other camera starts again from the overview.
      Object.assign(look, hand || { f: 1, cx: size.w / 2, cy: size.h / 2 })
      aim()
      for (const s of [...sprites.values()]) {
        if (s.leaving) { remove(s); continue }
        s.wait = false
        settle(s)
        s.alpha = 1
      }
      if (world) {
        syncCrew(false)
        for (const a of [...actors.values()]) { if (a.state === 'leave' || a.state === 'salute') actors.delete(a.key); else { a.x = a.m.x; a.y = a.m.y; a.alpha = 1; a.state = 'work' } }
        stepPeople(1e6)
        stepLights(0, true)
        stepFlumes(0, true)
        stepPower(performance.now(), 0, true)
        cues.flagUp = world.products.some((p) => p.station === 'delivered') ? 1 : 0
      }
      lastFrame = performance.now()
      if (world) { draw(lastFrame); place() }
    }

    // What a poll's events set off, beyond the moves themselves.
    function cue(e, s, now) {
      const v = s.view
      if (e.type === 'gate-result') {
        sound(e.result === 'PASS' ? 'chime' : 'buzz')
        if (e.result === 'PASS') { cues.gatePass = now; cues.gateFail = -Infinity } else {
          // The arch buzzes, an X flashes on the product and the belt runs backward. No siren: this is a round, not an alarm.
          cues.gateFail = now; cues.gatePass = -Infinity
          reverse.set('build>gate', now + 5000)
          effect({ ms: 1500, draw: (f) => {
            const p = screen(s.x, s.y, s.z + 1.2)
            ctx.save()
            ctx.globalAlpha = (1 - f) * (0.55 + 0.45 * Math.cos(f * 1.5 * TM.flashHz * Math.PI * 2))
            ctx.translate(p.x, p.y)
            A.icon(ctx, 'x', 44 * cam.zoom, C.magenta)
            ctx.restore()
          } })
        }
        s.pops.seal = { name: 'gate', at: now }
      } else if (e.type === 'verdict') {
        s.pops.seal = { name: e.reviewer, at: now }
        sound('seal')
        const ring = world.rings.find((r) => r.job === e.job)
        const st = ring && ring.stations.find((x) => x.name === e.reviewer)
        const z = geo.districts.get('lens').lift
        if (st) effect({ ms: 420, draw: (f) => P.beam(pen, { x: st.x, y: st.y, z: z + 1.0 * ring.scale }, { x: ring.x, y: ring.y, z: z + 0.9 * ring.scale }, false, amb, 2.6 * (1 - f)) })
      } else if (e.type === 'decision') {
        // APPROVE: the stamp comes down, green. ESCALATE: it stays up, and the lamp stack goes magenta.
        if (e.decision !== 'APPROVE') return
        cues.slam = now
        cues.slamColor = C.pass
        sound('stamp', { delayMs: TM.stampMs * 0.22 })
        const press = baked && baked.fixtures.tower ? baked.fixtures.tower.press : s
        cues.approved = now
        ring(press.x, press.y, geo.districts.get('tower').lift + 0.25, C.pass, 1000)
      } else if (e.type === 'new-round') {
        if (e.round > 1) s.pops.patch = now
      } else if (e.type === 'coin') {
        s.pops.coin = now
      } else if (e.type === 'move') {
        if (e.from === 'intake' && e.to === 'spec') {
          // Accepted: the stamp lands. An issue that spans repos sheds a parcel for each other one.
          sound('stamp')
          ring(s.x, s.y, s.z, C.pass)
          v.splitColors.slice(0, 3).forEach((color, i) => {
            const [x0, y0] = [s.x, s.y]
            effect({ ms: 1700, draw: (f) => {
              const p = screen(x0 + 1.2 + f * (1.4 + i * 0.5), y0 - 0.6 - f * (1.6 - i * 0.7), s.z + Math.sin(f * Math.PI) * 0.8)
              ctx.save(); ctx.globalAlpha = Math.min(1, 3 * (1 - f)); ctx.translate(p.x, p.y); ctx.scale(cam.zoom, cam.zoom)
              ctx.beginPath(); A.rr(ctx, -5, -9, 10, 9, 2); ctx.fillStyle = color || C.muted; ctx.fill()
              ctx.restore()
            } })
          })
        }
        if (e.to === 'delivered') sound('merge')
        const shelf = { x: s.x, y: s.y, z: s.z + 1 }
        if (e.to === 'needs-info') letter(shelf, authorAt())
        if (e.from === 'needs-info' && e.to === 'intake') letter(authorAt(), shelf)
      }
    }

    // The world moved on: take the new targets, and queue what the events say
    // to show. `events` null means "don't animate": first load, or a hidden tab.
    function update(nextWorld, nextSnapshot, events) {
      world = nextWorld
      snapshot = nextSnapshot
      const now = performance.now()
      for (const p of world.products) {
        let s = sprites.get(p.id)
        if (!s) {
          s = { id: p.id, x: p.x, y: p.y, z: p.z + (p.stand || 0), lift: p.z, extra: p.stand || 0, scale: p.scale, alpha: events && !still ? 0 : 1, target: p, view: null, transit: null, ceremony: null, carried: null, hold: null, jump: false, wait: false, leaving: false, phase: (A.hash(p.id) % 1000) / 1000, pops: { patch: -Infinity, coin: -Infinity, seal: null } }
          sprites.set(p.id, s)
          addButton(s)
        }
        s.target = p
        s.view = snapshot.byId.get(p.id)
        s.leaving = false
        label(s)
      }
      for (const s of sprites.values()) {
        if (!world.byId.has(s.id)) { s.leaving = true; s.transit = null; s.ceremony = null; s.hold = null; queue.drop(s.id) }
      }
      syncNames()
      if (!events) return snap()
      // An escalation first: the crew on the floor react to it as they are told who stays on shift.
      for (const e of events) if (e.type === 'move' && e.to === 'needs-human') guard('an escalation', () => escalate(e, now))
      syncCrew(true)
      for (const e of events) {
        const s = sprites.get(e.job)
        if (!s || s.leaving) continue
        if (tour.mode === 'tour') {
          // A new shot takes the camera back from the hand.
          const shot = ALARM.shot(tour.shot, e, now)
          if (shot !== tour.shot) hand = null
          tour.shot = shot
        }
        if (e.type === 'arrive' && e.stage === 'intake') {
          // Off stage until its turn to come down the tube (or off the return truck).
          s.wait = true
          s.alpha = 0
          queue.push({ job: e.job, to: 'intake', arrive: true, returning: e.returning }, now)
        } else if (e.type === 'move') {
          queue.push({ job: e.job, from: e.from, to: e.to }, now)
        }
        guard('a cue', () => cue(e, s, now))
      }
      schedule()
    }

    function select(id) {
      selected = id
      schedule()
    }

    new ResizeObserver(() => { fit(); if (world) { draw(performance.now()); place() } }).observe(canvas)
    stepPower(performance.now(), 0, true)
    document.addEventListener('visibilitychange', schedule)
    // Canvas text falls back until the bundled font is in: draw the scenery again when it is.
    if (document.fonts && document.fonts.load) {
      Promise.all([document.fonts.load('700 12px "Inter"'), document.fonts.ready]).then(() => { sceneKey = null; schedule() }, () => {})
    }
    fit()

    // The camera: overview, tour or follow. Choosing one, even the one that is on, lets go of a view moved to by hand.
    // On a wall display the scenery is baked again: larger for a camera that moves in, one to one without.
    function setMode(mode) {
      if (tour.mode === mode && !hand) return
      const moved = tour.mode !== 'overview'
      tour.mode = mode
      tour.shot = null
      hand = null
      if (!free && moved !== (mode !== 'overview')) fit()
      schedule()
    }

    // Less motion, or the usual amount. Either way the island is put as it stands now: nothing half-played is left over.
    function setMotion(less) {
      const next = still || less === true
      if (calm === next) return
      calm = next
      if (world) snap()
      schedule()
    }

    function setQuality(mode) {
      governor.set(mode)
      retune()
      schedule()
    }

    // What the screen can do: a few frames that draw nothing, timed, before the governor judges any that do.
    function calibrate() {
      const gaps = []
      let last = 0
      const tick = (t) => {
        if (last) gaps.push(t - last)
        last = t
        if (gaps.length < T.quality.calibrateFrames) requestAnimationFrame(tick)
        else governor.calibrate(gaps)
      }
      if (!document.hidden) requestAnimationFrame(tick)
      else document.addEventListener('visibilitychange', () => requestAnimationFrame(tick), { once: true })
    }
    if (!still) calibrate()

    return {
      update, snap, select,
      power: setPower,
      mode: setMode,
      // Whom the Follow camera stays with (null: nobody, so it holds the overview).
      follow(id) { tour.follow = id; schedule() },
      // The keys of the camera moved by hand: closer (1) or further (-1) about mid-screen; a step left, right, up or down.
      zoom(dir) { if (free) byHand((v) => CAM.zoomAt(v, { x: size.w / 2, y: size.h / 2 }, v.f * (dir > 0 ? FREE.keyZoom : 1 / FREE.keyZoom), size, FREE.maxZoom)) },
      pan(x, y) { if (free) byHand((v) => CAM.pan(v, -x * FREE.panPx, -y * FREE.panPx, size, FREE.maxZoom)) },
      // Whether a view moved to by hand is held.
      held: () => hand !== null,
      motion: setMotion,
      quality: setQuality,
      // For the debug panel, and for checking the page by hand.
      camera: () => ({ ...cam }),
      inspect: () => ({
        zoom: cam.zoom, calm, fps: fps.value, frameMs: fps.workMs,
        look: { ...look }, bakeScale,
        quality: governor.state(),
        canvas: { width: canvas.width, height: canvas.height, dpr: size.dpr },
        tour: { on: tour.mode === 'tour', mode: tour.mode, follow: tour.follow, shot: tour.shot ? { ...tour.shot } : null, hand: hand !== null },
        power: { on: juice.on, run: juice.run, districts: Object.fromEntries(power) },
        alarm: { siren: sirenNow(performance.now()), haze, waiting: world ? world.alarm.waiting.length : 0, incidents: [...incidents].map(([job, inc]) => ({ job, kind: inc.kind, ms: performance.now() - inc.t0, phase: ALARM.phase(performance.now() - inc.t0), district: inc.site.district })) },
        queue: queue.size(),
        sprites: [...sprites.values()].map((s) => ({ id: s.id, x: s.x, y: s.y, z: s.z, alpha: s.alpha, moving: s.transit !== null, held: s.hold !== null, cart: Boolean(s.transit && s.transit.cart), ceremony: s.ceremony !== null, target: { x: s.target.x, y: s.target.y }, station: s.target.station })),
        crew: [...actors.values()].map((a) => ({ key: a.key, role: a.m.role, state: a.state, x: a.x, y: a.y, alpha: a.alpha, moving: Boolean(a.moving) })),
        people: [...people.keys()],
        lights: Object.fromEntries(lights),
        flumes: Object.fromEntries(flumes),
        effects: effects.length, particles: particles.length,
        // Everything that could grow, and what stops it.
        pools: { particles: [particles.length, Math.floor(TM.maxParticles * q.particles)], effects: [effects.length, TM.maxEffects], crew: [actors.size, T.crew.max], buttons: layer.childElementCount },
      }),
    }
  }

  OW.render = { create }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
