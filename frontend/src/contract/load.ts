/** Loads the published files. A file that fails a check is left out, with the reason shown. */
import type { DataIndex, ReplayBundle, Scenario } from './types.ts';
import type { EvaluationExport } from './evaluation.ts';
import { checkEvaluationHeader, checkHeader } from './validate.ts';
import { buildDataset, type Dataset } from '../domain/data.ts';

async function fetchText(path: string): Promise<string> {
  const response = await fetch(`./data/${path}`);
  if (!response.ok) throw new Error(`${path}: the server answered ${response.status}`);
  return response.text();
}

async function sha256(text: string): Promise<string | null> {
  if (!globalThis.crypto?.subtle) return null; // Only available on https and localhost.
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function verified<T>(file: string, expected: string, check: (value: T) => string[]): Promise<T> {
  const text = await fetchText(file);
  const found = await sha256(text);
  if (found && found !== expected) throw new Error(`${file}: the file differs from the one that was checked`);
  const value = JSON.parse(text) as T;
  const problems = check(value);
  if (problems.length) throw new Error(`${file}: ${problems.join('; ')}`);
  return value;
}

export async function loadDataset(): Promise<{ data: Dataset; problems: string[] }> {
  const index = JSON.parse(await fetchText('index.json')) as DataIndex;
  if (index.indexVersion !== '1') throw new Error(`index.json: unsupported version ${String(index.indexVersion)}`);
  const problems: string[] = [];
  const replays: Record<string, ReplayBundle> = {};
  const evaluations: Dataset['evaluations'] = [];

  await Promise.all(
    index.replays.map(async (entry) => {
      try {
        replays[entry.id] = await verified<ReplayBundle>(entry.file, entry.sha256, checkHeader);
      } catch (error) {
        problems.push((error as Error).message);
      }
    }),
  );
  for (const entry of index.evaluations) {
    try {
      const data = await verified<EvaluationExport>(entry.file, entry.sha256, checkEvaluationHeader);
      evaluations.push({ id: entry.id, title: entry.title, replayId: entry.replayId, removed: entry.removed, withheld: entry.withheld, data });
    } catch (error) {
      problems.push((error as Error).message);
    }
  }
  let scenarios: Scenario[] = [];
  if (index.scenarios)
    try {
      scenarios = JSON.parse(await fetchText(index.scenarios)) as Scenario[];
    } catch (error) {
      problems.push((error as Error).message);
    }

  const data = buildDataset(index, replays, evaluations, scenarios);
  if (!data.runs.length) throw new Error(problems.join('; ') || 'There are no runs to show.');
  return { data, problems };
}
