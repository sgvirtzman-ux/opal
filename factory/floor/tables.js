/* Opal Works: the plain tables every layer reads.

   The block between the two markers is strict JSON, so tests/test_floor.py can
   parse it and hold it against factory/bin/job, factory/config.json and the
   board (factory/dashboard.html). Keep it JSON: double quotes, no comments, no
   trailing commas.

   `alarm`, `power` and `tour` are the timing of what happens when a job needs
   a human, when the factory can't be read, and where the Tour camera looks.
   alarm.js turns them into motion; the tests hold them to the limits that
   matter (nothing flashes more than three times a second, no full-screen light
   changes by more than a tenth in a frame).

   `free` is the camera a viewer moves by hand: how close it goes (`maxZoom`,
   against the overview's 1), how fast the wheel and a trackpad pinch zoom (per
   px of wheel; a wheel that counts in lines has `wheelLinePx` to a line), what
   one press of `+` multiplies the zoom by, how far an arrow key moves the view
   and how far a press must move before it is a drag (both in screen px), and
   how soon a second tap must follow the first to focus.

   `sound` is every sound the page can make, as notes: audio.js only plays what
   is written here, so the tests can hold the siren to six seconds and the rest
   to a quiet level without a speaker. `quality` is what the page gives up, and
   in which order, when the frame rate drops. `hud` is how often the page
   speaks and how long the kiosk waits before it hides the pointer.

   Layout is in map units: u runs across the screen in tile widths, v down it in
   tile heights. state.js turns them into isometric tile coordinates. A station's
   `area`, a bay's `slots` and a crew member's `at` are fractions of the
   district's rectangle; a crew `post` is in tiles from the product it works on,
   and a lens station's `stands` are in map units from its turntable.

   A district's name is written under its front corner, or `captionAt` of the
   way along its front edge where the corner is crowded.

   A station with `bays` keeps one bay per concurrent job. A job past the last
   bay stands on the `rack`, small, until a bay comes free. A rack is an area
   like any other, but outside the district's rectangle (so past 1): one row
   on the open ground along its front edge, where it is in nothing's way. */
