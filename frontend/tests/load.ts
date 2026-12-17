import { readFileSync } from 'node:fs';
import type { DataIndex, ReplayBundle } from '../src/contract/types.ts';
import type { EvaluationExport } from '../src/contract/evaluation.ts';
import { buildDataset } from '../src/domain/data.ts';

export const text = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
export const json = <T>(path: string) => JSON.parse(text(path)) as T;

export const index = () => json<DataIndex>('public/data/index.json');
export const simulated = () => json<ReplayBundle>('public/data/replays/simulated.json');
export const real = () => json<ReplayBundle>('public/data/replays/real-qwen35-4b.json');
export const evaluation = (id: string) => json<EvaluationExport>(`public/data/evaluations/${id}.json`);
export const dataset = () =>
  buildDataset(
    index(),
    { simulated: simulated(), 'real-qwen35-4b': real() },
    index().evaluations.map((e) => ({ id: e.id, title: e.title, replayId: e.replayId, removed: e.removed, withheld: e.withheld, data: evaluation(e.id) })),
    json('public/data/scenarios.json'),
  );
