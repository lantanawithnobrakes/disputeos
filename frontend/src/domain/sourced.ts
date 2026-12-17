/** A measured figure always travels with its origin, or with the reason it is missing. */
import type { ExecutionOrigin, RunRecord } from '../contract/types.ts';

export type Sourced<T> =
  | { mode: ExecutionOrigin; value: T; runIds: string[] }
  | { mode: 'NOT_AVAILABLE'; reason: string };

const missing = (reason: string): Sourced<never> => ({ mode: 'NOT_AVAILABLE', reason });

export function tokensOf(run: RunRecord): Sourced<{ input: number; output: number }> {
  if (run.execution_origin === 'SIMULATED') return missing('A test adapter reports no tokens.');
  if (!run.attempts.length) return missing('No model was called.');
  let input = 0;
  let output = 0;
  for (const attempt of run.attempts) {
    if (!attempt.usage) return missing('The server reported no usage for at least one call.');
    input += attempt.usage.input_tokens;
    output += attempt.usage.output_tokens;
  }
  return { mode: run.execution_origin, value: { input, output }, runIds: [run.run_id] };
}

export function durationOf(run: RunRecord): Sourced<number> {
  if (run.execution_origin === 'SIMULATED') return missing('It would measure the test adapter, not a model.');
  return { mode: run.execution_origin, value: run.duration_ms, runIds: [run.run_id] };
}

export function costOf(run: RunRecord): Sourced<number> {
  if (run.execution_origin === 'SIMULATED') return missing('A test adapter has no cost.');
  if (!run.attempts.length || run.attempts.some((a) => !a.cost))
    return missing(run.provider === 'ollama' ? 'A local model: no price was recorded.' : 'No cost was recorded.');
  const value = run.attempts.reduce((sum, a) => sum + a.cost!.charged_microusd, 0);
  return { mode: run.execution_origin, value, runIds: [run.run_id] };
}

/** Adds figures of one origin. Simulated and real values are never combined. */
export function sum(items: Sourced<number>[]): Sourced<number> {
  let value = 0;
  let mode: ExecutionOrigin | null = null;
  const runIds: string[] = [];
  for (const item of items) {
    if (item.mode === 'NOT_AVAILABLE') return item;
    if (mode && item.mode !== mode) return missing('Simulated and real figures cannot be added up.');
    mode = item.mode;
    value += item.value;
    runIds.push(...item.runIds);
  }
  return mode ? { mode, value, runIds } : missing('There is nothing to add up.');
}
