import { createHash } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import type { ReplayBundle } from '../src/contract/types.ts';
import { checkBundle, checkEvaluation, checkNothingPrivate } from '../src/contract/validate.ts';
import { ANNOTATIONS } from '../src/content/annotations.ts';
import { resolve } from '../src/domain/evidence.ts';
import { LABEL_DERIVED_METRICS } from '../src/contract/withheld.ts';
import { dataset, evaluation, index, real, simulated, text } from './load.ts';

const sha = (value: string) => createHash('sha256').update(value).digest('hex');
const broken = (change: (bundle: ReplayBundle) => void, from = simulated) => {
  const bundle = from();
  change(bundle);
  return checkBundle(bundle).join('\n');
};

describe('published files', () => {
  it('pass every import check', () => {
    expect(checkBundle(simulated())).toEqual([]);
    expect(checkBundle(real())).toEqual([]);
    expect(checkEvaluation(evaluation('simulated'))).toEqual([]);
    expect(checkEvaluation(evaluation('real-qwen35-4b'))).toEqual([]);
  });

  it('match the hashes and sizes of the index', () => {
    for (const entry of [...index().replays, ...index().evaluations]) {
      const file = text(`public/data/${entry.file}`);
      expect(sha(file)).toBe(entry.sha256);
      expect(Buffer.byteLength(file)).toBe(entry.bytes);
    }
  });

  it('carry no raw model answer', () => {
    for (const bundle of [simulated(), real()]) for (const { run } of bundle.runs) expect(run.raw_output).toBeNull();
  });

  it('give no expected answer away through verdicts or measures', () => {
    for (const id of ['simulated', 'real-qwen35-4b']) {
      const file = text(`public/data/evaluations/${id}.json`);
      expect(file).not.toMatch(/"(scores|set_matches|label_files|verdict|proposed_action|model_settings)"/);
      for (const metric of LABEL_DERIVED_METRICS) expect(file).not.toContain(`"${metric}"`);
    }
    expect(index().evaluations.find((e) => e.id === 'real-qwen35-4b')!.withheld).toContain('over_escalation');
  });

  it('holds documents that match their recorded hashes', () => {
    for (const bundle of [simulated(), real()])
      for (const { case: item } of bundle.cases)
        for (const document of item.documents) expect(sha(document.content)).toBe(document.sha256);
  });

  it('has no expected answer anywhere', () => {
    for (const entry of [...index().replays, ...index().evaluations]) {
      const file = text(`public/data/${entry.file}`);
      expect(file).not.toMatch(/"expected_/);
      expect(checkNothingPrivate(file)).toEqual([]);
    }
    expect(text('public/data/evaluations/real-qwen35-4b.json')).not.toContain('"dimension": "expected_action"');
  });

  it('backs each handwritten annotation with a source that exists', () => {
    for (const note of ANNOTATIONS) {
      const view = dataset().runs.find((v) => v.run.run_id === note.runId);
      expect(view).toBeDefined();
      if (note.uncertainTime) expect(resolve(view!.item, note.uncertainTime.source).ok).toBe(true);
    }
  });
});

describe('import checks refuse', () => {
  it('a mixed or relabelled origin', () => {
    expect(broken((b) => (b.runs[0]!.run.execution_origin = 'REAL_LLM'))).toContain('mixed execution_origin');
    expect(broken((b) => (b.execution_origin = 'REAL_LLM'))).toContain('notice does not fit');
    expect(broken((b) => (b.notice = 'Results of the model.'))).toContain('notice does not fit');
    expect(broken((b) => (b.runs[0]!.run.model_id = 'fake-scripted-v1'), real)).toContain('does not fit origin');
  });
  it('unknown versions', () => {
    expect(broken((b) => (b.bundle_version = '9.0.0'))).toContain('unsupported bundle_version');
    expect(broken((b) => (b.runs[0]!.run.record_version = '9.0.0'))).toContain('unsupported record_version');
    expect(checkEvaluation({ ...evaluation('simulated'), export_version: '2.0.0' })[0]).toContain('unsupported export_version');
  });
  it('a citation that leads nowhere', () => {
    expect(
      broken((b) => {
        const run = b.runs.find((r) => r.run.ledger?.entries.some((e) => e.evidence_refs.some((x) => x.quote)))!.run;
        run.ledger!.entries.flatMap((e) => e.evidence_refs).find((x) => x.quote)!.quote = 'words that are not there';
      }),
    ).toContain('the quote is not on these lines');
  });
  it('a holdout dataset, broken spans and private content', () => {
    expect(broken((b) => (b.runs[0]!.run.dataset = 'holdout'))).toContain('is not public');
    expect(broken((b) => b.runs[0]!.trace.splice(1, 1))).toContain('not in order');
    expect(checkNothingPrivate('{"expected_action":"ESCALATE"}')).toEqual(['contains the field expected_action']);
    // Made-up values, put together here so that this file itself holds neither.
    const made = ['mail someone', 'example.invalid from '].join('@') + ['', 'Users', 'someone', 'x'].join('/');
    expect(checkNothingPrivate(JSON.stringify({ note: made }))).toHaveLength(2);
  });
  it('simulated runs that were added up', () => {
    const data = evaluation('simulated');
    data.variants[0]!.cost = evaluation('real-qwen35-4b').variants[0]!.cost;
    expect(checkEvaluation(data)).toContain('simulated runs must not be added up');
  });
});
