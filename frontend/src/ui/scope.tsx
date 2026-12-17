import { scopes, type Dataset } from '../domain/data.ts';
import { variantName } from '../domain/words.ts';
import { setQuery } from '../router.ts';
import { plural } from '../domain/format.ts';

/** Which runs are counted: one source and one variant, never a mixture. */
export function ScopeSelect(props: { data: Dataset; current: string; onChange?: (key: string) => void }) {
  const { data, current, onChange = (key: string) => setQuery({ data: key }) } = props;
  return (
    <label className="field-inline">
      <span>Data shown</span>
      <select className="select" value={current} onChange={(e) => onChange(e.target.value)}>
        {scopes(data).map((s) => (
          <option key={s.key} value={s.key}>
            {s.origin === 'SIMULATED' ? 'Simulated' : 'Real LLM'} · {s.variant} {variantName(s.variant)} ({plural(s.runs, 'run')})
          </option>
        ))}
      </select>
    </label>
  );
}
