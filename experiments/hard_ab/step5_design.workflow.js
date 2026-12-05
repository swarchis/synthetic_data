export const meta = {
  name: 'hard-ab-step5-design',
  description: 'hard_ab step 5 validity gate on one design, one round: spec review, structural check and survivor refutation, each with adversarial verification',
  phases: [
    { title: 'Review', detail: 'spec reviewers (areas a, b, c) and the structural checker' },
    { title: 'Verify', detail: '2 verifiers per finding or issue: spec reader and simulation' },
    { title: 'Refute', detail: '2 refuters per survivor cluster: directed and search' },
    { title: 'Reach', detail: '2 reachability verifiers per cluster that neither refuter distinguished' },
  ],
}

// args: {seed, arm, top, inputs, work, repo, clusters: [{cluster, kind, lines, survivors}],
//        areas?: ['a','b','c'], structural?: true, recheck?: true, max_verify?: n, cluster_ids?: [...]}
// Round 1: areas a, b, c, the structural check and every cluster. A round after fixes: areas [], recheck (one fresh
// reviewer on the changed text only; the diffs are in <work>/recheck/changes.diff, put there by step5_defects.py),
// the structural check, and every cluster of the rebuilt install.
// Role texts live in <inputs>/prompts/*.md (hashed in FROZEN.md before first use); this script only routes.
// Every agent runs at effort high on the session model (PREREG: Claude Opus 5.5 at effort high).
const A = args
const P = `${A.inputs}/prompts`

function header(role, label) {
  return `You are a hard_ab step 5 agent, role "${role}".
First read these two files completely, and follow them exactly: ${P}/common.md and ${P}/${role}.md.
Inputs folder (read-only): ${A.inputs}
Your work folder (create it; write only here): ${A.work}/${label}
Repository (read only scripts/diffcheck.py, scripts/diff_test.py and scripts/drivers.py there): ${A.repo}
Design: top module ${A.top}; RTL ${A.inputs}/${A.top}.v; spec ${A.inputs}/spec.md; diff.json ${A.inputs}/diff.json.
`
}

const FINDINGS = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          kind: { type: 'string', enum: ['wrong', 'ambiguous', 'missing'] },
          section: { type: 'string' },
          spec_quote: { type: 'string' },
          rtl_lines: { type: 'string' },
          explanation: { type: 'string' },
          scenario: { type: 'string' },
          suggested_fix: { type: 'string' },
        },
        required: ['kind', 'section', 'spec_quote', 'rtl_lines', 'explanation', 'scenario', 'suggested_fix'],
      },
    },
  },
  required: ['findings'],
}

const ISSUES = {
  type: 'object',
  properties: {
    issues: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          check: { type: 'integer', enum: [1, 2, 3] },
          where: { type: 'string' },
          spec_text: { type: 'string' },
          explanation: { type: 'string' },
          evidence: { type: 'string' },
          suggested_fix: { type: 'string' },
        },
        required: ['check', 'where', 'spec_text', 'explanation', 'evidence', 'suggested_fix'],
      },
    },
  },
  required: ['issues'],
}

const VERDICT = {
  type: 'object',
  properties: {
    refuted: { type: 'boolean' },
    reason: { type: 'string' },
    evidence: { type: 'string' },
  },
  required: ['refuted', 'reason', 'evidence'],
}

const REFUTE = {
  type: 'object',
  properties: {
    distinguished: { type: 'boolean' },
    survivor: { type: 'string', description: 'the survivor id that differed, or empty' },
    command: { type: 'string' },
    stimulus_path: { type: 'string', description: 'path of the diff.json or harness in your work folder' },
    mismatch: { type: 'string' },
    legality: { type: 'string', description: 'the spec rules on the inputs you drove, and how the stimulus obeys each' },
    tried: { type: 'string' },
    reasoning: { type: 'string' },
  },
  required: ['distinguished', 'survivor', 'command', 'stimulus_path', 'mismatch', 'legality', 'tried', 'reasoning'],
}

const REACH = {
  type: 'object',
  properties: {
    unreachable: { type: 'boolean' },
    per_survivor: {
      type: 'array',
      items: {
        type: 'object',
        properties: { id: { type: 'string' }, unreachable: { type: 'boolean' }, reason: { type: 'string' } },
        required: ['id', 'unreachable', 'reason'],
      },
    },
    evidence: { type: 'string' },
  },
  required: ['unreachable', 'per_survivor', 'evidence'],
}

const OPT = { effort: 'high' }
const AREAS = A.areas || ['a', 'b', 'c']
const LENSES = ['verify_reader', 'verify_sim']

const sources = AREAS.map(x => ({ key: `review_${x}`, role: 'review', area: x }))
if (A.recheck) sources.push({ key: 'recheck', role: 'recheck' })
if (A.structural !== false) sources.push({ key: 'structural', role: 'structural' })
const extra = s => s.role === 'review' ? `\nYour area: (${s.area}).` :
  s.role === 'recheck' ? `\nThe changes (unified diffs against the version before the fixes) are in ` +
    `${A.work}/recheck/changes.diff: read it completely.` : ''

