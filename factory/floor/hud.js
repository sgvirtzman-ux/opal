/* Opal Works: the HUD. The title plate, who is waiting for a person, the Items
   list, the job panel, the camera and sound switches, the Menu (settings, what
   the shapes mean, the keys), the ticker and the "connection lost" lantern.

   Plain DOM over the canvas, built from the same job views the world is. The
   Items list holds everything the island shows and needs no canvas at all.

   Every control is a real button, link or input, so Tab reaches it and a
   visible ring shows where the keyboard is. The keys: M map view, F follow,
   T tour, + and - to zoom, the arrows to move the view, S sound, I the list,
   ? the menu, Esc to close and go back to the whole island. What just
   happened is also said through a polite live region, no faster than one
   sentence every three seconds (news.js). No status is a color alone.

   Job titles come from issue text, which is untrusted: everything here goes in
   as text nodes and attributes, never as markup. */
(function (OW) {
  const SHORT = OW.data.SHORT
  const MAX_COINS = 12
  const MAX_ALERTS = 4
  const MARK = { PASS: '✓', CHANGES: '△', FAIL: '×', pending: '·' }
  const CAMERAS = ['overview', 'follow', 'tour']

  const $ = (id) => document.getElementById(id)

  // el('a', { class, href, text, onclick }, ...children): strings become text.
  function el(tag, props, ...children) {
    const node = document.createElement(tag)
    for (const [key, value] of Object.entries(props || {})) {
      if (value === null || value === undefined || value === false) continue
      if (key === 'text') node.textContent = value
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value)
      else node.setAttribute(key, value === true ? '' : value)
    }
    node.append(...present(children))
    return node
  }

  const present = (children) => children.flat().filter((c) => c !== null && c !== undefined && c !== false)
  // Replace what a node holds; nothing for a null, so a missing part is just missing.
  const fill = (node, ...children) => node.replaceChildren(...present(children))

  // Redraw a part only when what it shows has changed, so a poll every two
  // seconds doesn't pull focus or a hover out from under anyone.
  function changed(node, what) {
    const key = JSON.stringify(what)
    if (node.dataset.shown === key) return false
    node.dataset.shown = key
    return true
  }

  // ---- Verdict chips: the board's labels and values -------------------------

  function chip(label, verdict, waiting, title, advisory) {
    const cls = ['PASS', 'CHANGES', 'FAIL'].includes(verdict) ? verdict : verdict === 'pending' ? (waiting ? 'wait' : '') : 'bad'
    return el('span', { class: `chip ${advisory ? 'adv' : ''} ${cls}`, title: `${title}: ${verdict}` },
      el('span', { class: 'mark', 'aria-hidden': 'true', text: MARK[verdict] || '?' }),
      label,
      el('span', { class: 'sr', text: ` ${verdict}${advisory ? ', advisory' : ''}` }))
  }

  function roundRow(view, r) {
    const current = r.round === view.round
    const cells = [chip('gate', r.gate, current && view.stage === 'gate', 'gate', false)]
    if (r.gate === 'PASS') {
      for (const name of view.reviewers) {
        const adv = view.advisory.includes(name)
        cells.push(chip(SHORT[name] || name, r.reviews[name] || 'pending', current && view.stage === 'review',
          adv ? `${name} (advisory)` : name, adv))
      }
    }
    return el('div', { class: 'round' }, el('span', { class: 'r', text: `R${r.round}` }), el('span', { class: 'cells' }, cells))
  }

  const where = (view) => (view.known ? view.districtName : `Unknown stage "${view.stage}"`)
    + (view.round ? `, round ${view.round}` : '')

  const waiting = (view) => (view.stage === 'needs-human'
    ? `needs a human${view.cause && view.cause.text ? `: ${view.cause.text}` : ''}`
    : view.flag)

  // "003 needs a human: review rounds exhausted", "007 ready for PR".
  const plain = (view) => `${view.num} ${waiting(view)}`

  // Workspace mode: the job's repo, in the color the board gives it.
  function repoTag(view) {
    if (!view.repo) return null
    const tag = el('span', { class: 'repo', text: view.repo })
    tag.style.setProperty('--repo', view.repoColor)
    return tag
  }

  function links(view) {
    return view.links.map((l) => (l.url
      ? el('a', { href: l.url, target: '_blank', rel: 'noopener', text: l.text })
      : el('span', { text: l.text })))
  }

  // ---- The legend: every shape on the island, drawn with the island's own icons ------

  // [what to draw, the word for it, what it means]. A shape is an icon from the
  // art kit; a color is a swatch, and never appears without its shape's row.
  function legendRows() {
    const C = OW.art.C
    const cause = Object.fromEntries(OW.tables.alarm.causes.map((c) => [c.kind, c]))
    const why = OW.data.CAUSES
    return [
      [{ icon: 'check', color: C.pass }, 'A check', 'PASS, from the gate or a reviewer.'],
      [{ icon: 'wrench', color: C.amber }, 'A wrench', `CHANGES: the job goes back for another round. In the lists it is ${MARK.CHANGES}.`],
      [{ icon: 'x', color: C.magenta }, 'An X', 'the gate failed. A round, never an alarm.'],
      [{ icon: 'dot', color: C.cyan }, 'A dot', 'still working: no verdict yet.'],
      [{ dashed: true, color: C.amber }, 'A dashed outline', 'a reviewer on trial. Its CHANGES never sends a job back.'],
      [{ icon: 'patch', color: C.text }, 'A patch', 'one on the product for each extra round.'],
      [{ icon: 'star', color: C.text }, 'Stars on a robot', 'its model: Fable three, Opus two, Sonnet one, Haiku a dot.'],
      [{ swatch: C.magenta }, 'Magenta, with a beacon', 'a job needs a human. Nothing else on the island is magenta.'],
      ...['builder-blocked', 'gate-failed', 'rounds-exhausted', 'approver', 'merge-failed'].map((kind) => (
        [{ icon: cause[kind].icon, color: C.magenta }, `“${cause[kind].sign}”`, `${why[kind]}.`])),
      [{ icon: 'key', color: C.magenta }, `“${cause['builder-blocked'].keySign}”`, 'the blocked builder is asking for live data.'],
      [{ icon: cause.unknown.icon, color: C.magenta }, `“${cause.unknown.sign}”`, 'it needs a human, and the page couldn\u2019t read why.'],
      [{ swatch: C.amber }, 'An amber beacon', 'the Hand-off Pad: finished and ready for you. Not an alarm.'],
      [{ swatch: C.cyan }, 'Robots and people', 'robots are the agents. A person on the floor means a human is involved.'],
      [{ swatch: C.lifted }, 'A row of small products outside a district', 'more jobs are at that stage than it has bays. Each takes a bay as one comes free.'],
      [{ swatch: C.muted }, 'A district\u2019s name', 'click it to list the jobs there.'],
    ]
  }

  function legendMark(what) {
    const size = 20
    const scale = Math.min(window.devicePixelRatio || 1, 2)
    const node = el('canvas', { width: size * scale, height: size * scale, 'aria-hidden': 'true' })
    const g = node.getContext('2d')
    if (!g) return node
    g.scale(scale, scale)
    g.translate(size / 2, size / 2)
    if (what.icon) OW.art.icon(g, what.icon, 17, what.color)
    else if (what.dashed) { g.strokeStyle = what.color; g.lineWidth = 1.6; g.setLineDash([3, 2.4]); g.beginPath(); g.arc(0, 0, 7, 0, Math.PI * 2); g.stroke() }
    else { g.fillStyle = what.swatch; g.beginPath(); OW.art.rr(g, -6.5, -6.5, 13, 13, 3.5); g.fill() }
    return node
  }

  // A text field takes its own keys; a checkbox or a radio doesn't.
  const typing = (t) => t.isContentEditable || /^(TEXTAREA|SELECT)$/.test(t.tagName || '')
    || (t.tagName === 'INPUT' && !['checkbox', 'radio', 'button'].includes(t.type))

  function create({ demo, alerts: alertsAt = 'open', free = false, held = () => false, onOpen, onClose, onHover, onCamera, onZoom = () => {}, onPan = () => {}, onSound, onSetting }) {
    let trayOpen = false
    let folded = alertsAt === 'collapsed' // the tiles under "n jobs need a human" are folded away
    let trayOf = null // the district the list is narrowed to: { id, name }, or null for every job
    let lastSnapshot = null
    let menuOpen = false
    let menuOpener = null
    let panelFor = null
    let camera = 'overview'
    let soundOn = false
    let chosen = 'auto' // the quality asked for; a frozen demo draws everything whatever was asked

    // ---- Status, banner ----------------------------------------------------

    function status(ok, text) {
      const node = $('status')
      node.className = ok ? 'status' : 'status error'
      fill(node, el('span', { class: 'dot' }), text)
    }

    function banner(problems) {
      const node = $('banner')
      if (changed(node, problems)) fill(node, ...problems.map((p) => el('div', { class: 'banner', text: p })))
    }

    // The factory can't be read (why, and whether it ever was), or it can again (null).
    function outage(text, seen) {
      $('outage').hidden = text === null
      if (text === null) return
      $('outage-title').textContent = seen ? 'Connection lost' : 'Can\u2019t read the factory'
      $('outage-text').textContent = seen ? `${text}. Showing the factory as last seen.` : text
    }

    // ---- Waiting for a person ------------------------------------------------

    // Every job in the Alarm Bay, then every one on the Hand-off Pad: what it
    // is waiting for in plain words, and the first line of the board's hint.
    function alerts(snapshot) {
      const human = snapshot.jobs.filter((v) => v.stage === 'needs-human')
      const pad = snapshot.jobs.filter((v) => v.stage === 'handoff')
      const node = $('alerts')
      const all = [...human, ...pad]
      if (!changed(node, all.map((v) => [v.id, plain(v), v.hint]))) return
      node.hidden = !all.length
      const head = $('alerts-head')
      head.className = `alerts-head ${human.length ? 'human' : ''}`
      const count = (n, one, many) => `${n} ${n === 1 ? one : many}`
      fill(head, el('span', { class: 'lamp', 'aria-hidden': 'true' }), [
        human.length ? count(human.length, 'job needs a human', 'jobs need a human') : null,
        pad.length ? count(pad.length, 'ready for hand-off', 'ready for hand-off') : null,
      ].filter(Boolean).join(' · '), el('span', { class: 'fold', 'aria-hidden': 'true' }))
      fill($('alerts-list'), ...all.slice(0, MAX_ALERTS).map((v) => el('li', {},
        el('button', { type: 'button', class: `alert ${v.stage === 'needs-human' ? 'human' : ''}`, 'data-job': v.id },
          el('span', { text: plain(v) }),
          v.hint.length ? el('span', { class: 'do', text: v.hint[0] }) : null))),
      all.length > MAX_ALERTS ? el('li', { class: 'more', text: `+${all.length - MAX_ALERTS} more in Items` }) : null)
    }

    // Fold the tiles away under their heading, or bring them back. The heading
    // goes on saying how many jobs wait, and for what, either way.
    function fold(away) {
      folded = away
      $('alerts-list').hidden = away
      $('alerts-head').setAttribute('aria-expanded', String(!away))
      $('alerts-head').title = away ? 'Show what each is waiting for' : 'Hide the list; this heading stays'
    }

    // ---- Title plate ---------------------------------------------------------

    function coins(view) {
      const slots = Math.min(view.roundLimit, MAX_COINS)
      const out = []
      for (let n = 1; n <= slots; n++) {
        const state = n < view.round || (n === view.round && !view.live) ? 'used' : n === view.round ? 'used now' : ''
        out.push(el('span', { class: `coin ${state}` }))
      }
      return out
    }

    function plate(view, snapshot) {
      const node = $('plate')
      const shown = view
        ? [view.id, view.title, view.stage, view.round, view.roundLimit, view.cost, view.tokens, view.status, view.risk, view.live, waiting(view), view.repo, view.hint]
        : [snapshot.jobs.length, snapshot.running, snapshot.cost, snapshot.tokens, snapshot.status, snapshot.hidden]
      if (!changed(node, shown)) return
      node.classList.toggle('human', Boolean(view && view.stage === 'needs-human'))
      $('plate-row').hidden = !view
      // What the board's card would tell you to do, for a job that waits on a person.
      fill($('plate-hint'), ...(view ? view.hint : []).map((line) => el('div', { text: line })))
      if (!view) {
        const n = snapshot.jobs.length
        fill($('plate-kicker'), 'Opal Works')
        $('plate-title').textContent = n ? `${n} job${n === 1 ? '' : 's'} on the factory floor` : 'No jobs on the factory floor'
        $('plate-sub').textContent = `${snapshot.running} running · ${OW.data.spend(snapshot.cost, snapshot.tokens, snapshot.status)} API-equivalent`
          + (snapshot.hidden ? ` · ${snapshot.hidden} finished over ${snapshot.hideDays}d ago, hidden` : '')
        return
      }
      fill($('plate-kicker'), `${view.num} · ${view.slug}`,
        repoTag(view))
      $('plate-title').textContent = view.title
      // "003 needs a human: review rounds exhausted": the cause in plain words, first.
      $('plate-sub').textContent = view.stage === 'needs-human' ? plain(view) : [where(view), waiting(view)].filter(Boolean).join(' · ')
      const left = Math.max(0, view.roundLimit - view.round)
      fill($('plate-coins'), ...coins(view))
      $('plate-coins').setAttribute('aria-label', `round ${view.round} of ${view.roundLimit}`)
      fill($('plate-lives'), el('span', { class: 'times', 'aria-hidden': 'true', text: '×' }), String(left),
        el('span', { class: 'sr', text: ` round${left === 1 ? '' : 's'} left` }))
      $('plate-lives').title = `${left} round${left === 1 ? '' : 's'} left`
      $('plate-cost').textContent = OW.data.spend(view.cost, view.tokens, view.status)
      $('plate-risk').textContent = view.risk ? `${view.risk} risk` : ''
      $('plate-risk').className = `risk ${view.risk ? `risk-${view.risk}` : ''}`
    }

    // ---- Items: every job, as a list -----------------------------------------

    function row(view) {
      const r = view.verdicts
      return el('tr', { 'data-job': view.id, class: view.stage === 'needs-human' ? 'human' : null },
        el('td', { class: 'num', text: view.num }),
        el('td', { class: 'title' },
          el('button', { type: 'button', class: 'open', 'data-job': view.id, text: view.title })),
        el('td', {}, view.known ? `${view.districtName} · ${view.stage}` : el('span', { class: 'bad', text: `unknown stage "${view.stage}"` }),
          waiting(view) ? el('span', { class: `flag ${view.stage === 'needs-human' ? '' : 'wait'}`, text: ` ${waiting(view)}` }) : null),
        el('td', { class: 'num', text: view.round ? `${view.round}/${view.roundLimit}` : '—' }),
        el('td', {}, view.round && r ? roundRow(view, r) : '—'),
        el('td', { class: 'num', text: OW.data.spend(view.cost, view.tokens, view.status) }))
    }

    function items(snapshot) {
      lastSnapshot = snapshot
      const body = $('items-rows')
      // Every job, or the jobs in the district whose name was clicked.
      const jobs = trayOf ? snapshot.jobs.filter((v) => v.district === trayOf.id) : snapshot.jobs
      const shown = jobs.map((v) => [v.id, v.title, v.stage, v.round, v.roundLimit, v.cost, v.tokens, v.status, v.verdicts, waiting(v)])
      $('items-toggle').textContent = `Items · ${snapshot.jobs.length}`
      if (!changed(body, [shown, snapshot.hidden, snapshot.hideDays, trayOf])) return
      const focus = document.activeElement && body.contains(document.activeElement) ? document.activeElement.dataset.job : null
      $('items-title').textContent = trayOf ? `${trayOf.name} · ${jobs.length} of ${snapshot.jobs.length}` : 'Items'
      $('items-all').hidden = !trayOf
      // Newest first, as in a column of the board.
      fill(body, ...[...jobs].reverse().map(row))
      $('items-note').textContent = trayOf && !jobs.length ? `No jobs in the ${trayOf.name} right now.`
        : !trayOf && snapshot.hidden ? `${snapshot.hidden} finished over ${snapshot.hideDays}d ago, hidden`
        : snapshot.jobs.length ? '' : 'No jobs yet.'
      if (focus) {
        const again = [...body.querySelectorAll('button.open')].find((b) => b.dataset.job === focus)
        if (again) again.focus()
      }
    }

    // Open or close the list. `district` ({ id, name }) narrows it to the jobs there; without one it is every job.
    function tray(open, { focus = false, district = null } = {}) {
      trayOpen = open
      trayOf = open ? district : null
      $('items').hidden = !open
      $('items-toggle').setAttribute('aria-expanded', String(open))
      if (lastSnapshot) items(lastSnapshot)
      if (open && focus) (trayOf ? $('items-all') : $('items-close')).focus()
    }

    // ---- The job panel -------------------------------------------------------

    // Show a job's panel, or hide it (view null). `focus` moves the keyboard in
    // when the panel has just been opened.
    function panel(view, nowMs, { focus = false } = {}) {
      const node = $('panel')
      if (!view) {
        panelFor = null
        node.hidden = true
        delete node.dataset.shown
        return
      }
      node.hidden = false
      const opened = panelFor !== view.id
      panelFor = view.id
      const time = OW.data.elapsed(view, nowMs)
      const rounds = view.rounds || (view.round && view.verdicts ? [view.verdicts] : [])
      if (changed(node, [view.id, view.title, view.stage, view.round, view.roundLimit, view.cost, view.tokens, view.status, view.runtime, view.risk, rounds, time,
        view.links, view.hint, waiting(view), view.repo, view.reopen, view.kind, view.filesCount])) {
        node.classList.toggle('human', view.stage === 'needs-human')
        fill($('panel-num'), `${view.num} · ${view.slug}`,
          repoTag(view))
        $('panel-title').textContent = view.title
        fill($('panel-where'), `${where(view)} · ${view.stage}`,
          waiting(view) ? el('span', { class: `flag ${view.stage === 'needs-human' ? '' : 'wait'}`, text: waiting(view) }) : null)
        fill($('panel-rounds'), ...rounds.map((r) => roundRow(view, r)),
          view.rounds === null && view.round > 1 ? el('div', { class: 'note', text: 'Earlier rounds are on the board.' }) : null)
        fill($('panel-meta'), ...[
          view.risk ? el('span', { class: `risk-${view.risk}`, text: `${view.risk} risk` }) : null,
          view.kind !== 'code' ? el('span', { text: view.kind === 'both' ? 'code + files' : 'files' }) : null,
          view.filesCount !== null ? el('span', { text: `${view.filesCount} file${view.filesCount === 1 ? '' : 's'}` }) : null,
          view.reopen ? el('span', { text: view.reopen }) : null,
          el('span', { text: OW.data.spend(view.cost, view.tokens, view.status) }),
          time ? el('span', { text: time }) : null,
          el('span', { text: view.runtime }),
        ])
        fill($('panel-links'), ...links(view))
        fill($('panel-hint'), ...view.hint.map((line) => el('div', { text: line })))
        $('panel-hint').hidden = !view.hint.length
        // The demo's jobs are scripted; the board has never heard of them.
        $('panel-board').hidden = demo
        $('panel-board').href = `dashboard.html#job=${encodeURIComponent(view.id)}`
        $('panel-demo').hidden = !demo
      }
      if (opened && focus) $('panel-title').focus()
    }

    // ---- The camera and the sound switches ------------------------------------------

    // Which camera is on; for Follow, whom it is with (a job's number, or null when there is nobody to follow).
    function showCamera(mode, following) {
      camera = mode
      for (const m of CAMERAS) $(`camera-${m}`).setAttribute('aria-pressed', String(m === mode))
      $('camera-mode').textContent = mode === 'tour' ? 'following the action'
        : mode === 'follow' ? (following ? `following ${following}` : 'nobody to follow yet') : 'overview'
      for (const input of $('set-camera').querySelectorAll('input')) input.checked = input.value === mode
    }

    // state: what audio.js says of itself. Sound that is on but not yet heard needs a click or a key first.
    function showSound(state) {
      soundOn = state.enabled
      const b = $('sound-toggle')
      b.disabled = !state.available
      b.setAttribute('aria-pressed', String(state.enabled))
      // One name, and a pressed state: "Sound, on". Not a label that changes under a screen reader.
      b.textContent = state.available ? 'Sound' : 'No sound'
      b.title = !state.available ? 'This browser can\u2019t make the sounds'
        : state.enabled && !state.running ? 'Sound is on, and starts at your first click or key (S)'
        : state.enabled ? 'Sound is on (S)' : 'Sound is off until you turn it on (S)'
      $('set-sound').checked = state.enabled
      $('set-sound').disabled = !state.available
      $('set-hum').disabled = !state.available || !state.enabled
    }

    // The other choices in the Menu. `system` is the system's own "reduce motion" setting.
    function showSettings({ hum, motion, system, quality, drawing }) {
      $('set-hum').checked = hum
      $('set-motion').checked = motion === 'less' || system
      $('set-motion').disabled = system
      $('set-motion-note').textContent = system ? 'On, because your system asks for reduced motion.'
        : 'No shake, no bursts, and a camera that cuts instead of travelling.'
      for (const input of $('set-quality').querySelectorAll('input')) input.checked = input.value === quality
      chosen = quality
      if (drawing) showQuality(drawing)
    }

    // What the page is drawing at right now: quality.js's own account of it.
    function showQuality(q) {
      const text = q.mode !== chosen ? 'Everything is drawn while the demo is held still (?freeze).'
        : q.mode === 'auto' ? `Auto gives up particles, then glow, then resolution to keep ${q.target} frames a second. Now: ${q.name}.`
        : q.mode === 'low' ? 'Always the plain version: few particles and no glow.' : 'Always everything, whatever the frame rate.'
      if ($('set-quality-note').textContent !== text) $('set-quality-note').textContent = text
    }

    // ---- The ticker, and the voice ----------------------------------------------------

    function showTicker(lines) {
      const node = $('ticker')
      if (!changed(node, lines)) return
      fill(node, ...lines.map((l) => el('li', { class: l.urgent ? 'human' : null },
        l.at ? el('span', { class: 'at', text: l.at }) : null, l.text)))
    }

    // One sentence for a screen reader. The announcer (news.js) decides when.
    function say(text) { $('live').textContent = text }

    // ---- The Menu -----------------------------------------------------------------------

    function menu(open, { focus = false, from = null } = {}) {
      if (open && !menuOpen) menuOpener = from || document.activeElement
      menuOpen = open
      $('menu').hidden = !open
      $('menu-toggle').setAttribute('aria-expanded', String(open))
      if (open && focus) $('menu-title').focus()
      if (!open && menuOpener) { if (menuOpener.isConnected && menuOpener.offsetParent !== null) menuOpener.focus(); menuOpener = null }
    }

    // ---- Wiring ----------------------------------------------------------------

    $('demo-tag').hidden = !demo
    fold(folded)
    $('alerts-head').addEventListener('click', () => { fold(!folded); onSetting('alerts', folded ? 'collapsed' : 'open') })
    fill($('menu-legend'), ...legendRows().map(([what, name, means]) => el('li', {}, legendMark(what), el('span', {}, el('b', { text: name }), `: ${means}`))))
    for (const m of CAMERAS) $(`camera-${m}`).addEventListener('click', () => onCamera(m))
    $('sound-toggle').addEventListener('click', () => onSound(!soundOn))
    $('menu-toggle').addEventListener('click', () => menu(!menuOpen, { focus: true, from: $('menu-toggle') }))
    $('menu-close').addEventListener('click', () => menu(false))
    $('set-sound').addEventListener('change', (e) => onSound(e.target.checked))
    $('set-hum').addEventListener('change', (e) => onSetting('hum', e.target.checked))
    $('set-motion').addEventListener('change', (e) => onSetting('motion', e.target.checked ? 'less' : 'auto'))
    $('set-camera').addEventListener('change', (e) => onCamera(e.target.value))
    $('set-quality').addEventListener('change', (e) => onSetting('quality', e.target.value))
    $('alerts-list').addEventListener('click', (e) => {
      const b = e.target.closest('button.alert')
      if (b) onOpen(b.dataset.job, b)
    })
    $('alerts-list').addEventListener('mouseover', (e) => { const b = e.target.closest('button.alert'); onHover(b ? b.dataset.job : null) })
    $('alerts-list').addEventListener('mouseleave', () => onHover(null))
    $('alerts-list').addEventListener('focusin', (e) => onHover(e.target.dataset.job || null))
    $('alerts-list').addEventListener('focusout', () => onHover(null))
    $('items-toggle').addEventListener('click', () => tray(!trayOpen, { focus: true }))
    $('items-close').addEventListener('click', () => { tray(false); $('items-toggle').focus() })
    $('items-all').addEventListener('click', () => { tray(true); $('items-close').focus() })
    $('panel-close').addEventListener('click', () => onClose())
    $('items-rows').addEventListener('click', (e) => {
      const tr = e.target.closest('tr[data-job]')
      if (tr) onOpen(tr.dataset.job, e.target.closest('button.open') || tr.querySelector('button.open'))
    })
    $('items-rows').addEventListener('mouseover', (e) => {
      const tr = e.target.closest('tr[data-job]')
      onHover(tr ? tr.dataset.job : null)
    })
    $('items-rows').addEventListener('mouseleave', () => onHover(null))
    $('items-rows').addEventListener('focusin', (e) => onHover(e.target.dataset.job || null))
    $('items-rows').addEventListener('focusout', () => onHover(null))
    document.addEventListener('keydown', (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || typing(e.target)) return
      const key = e.key.length === 1 ? e.key.toLowerCase() : e.key
      // M: the map, the overview. F: follow the job in focus. T: the Tour camera.
      if (key === 'm') return onCamera('overview')
      if (key === 'f') return onCamera(camera === 'follow' ? 'overview' : 'follow')
      if (key === 't') return onCamera(camera === 'tour' ? 'overview' : 'tour')
      if (key === 's') return onSound(!soundOn)
      if (key === 'i') return tray(!trayOpen, { focus: true })
      if (key === '?') return menu(!menuOpen, { focus: true })
      // + and -: the camera by hand, closer and further. The arrows move its view, except where they are
      // already someone's: a group of radios, and the parts of the HUD that scroll.
      if (free && (key === '+' || key === '=' || key === '-')) { e.preventDefault(); return onZoom(key === '-' ? -1 : 1) }
      const step = key === 'ArrowLeft' ? [-1, 0] : key === 'ArrowRight' ? [1, 0] : key === 'ArrowUp' ? [0, -1] : key === 'ArrowDown' ? [0, 1] : null
      if (free && step && e.target.type !== 'radio' && !(e.target.closest && e.target.closest('#menu, #items, #panel, #alerts'))) { e.preventDefault(); return onPan(step[0], step[1]) }
      if (key !== 'Escape') return
      // Close what is open, one thing at a time; with nothing open, back to the map: the whole island.
      if (panelFor) onClose()
      else if (menuOpen) menu(false)
      else if (trayOpen) { tray(false); $('items-toggle').focus() }
      else if (camera !== 'overview' || held()) onCamera('overview')
    })

    return {
      status, banner, outage, alerts, plate, items, tray, panel, menu, say,
      camera: showCamera, sound: showSound, settings: showSettings, quality: showQuality, ticker: showTicker,
      get trayOpen() { return trayOpen },
      get menuOpen() { return menuOpen },
    }
  }

  OW.hud = { create }
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
