export const meta = {
  name: 'hard-ab-step5-fix',
  description: 'hard_ab step 5: one fixer agent writes the fixes for one design\'s confirmed defects on copies in its work folder',
  phases: [{ title: 'Fix', detail: '1 fixer per design per fix round' }],
}

// args: {seed, arm, top, inputs, work, repo, round}. The defects are in <work>/fix<round>/defects.json, put there
// (by step5_defects.py) before this runs.
// The role text lives in <inputs>/prompts/fix.md (hashed in FROZEN.md before first use). Effort high, session model.
const A = args
const P = `${A.inputs}/prompts`
const label = `fix${A.round}`

const FIX = {
  type: 'object',
  properties: {
    defects: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          covers: { type: 'array', items: { type: 'string' } },
          files: { type: 'array', items: { type: 'string' } },
          change: { type: 'string' },
          why: { type: 'string' },
        },
        required: ['id', 'covers', 'files', 'change', 'why'],
      },
    },
    changed_files: { type: 'array', items: { type: 'string' } },
  },
  required: ['defects', 'changed_files'],
}

const res = await agent(`You are a hard_ab step 5 agent, role "fix".
First read these two files completely, and follow them exactly: ${P}/common.md and ${P}/fix.md.
Inputs folder (read-only): ${A.inputs}
Your work folder (create it; write only here): ${A.work}/${label}
Repository (read only scripts/diffcheck.py, scripts/diff_test.py and scripts/drivers.py there): ${A.repo}
Design: top module ${A.top}; RTL ${A.inputs}/${A.top}.v; spec ${A.inputs}/spec.md; diff.json ${A.inputs}/diff.json.
Put your fixed copies at ${A.work}/${label}/spec.md, ${A.work}/${label}/${A.top}.v and ${A.work}/${label}/diff.json
(copy all three from the inputs folder first, then edit; leave a file unchanged if it needs no fix).

The confirmed defects (findings and structural issues that both verifiers upheld, with their verdicts, and clusters
that both reachability verifiers judged unreachable) are in ${A.work}/${label}/defects.json: read it completely.`,
  { effort: 'high', label, phase: 'Fix', schema: FIX })
return res