const reviewed = pipeline(
  sources,
  s => agent(header(s.role, s.key) + extra(s),
             { ...OPT, label: s.key, phase: 'Review', schema: s.role === 'structural' ? ISSUES : FINDINGS }),
  (res, s) => {
    if (!res) { log(`${s.key}: no result`); return { source: s.key, failed: true, items: [] } }
    const all = s.role === 'structural' ? res.issues : res.findings
    const items = all.slice(0, A.max_verify === undefined ? all.length : A.max_verify)
    if (items.length < all.length) log(`${s.key}: verifying ${items.length} of ${all.length} (max_verify)`)
    return parallel(items.map((f, i) => () => {
      const id = `${s.key}_${i + 1}`
      const what = s.role === 'structural' ? 'The structural-check issue' : 'The finding'
      return parallel(LENSES.map(role => () =>
        agent(header(role, `${id}_${role}`) + `\n${what} (${id}):\n${JSON.stringify(f, null, 1)}`,
              { ...OPT, label: `${id}:${role}`, phase: 'Verify', schema: VERDICT })))
        .then(vs => ({ id, item: f, reader: vs[0], sim: vs[1],
                       confirmed: !!(vs[0] && vs[1] && !vs[0].refuted && !vs[1].refuted) }))
    })).then(vs => ({ source: s.key, count: all.length, items: vs }))
  },
)

const clusters = (A.clusters || []).filter(c => !A.cluster_ids || A.cluster_ids.includes(c.cluster))
const refuted = pipeline(
  clusters,
  c => parallel(['directed', 'search'].map(ap => () =>
    agent(header('refute', `${c.cluster}_${ap}`) +
          `\nYour cluster: ${c.cluster} (${c.kind}, RTL lines ${c.lines[0]}-${c.lines[1]}); its survivors: ` +
          `${c.survivors.join(', ')} (${A.inputs}/survivors/<id>.v and <id>.diff).\nYour approach: ${ap}.`,
          { ...OPT, label: `${c.cluster}:${ap}`, phase: 'Refute', schema: REFUTE }))),
  (rs, c) => {
    const hit = rs.filter(r => r && r.distinguished)
    if (hit.length) return { cluster: c.cluster, refuters: rs, distinguished: true, reach: null }
    if (rs.some(r => !r)) return { cluster: c.cluster, refuters: rs, distinguished: false, reach: null, failed: true }
    const reports = rs.map((r, i) => `Refuter ${i + 1} (${i ? 'search' : 'directed'}): ${JSON.stringify(r, null, 1)}`)
    return parallel([1, 2].map(k => () =>
      agent(header('reach', `${c.cluster}_reach${k}`) +
            `\nYour cluster: ${c.cluster} (${c.kind}, RTL lines ${c.lines[0]}-${c.lines[1]}); its survivors: ` +
            `${c.survivors.join(', ')} (${A.inputs}/survivors/<id>.v and <id>.diff).\n\n${reports.join('\n\n')}`,
            { ...OPT, label: `${c.cluster}:reach${k}`, phase: 'Reach', schema: REACH })))
      .then(vs => ({ cluster: c.cluster, refuters: rs, distinguished: false, reach: vs,
                     unreachable: !!(vs[0] && vs[1] && vs[0].unreachable && vs[1].unreachable),
                     failed: vs.some(v => !v) }))
  },
)

const [rev, ref] = await Promise.all([reviewed, refuted])
const flat = rev.filter(Boolean).flatMap(r => r.items)
const summary = {
  seed: A.seed, arm: A.arm,
  sources: rev.filter(Boolean).map(r => ({ source: r.source, reported: r.count, failed: !!r.failed })),
  findings: flat.map(f => ({ id: f.id, kind: f.item.kind || `check ${f.item.check}`,
                             reader: f.reader ? (f.reader.refuted ? 'refuted' : 'upheld') : 'none',
                             sim: f.sim ? (f.sim.refuted ? 'refuted' : 'upheld') : 'none', confirmed: f.confirmed })),
  clusters: ref.filter(Boolean).map(c => ({ cluster: c.cluster, distinguished: c.distinguished,
                                            unreachable: !!c.unreachable, failed: !!c.failed })),
  missing_agents: rev.filter(r => !r || r.failed).length + ref.filter(c => !c || c.failed).length +
    flat.filter(f => !f.reader || !f.sim).length,
}
log(`${A.seed}: ${flat.filter(f => f.confirmed).length} of ${flat.length} findings confirmed; ` +
    `${summary.clusters.filter(c => c.unreachable).length} of ${summary.clusters.length} clusters unreachable`)
return summary