(function (OW) {
  OW.tables = /* tables:begin */ {
    "stages": [
      { "stage": "intake", "stand": 0.4, "column": "Intake", "district": "receiving", "live": true, "area": [0.16, 0.46, 0.6, 0.3] },
      { "stage": "needs-info", "stand": 0.5, "column": "Intake", "district": "receiving", "area": [0.1, 0.1, 0.44, 0.2] },
      { "stage": "parked", "column": "Needs human", "district": "receiving", "area": [0.56, 0.18, 0.42, 0.22] },
      { "stage": "spec", "stand": 0.5, "column": "Spec", "district": "blueprint", "live": true, "area": [0.2, 0.34, 0.6, 0.42] },
      { "stage": "needs-decision", "column": "Needs human", "district": "blueprint", "area": [0.08, 0.1, 0.38, 0.2] },
      { "stage": "build", "stand": 0.45, "column": "Build", "district": "forge", "live": true, "bays": true, "spacing": 3.2, "area": [0.1, 0.3, 0.84, 0.6],
        "rack": [0.142, 1.0625, 0.4, 0.175] },
      { "stage": "gate", "stand": 0.12, "column": "Build", "district": "gate", "live": true, "area": [0.2, 0.2, 0.6, 0.6] },
      { "stage": "review", "stand": 0.16, "column": "Review", "district": "lens", "live": true, "bays": true, "spacing": 5.6, "area": [0.08, 0.08, 0.84, 0.84],
        "slots": [[0.192, 0.792], [0.742, 0.792], [0.742, 0.242]], "rack": [0.033, 1.042, 0.783, 0.117] },
      { "stage": "approve", "stand": 0.25, "column": "Approve", "district": "tower", "live": true, "area": [0.14, 0.42, 0.56, 0.5] },
      { "stage": "merging", "stand": 0.12, "column": "Approve", "district": "mainline", "live": true, "area": [0.12, 0.2, 0.7, 0.55] },
      { "stage": "needs-human", "stand": 0.06, "column": "Needs human", "district": "alarm", "area": [0.26, 0.34, 0.56, 0.52] },
      { "stage": "handoff", "stand": 0.1, "column": "Needs human", "district": "handoff", "area": [0.22, 0.28, 0.6, 0.6] },
      { "stage": "merged", "column": "Done", "district": "done", "done": true, "area": [0.12, 0.12, 0.56, 0.8] },
      { "stage": "delivered", "column": "Done", "district": "done", "done": true, "area": [0.74, 0.3, 0.22, 0.62] },
      { "stage": "rejected", "column": "Done", "district": "scrap", "done": true, "area": [0.2, 0.2, 0.6, 0.6] }
    ],
    "unknown": { "district": "unknown", "area": [0.1, 0.1, 0.8, 0.8] },

    "transitions": {
      "intake": ["needs-info", "rejected", "spec", "parked"],
      "needs-info": ["intake", "rejected"],
      "spec": ["build", "needs-decision", "parked"],
      "needs-decision": ["build", "spec", "rejected"],
      "build": ["gate", "needs-human", "parked"],
      "gate": ["review", "build", "needs-human", "parked"],
      "review": ["approve", "build", "needs-human", "parked"],
      "approve": ["merging", "needs-human", "parked"],
      "merging": ["needs-human", "handoff", "parked"],
      "needs-human": ["build", "rejected"],
      "handoff": ["build", "rejected", "delivered"],
      "parked": ["intake", "spec", "build", "gate", "review", "approve", "merging", "rejected"]
    },
    "terminal": ["merged", "rejected", "delivered"],

    "reviewers": [
      { "name": "code", "short": "code", "prop": "magnifier", "motion": "read" },
      { "name": "ux", "short": "ux", "prop": "figure", "motion": "watch" },
      { "name": "ui", "short": "ui", "prop": "calipers", "motion": "measure" },
      { "name": "security", "short": "sec", "prop": "keys", "motion": "rattle" },
      { "name": "silent-failures", "short": "shh", "prop": "stethoscope", "motion": "listen" },
      { "name": "db", "short": "db", "prop": "clipboard", "motion": "weigh" }
    ],

    "crew": {
      "roles": [
        { "role": "intake", "stage": "intake", "tier": "fable", "prop": "magnifier", "motion": "inspect", "post": [0.25, 1.3] },
        { "role": "spec-writer", "stage": "spec", "tier": "opus", "prop": "pencil", "motion": "draw", "post": [-0.15, 1.35] },
        { "role": "builder", "stage": "build", "tier": "opus", "prop": "hammer", "motion": "hammer", "post": [0.2, 1.35] },
        { "role": "approver", "stage": "approve", "tier": "opus", "prop": "stamp", "motion": "hover", "post": [1.35, 0.3] }
      ],
      "tiers": { "fable": 3, "opus": 2, "sonnet": 1, "haiku": 0 },
      "ring": { "post": 0.56, "stands": [[-1.25, -0.85], [-1.9, 0.1], [-1.3, 1.05], [1.25, -0.85], [1.9, 0.1], [1.3, 1.05]] },
      "offDuty": [
        { "role": "intake", "district": "receiving", "idleStage": "intake", "at": [0.86, 0.62], "pose": "doze" },
        { "role": "spec-writer", "district": "blueprint", "idleStage": "spec", "at": [0.78, 0.8], "pose": "doze" },
        { "role": "builder", "district": "forge", "idleStage": "build", "perFreeBay": true, "at": [[0.78, 0.12], [0.96, 0.2], [0.84, 0.34]], "pose": "break" }
      ],
      "people": [
        { "who": "author", "district": "receiving", "when": "needs-info", "at": [0.3, 0.02] },
        { "who": "driver", "district": "receiving", "when": "reopen", "at": [0.5, 1.22] },
        { "who": "courier", "district": "handoff", "when": "handoff", "at": [0.86, 0.5] }
      ],
      "max": 48
    },

    "facets": ["intake", "spec", "build", "gate", "review", "approve", "merging"],

    "repoColors": ["#6c9eff", "#ff79c6", "#f1fa8c", "#2dd4bf", "#a3e635", "#a78bfa", "#7dd3fc", "#fda4af"],

    "districts": [
      { "id": "receiving", "name": "Receiving Dock", "hue": "cyan", "at": [-12.6, 8.4], "size": [8, 6], "lift": 0.5, "walls": "xy", "wallHeight": 2.6, "hatch": ["x", 0.74] },
      { "id": "blueprint", "name": "Drafting Table", "hue": "blue", "at": [-4.2, 6.2], "size": [6, 6], "lift": 1, "walls": "xy", "wallHeight": 1.9, "hatch": ["x", 0.72] },
      { "id": "forge", "name": "Product Forge", "captionAt": 0.65, "hue": "purple", "at": [5.8, 7.9], "size": [12, 8], "lift": 0.5, "walls": "xy", "wallHeight": 3, "hatch": ["x", 0.8] },
      { "id": "gate", "name": "Control Gate", "hue": "blue", "at": [14.3, 12.6], "size": [4, 3.5], "lift": 0.5, "walls": "", "hatch": ["floor", 0.5, 0.5] },
      { "id": "lens", "name": "Inspection Station", "captionAt": 0.84, "hue": "blue", "at": [10.2, 21], "size": [12, 12], "lift": 0.5, "walls": "xy", "wallHeight": 2.1, "hatch": ["x", 0.4] },
      { "id": "tower", "name": "Control Tower", "hue": "purple", "at": [12.6, 30.9], "size": [6, 5], "lift": 0.5, "walls": "", "hatch": ["floor", 0.84, 0.5] },
      { "id": "mainline", "name": "Main Line", "hue": "blue", "at": [4.2, 32], "size": [8, 4], "lift": 0.5, "walls": "", "hatch": ["floor", 0.9, 0.2] },
      { "id": "done", "name": "Done Shelf", "hue": "purple", "at": [-5, 30], "size": [8, 5], "lift": 0.5, "walls": "x", "wallHeight": 2.3, "hatch": ["x", 0.9] },
      { "id": "handoff", "name": "Hand-off Pad", "hue": "amber", "at": [-13.2, 28.4], "size": [5, 5], "lift": 0.5, "walls": "", "hatch": ["floor", 0.8, 0.2] },
      { "id": "alarm", "name": "Alarm Bay", "hue": "magenta", "at": [-5.5, 19.2], "size": [9, 6], "lift": 0.5, "walls": "xy", "wallHeight": 2.2, "hatch": ["x", 0.8], "litOnly": true },
      { "id": "scrap", "name": "Scrap Heap", "hue": "faint", "at": [-14.8, 18.2], "size": [4, 4], "lift": 0.25, "walls": "", "hatch": ["floor", 0.5, 0.5] },
      { "id": "unknown", "name": "Unknown stage", "hue": "magenta", "at": [1.2, 23.6], "size": [4, 3], "lift": 0.5, "walls": "", "hatch": ["floor", 0.5, 0.5], "litOnly": true, "onlyWhenUsed": true }
    ],
    "harbor": {
      "name": "Harbor",
      "bay": [[-10.5, 41], [-9.7, 36.6], [-7.6, 35.7], [-3, 35.3], [2, 35.3], [6.6, 35.5], [9.4, 36.1], [10.7, 37.4], [11.2, 41]],
      "caption": [3.2, 36.9],
      "docks": [[-0.6, 35.75], [1.9, 35.8], [4.4, 35.9], [6.9, 36.1]],
      "exit": [3.5, 40.6]
    },
    "island": { "at": [-1, 20.2], "radius": [18.4, 18.6], "power": 2.6, "depth": 1.6 },

    "joints": {
      "tube": [-17.5, 10.7, 0.9],
      "hub": [0.5, 15.5, 0],
      "dock": [-0.6, 34.6, 0],
      "quay": [-9.2, 34.3, 0],
      "rail-0": [9.6, 17.6, 0],
      "rail-0u": [9.6, 17.6, 3.1],
      "rail-1": [7.7, 16.5, 3.1],
      "rail-2": [6, 13.8, 3.3],
      "rail-3u": [5.45, 10.95, 3.1],
      "rail-3": [5.45, 10.95, 0]
    },
    "edges": [
      ["tube", "intake", "tube"],
      ["intake", "spec", "belt"],
      ["spec", "build", "belt"],
      ["build", "gate", "belt"],
      ["gate", "review", "belt"],
      ["review", "approve", "belt"],
      ["approve", "merging", "belt"],
      ["merging", "dock", "belt"],
      ["dock", "merged", "belt"],
      ["dock", "delivered", "belt"],
      ["dock", "quay", "belt"],
      ["quay", "handoff", "belt"],
      ["intake", "needs-info", "belt"],
      ["intake", "parked", "belt"],
      ["spec", "needs-decision", "belt"],
      ["hub", "needs-human", "rescue"],
      ["hub", "build", "rescue"],
      ["hub", "review", "rescue"],
      ["hub", "merging", "rescue"],
      ["intake", "rejected", "chute"],
      ["needs-info", "rejected", "chute"],
      ["needs-decision", "rejected", "chute"],
      ["needs-human", "rejected", "chute"],
      ["handoff", "rejected", "chute"],
      ["parked", "rejected", "chute"],
      ["review", "rail-0", "rail"],
      ["rail-0", "rail-0u", "rail"],
      ["rail-0u", "rail-1", "rail"],
      ["rail-1", "rail-2", "rail"],
      ["rail-2", "rail-3u", "rail"],
      ["rail-3u", "rail-3", "rail"],
      ["rail-3", "build", "rail"]
    ],
    "routes": {
      "review>build": ["review", "rail-0", "rail-0u", "rail-1", "rail-2", "rail-3u", "rail-3", "build"],
      "gate>needs-human": ["gate", "build", "hub", "needs-human"],
      "approve>needs-human": ["approve", "merging", "hub", "needs-human"]
    },

    "product": { "spacing": 2.3, "compactScale": 0.55, "rackScale": 0.55, "rackSpacing": 1.5, "rackPlain": 0.47, "slowRisk": "high", "slowBy": 1.35 },

    "timing": {
      "pollMs": 2000,
      "maxActive": 2,
      "maxHops": 3,
      "maxAgeMs": 10000,
      "tilesPerSecond": 4.5,
      "minTransitMs": 1500,
      "maxTransitMs": 5000,
      "catchUpSpeed": 2,
      "settleMs": 450,
      "fadeMs": 500,
      "pulseMs": 1600,
      "lightMs": 900,
      "walkTilesPerSecond": 2.8,
      "crewFadeMs": 320,
      "saluteMs": 700,
      "sealMs": 650,
      "sweepMs": 1100,
      "bounceMs": 900,
      "stampMs": 900,
      "letterMs": 1800,
      "coinMs": 900,
      "counterMs": 30000,
      "circleMs": 3000,
      "craneMs": 1600,
      "boatMs": 5200,
      "maxParticles": 320,
      "maxEffects": 48,
      "flashHz": 2
    },

    "alarm": {
      "accidentMs": 2000,
      "sirenDelayMs": 1500,
      "sirenMs": 6000,
      "sirenRampMs": 900,
      "sirenFadeMs": 1500,
      "rescueDelayMs": 2000,
      "rescueMinMs": 2500,
      "rescueMaxMs": 4500,
      "shakePx": 8,
      "shakeMs": 400,
      "ambientShift": 0.25,
      "ambientRampMs": 900,
      "calmMs": 3000,
      "coneRevMs": 4500,
      "coneWidth": 0.62,
      "coneAlpha": 0.2,
      "sirenBeaconHz": 1,
      "settledPulseMs": 1400,
      "settledGapMs": 1800,
      "maxPulses": 5,
      "keyBlinkHz": 1,
      "operatorMs": 1500,
      "slowestFrameMs": 34,
      "causes": [
        { "kind": "builder-blocked", "accident": "vault", "icon": "lock", "sign": "locked", "keySign": "key needed" },
        { "kind": "gate-failed", "accident": "short", "icon": "zap", "sign": "short circuit" },
        { "kind": "rounds-exhausted", "accident": "jam", "icon": "gear", "sign": "jammed" },
        { "kind": "approver", "accident": "fork", "icon": "fork", "sign": "your call" },
        { "kind": "merge-failed", "accident": "crash", "icon": "crash", "sign": "collision" },
        { "kind": "unknown", "accident": "stall", "icon": "bang", "sign": "stopped" }
      ]
    },

    "power": { "floor": 0.15, "fadeMs": 1200, "recoverMs": 1500, "riseMs": 500, "veil": 0.5 },

    "tour": { "zoom": 1.55, "easeMs": 420, "shotMs": 5200, "lingerMs": 1200, "maxBakePixels": 9000000 },
    "free": { "maxZoom": 1.9, "wheelRate": 0.0015, "pinchRate": 0.01, "wheelLinePx": 16, "keyZoom": 1.2, "panPx": 80, "dragPx": 6, "doubleTapMs": 350 },

    "hud": { "announceGapMs": 3000, "announceMax": 6, "tickerLines": 3, "idleMs": 3000 },

    "quality": {
      "levels": [
        { "name": "full detail", "particles": 1, "glow": true, "scale": 1 },
        { "name": "fewer particles", "particles": 0.5, "glow": true, "scale": 1 },
        { "name": "fewest particles", "particles": 0.2, "glow": true, "scale": 1 },
        { "name": "no glow", "particles": 0.2, "glow": false, "scale": 1 },
        { "name": "three-quarter resolution", "particles": 0.2, "glow": false, "scale": 0.75 },
        { "name": "half resolution", "particles": 0.2, "glow": false, "scale": 0.5 }
      ],
      "low": 3,
      "targetFps": 60,
      "floorFps": 30,
      "downShare": 0.8,
      "upShare": 0.95,
      "downAfterMs": 3000,
      "upAfterMs": 30000,
      "upAfterMaxMs": 600000,
      "regretMs": 20000,
      "settleMs": 2000,
      "judgeSamples": 3,
      "worseShare": 0.95,
      "calibrateFrames": 30
    },

    "sound": {
      "master": 0.5,
      "maxVoices": 8,
      "minGapMs": 90,
      "shortSirenMs": 1800,
      "siren": { "wave": "triangle", "low": 466, "high": 622, "sweepHz": 0.5, "detune": 6, "gain": 0.07 },
      "hum": { "wave": "sawtooth", "freqs": [98, 147], "lowpass": 560, "wobbleHz": 0.2, "gain": 0.03 },
      "sounds": {
        "thunk": [
          { "wave": "sine", "freq": [150, 55], "ms": 150, "gain": 0.3 },
          { "noise": true, "lowpass": 900, "ms": 60, "gain": 0.1 }
        ],
        "stamp": [
          { "wave": "sine", "freq": [190, 70], "ms": 120, "gain": 0.32 },
          { "noise": true, "lowpass": 1800, "ms": 45, "gain": 0.14 }
        ],
        "seal": [
          { "wave": "triangle", "freq": [660, 620], "ms": 80, "gain": 0.12 },
          { "wave": "sine", "freq": 1320, "ms": 45, "gain": 0.05 }
        ],
        "chime": [
          { "wave": "sine", "freq": 783.99, "ms": 420, "gain": 0.16 },
          { "wave": "sine", "freq": 1174.66, "at": 110, "ms": 520, "gain": 0.14 }
        ],
        "buzz": [
          { "wave": "triangle", "freq": [104, 98], "ms": 320, "gain": 0.2 },
          { "wave": "sawtooth", "freq": 98, "ms": 320, "gain": 0.04 }
        ],
        "merge": [
          { "wave": "sine", "freq": 493.88, "ms": 480, "gain": 0.13 },
          { "wave": "sine", "freq": 739.99, "at": 120, "ms": 480, "gain": 0.13 },
          { "wave": "sine", "freq": 987.77, "at": 240, "ms": 640, "gain": 0.12 }
        ],
        "jingle": [
          { "wave": "triangle", "freq": 440, "ms": 170, "gain": 0.13 },
          { "wave": "triangle", "freq": 587.33, "at": 130, "ms": 170, "gain": 0.13 },
          { "wave": "triangle", "freq": 493.88, "at": 260, "ms": 230, "gain": 0.13 },
          { "wave": "triangle", "freq": 739.99, "at": 430, "ms": 170, "gain": 0.13 },
          { "wave": "triangle", "freq": 659.25, "at": 560, "ms": 170, "gain": 0.13 },
          { "wave": "triangle", "freq": 880, "at": 690, "ms": 640, "gain": 0.13 }
        ]
      }
    },

    "demo": {
      "startSeconds": 330,
      "minGapSeconds": 24,
      "liveShare": 2.6,
      "keepSeconds": 900,
      "maxExtras": 24,
      "maxConcurrency": 8,
      "config": {
        "concurrency": 3,
        "max_rounds": 3,
        "done_compact_days": 0.002,
        "done_hide_days": 0.006,
        "repos": { "calc-core": {}, "calc-web": {}, "calc-cli": {} },
        "review_routing": {
          "low": { "code": "sonnet" },
          "medium": { "code": "sonnet", "silent-failures": "sonnet" },
          "high": { "code": "opus", "silent-failures": "sonnet" }
        },
        "surface_reviewers": {
          "ui": { "ux": "sonnet", "ui": "sonnet" },
          "security": { "security": "opus" },
          "db": { "db": "opus" }
        },
        "deliverable_surfaces": { "files": ["db"], "both": ["db"] },
        "advisory_reviewers": ["silent-failures", "db"]
      },
      "scenarios": [
        {
          "name": "clean",
          "what": "a clean code job, intake to merged, in about 90 seconds",
          "job": { "risk": "low", "surfaces": [] },
          "titles": ["Demo: add a subtract function", "Demo: add a percent key", "Demo: add a clear button"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 20 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "gate-fail",
          "what": "the gate fails, the builder reworks it, the gate passes",
          "job": { "risk": "medium", "surfaces": [] },
          "titles": ["Demo: round results to two decimals", "Demo: handle very large numbers"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 22 },
            { "stage": "gate", "seconds": 6, "gate": "FAIL" },
            { "stage": "build", "seconds": 14 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "blocked",
          "what": "the builder is blocked and needs a key: a locked vault at the bench, feedback from a person, then the job is built",
          "job": { "risk": "medium", "surfaces": [] },
          "titles": ["Demo: show last month's totals", "Demo: report the busiest hour"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 18, "blocked": true },
            { "stage": "needs-human", "seconds": 26, "cause": "builder-blocked" },
            { "stage": "build", "seconds": 16 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "files",
          "what": "a files job: a canister, handed off, then delivered when a person has run it",
          "job": { "risk": "low", "surfaces": [], "deliverable": "files" },
          "titles": ["Demo: export last month's totals as CSV", "Demo: backfill the missing order dates"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 22 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 6 },
            { "stage": "handoff", "seconds": 30 },
            { "stage": "delivered", "seconds": 0 }
          ]
        },
        {
          "name": "needs-info",
          "what": "intake asks the author a question, the answer arrives, the job is accepted",
          "job": { "risk": "medium", "surfaces": [] },
          "titles": ["Demo: make the totals more useful", "Demo: improve the history page"],
          "steps": [
            { "stage": "intake", "seconds": 10, "decision": "NEEDS-INFO" },
            { "stage": "needs-info", "seconds": 26 },
            { "stage": "intake", "seconds": 8 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 22 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "escalated",
          "what": "the approver hands the call to a person, who merges the PR",
          "job": { "risk": "medium", "surfaces": [] },
          "titles": ["Demo: change how rounding works for money"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 20 },
            { "stage": "approve", "seconds": 8, "decision": "ESCALATE" },
            { "stage": "needs-human", "seconds": 30, "cause": "approver" },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "high-risk",
          "what": "a high-risk job with ui, security and db surfaces: all six lens stations staffed, two on trial",
          "job": { "risk": "high", "surfaces": ["ui", "security", "db"] },
          "titles": ["Demo: let people sign in and save results", "Demo: share a result by link"],
          "steps": [
            { "stage": "intake", "seconds": 12 },
            { "stage": "spec", "seconds": 14 },
            { "stage": "build", "seconds": 28 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 30 },
            { "stage": "approve", "seconds": 10 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "rejected",
          "what": "intake rejects the issue: onto the scrap heap",
          "job": { "risk": "low", "surfaces": [] },
          "titles": ["Demo: add a crypto miner", "Demo: rewrite everything in one go"],
          "steps": [
            { "stage": "intake", "seconds": 12, "decision": "REJECT" },
            { "stage": "rejected", "seconds": 0 }
          ]
        },
        {
          "name": "merge-failed",
          "what": "the merge hits a conflict: a collision at the loading dock, feedback from a person, then it merges",
          "job": { "risk": "medium", "surfaces": [] },
          "titles": ["Demo: speed up the history list", "Demo: cache the last ten results"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 20 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 8 },
            { "stage": "needs-human", "seconds": 26, "cause": "merge-failed" },
            { "stage": "build", "seconds": 12 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 14 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "changes",
          "what": "a blocking reviewer wants changes: the rework rail, then a second round that passes",
          "job": { "risk": "low", "surfaces": ["ui"] },
          "titles": ["Demo: show a history of results on the page", "Demo: add keyboard shortcuts"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18, "verdicts": { "code": "CHANGES" } },
            { "stage": "build", "seconds": 14 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 16 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "reopened",
          "what": "a reopened ticket: it arrives by the return truck, not the tube",
          "job": { "risk": "low", "surfaces": [], "reopen": true },
          "titles": ["Demo: the clear button leaves the last result", "Demo: percent of zero shows an error"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 20 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "git-handoff",
          "what": "git mode: no PR to merge, so the finished job waits on the calm hand-off pad until a person merges it",
          "job": { "risk": "low", "surfaces": [], "git": true },
          "titles": ["Demo: add a sign-change key", "Demo: add a backspace key"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 22 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 6 },
            { "stage": "handoff", "seconds": 28 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "both",
          "what": "code and files: a gem with a canister; the gem merges, the canister waits for a person",
          "job": { "risk": "medium", "surfaces": [], "deliverable": "both" },
          "titles": ["Demo: add a currency column and fill it in", "Demo: store results and migrate the old ones"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 20 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 8 },
            { "stage": "handoff", "seconds": 28 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "gate-exhausted",
          "what": "the gate fails on the last round: a short circuit at the arch, and the person rejects the job",
          "job": { "risk": "low", "surfaces": [] },
          "titles": ["Demo: support numbers in base seven", "Demo: accept roman numerals"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 18 },
            { "stage": "gate", "seconds": 6, "gate": "FAIL" },
            { "stage": "build", "seconds": 12 },
            { "stage": "gate", "seconds": 6, "gate": "FAIL" },
            { "stage": "build", "seconds": 12 },
            { "stage": "gate", "seconds": 6, "gate": "FAIL" },
            { "stage": "needs-human", "seconds": 26, "cause": "gate-failed" },
            { "stage": "rejected", "seconds": 0 }
          ]
        },
        {
          "name": "advisory-changes",
          "what": "a reviewer on trial wants changes: the job is not sent back",
          "job": { "risk": "medium", "surfaces": [] },
          "titles": ["Demo: explain a divide-by-zero in plain words", "Demo: remember the last result"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 20, "verdicts": { "silent-failures": "CHANGES" } },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "split",
          "what": "an issue that spans repos: the splitter peels off a parcel for each other repo",
          "job": { "risk": "medium", "surfaces": [], "splits": 2 },
          "titles": ["Demo: add a square root key everywhere", "Demo: one rounding rule for every app"],
          "steps": [
            { "stage": "intake", "seconds": 12 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 20 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "rounds-exhausted",
          "what": "three rounds of CHANGES: a jam at the Inspection Station, and a person merges the PR anyway",
          "job": { "risk": "low", "surfaces": [] },
          "titles": ["Demo: tidy up the rounding helpers", "Demo: rename the memory keys"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 16 },
            { "stage": "gate", "seconds": 5 },
            { "stage": "review", "seconds": 14, "verdicts": { "code": "CHANGES" } },
            { "stage": "build", "seconds": 10 },
            { "stage": "gate", "seconds": 5 },
            { "stage": "review", "seconds": 12, "verdicts": { "code": "CHANGES" } },
            { "stage": "build", "seconds": 10 },
            { "stage": "gate", "seconds": 5 },
            { "stage": "review", "seconds": 12, "verdicts": { "code": "CHANGES" } },
            { "stage": "needs-human", "seconds": 26, "cause": "rounds-exhausted" },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "unknown-stage",
          "what": "a stage this page has never heard of: the error plate and the banner",
          "job": { "risk": "low", "surfaces": [] },
          "titles": ["Demo: make the page readable on a phone"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 20 },
            { "stage": "teleporting", "seconds": 14, "unknown": true },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "rescoped",
          "what": "intake cuts the job down to size: a chamfer on the crystal",
          "job": { "risk": "low", "surfaces": ["ui"], "rescoped": true },
          "titles": ["Demo: redesign the whole calculator", "Demo: add themes, fonts and a dark mode"],
          "steps": [
            { "stage": "intake", "seconds": 12 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 24 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 20 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "spec-held",
          "what": "the spec lists a product decision: it waits at the Drafting Table for a person, is sent back once, then approved and built",
          "job": { "risk": "medium", "surfaces": [] },
          "titles": ["Demo: charge for saved results", "Demo: add a paid plan for teams"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "needs-decision", "seconds": 24 },
            { "stage": "spec", "seconds": 10 },
            { "stage": "needs-decision", "seconds": 20 },
            { "stage": "build", "seconds": 22 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        },
        {
          "name": "parked",
          "what": "the ticket loses its label mid-build: the job is parked at the Receiving Dock, then goes back to the bench where it left off",
          "job": { "risk": "low", "surfaces": [] },
          "titles": ["Demo: copy a result with one click", "Demo: show thousands separators"],
          "steps": [
            { "stage": "intake", "seconds": 10 },
            { "stage": "spec", "seconds": 12 },
            { "stage": "build", "seconds": 14 },
            { "stage": "parked", "seconds": 24, "reason": "label removed" },
            { "stage": "build", "seconds": 16 },
            { "stage": "gate", "seconds": 6 },
            { "stage": "review", "seconds": 18 },
            { "stage": "approve", "seconds": 8 },
            { "stage": "merging", "seconds": 10 },
            { "stage": "merged", "seconds": 0 }
          ]
        }
      ]
    }
  } /* tables:end */
})(globalThis.OpalWorks = globalThis.OpalWorks || {})
