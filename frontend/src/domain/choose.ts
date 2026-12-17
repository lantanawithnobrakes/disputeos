import { runsOfCase, type Dataset, type RunView } from './data.ts';

/** The run to show: the one in the link, else the hybrid run of the current source. */
export function chooseRun(data: Dataset, caseId: string, runId: string | null, scopeKey: string | null): RunView | undefined {
  const runs = runsOfCase(data, caseId);
  const [replayId, variant] = (scopeKey ?? '').split(':');
  return (
    runs.find((v) => v.run.run_id === runId) ??
    runs.find((v) => v.replayId === replayId && v.run.variant_id === variant) ??
    runs.find((v) => v.replayId === data.index.defaultReplay && v.run.variant_id === 'C') ??
    runs[0]
  );
}
