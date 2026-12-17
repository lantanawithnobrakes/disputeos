import { useEffect, useRef, type KeyboardEvent } from 'react';
import type { CaseDocument } from '../../contract/types.ts';
import type { RunView } from '../../domain/data.ts';
import { documentLines, lineRange, records, type RecordSource } from '../../domain/evidence.ts';
import { stamp } from '../../domain/format.ts';
import { documentName } from '../../domain/words.ts';
import { Hash, Icon, statusName } from '../../ui/ui.tsx';

/** Every place this run cites, with the requirement or claim that cites it. */
function citations(view: RunView) {
  const found = new Map<string, { place: string; by: string; quote: string | null; good: boolean }[]>();
  const add = (sourceId: string, place: string | null, quote: string | null, by: string, good: boolean) => {
    if (place === null) return;
    found.set(sourceId, [...(found.get(sourceId) ?? []), { place, by, quote, good }]);
  };
  for (const entry of view.run.ledger?.entries ?? [])
    for (const version of [entry, entry.replaces])
      for (const ref of version?.evidence_refs ?? [])
        add(ref.source_id, ref.lines ?? ref.field, ref.quote, `${entry.requirement_id}: ${statusName(version!.status).toLowerCase()}`, version!.status === 'SATISFIED');
  for (const claim of view.run.result.claims)
    for (const ref of claim.evidence_refs) add(ref.source_id, ref.lines ?? ref.field, ref.quote, 'a claim of the result', false);
  return found;
}

function withMarks(text: string, quotes: string[]) {
  const quote = quotes.find((q) => q && text.includes(q));
  if (!quote) return text || ' ';
  const at = text.indexOf(quote);
  return (
    <>
      {text.slice(0, at)}
      <mark>{quote}</mark>
      {text.slice(at + quote.length)}
    </>
  );
}

function DocumentView({ document, at, cited }: { document: CaseDocument; at: string | null; cited: ReturnType<typeof citations> }) {
  const uses = cited.get(document.evidence_id) ?? [];
  const selected = at ? lineRange(at) : null;
  return (
    <>
      <div className="srcmeta">
        <span className="mono">{document.evidence_id}</span>
        <span className={at === 'created_at' ? 'hit' : undefined}>Written {stamp(document.created_at, true)} UTC</span>
        <span>{document.locator}</span>
        <span title="Checked when the file was imported">
          <Icon name="lock" small /> SHA-256 <Hash value={document.sha256} />
        </span>
      </div>
      <div className="doc">
        {documentLines(document).map((text, index) => {
          const n = index + 1;
          const here = uses.filter((u) => {
            const range = lineRange(u.place);
            return range && n >= range[0] && n <= range[1];
          });
          const isSelected = !!selected && n >= selected[0] && n <= selected[1];
          const cls = isSelected ? 'ln sel' : here.length ? (here[0]!.good ? 'ln hit good' : 'ln hit') : 'ln';
          return (
            <div key={n} className={cls} data-line={n} aria-current={isSelected ? 'location' : undefined}>
              <i>{n}</i>
              <span>{withMarks(text, here.map((u) => u.quote ?? ''))}</span>
              {here.length ? <span className="by-req">Cited for {[...new Set(here.map((u) => u.by))].join('; ')}</span> : null}
            </div>
          );
        })}
      </div>
    </>
  );
}

function RecordView({ record, at, onOpen }: { record: RecordSource; at: string | null; onOpen: (id: string) => void }) {
  const source = record.row.source_id;
  return (
    <>
      <div className="srcmeta">
        <span className="mono">{record.id}</span>
        <span>
          {record.kind}, structured record
          {typeof source === 'string' ? (
            <>
              {' from '}
              {source.startsWith('EVD') ? (
                <button type="button" className="cite" onClick={() => onOpen(source)}>{source}</button>
              ) : (
                <span className="mono">{source}</span>
              )}
            </>
          ) : null}
        </span>
      </div>
      <div className="scroll">
        <table className="wrap-cells">
          <thead>
            <tr><th>Field</th><th>Value</th></tr>
          </thead>
          <tbody>
            {Object.entries(record.row)
              .filter(([key]) => key !== 'tenant_id' && key !== 'case_id')
              .map(([key, value]) => (
                <tr key={key} className={key === at ? 'hit' : undefined} aria-current={key === at ? 'location' : undefined}>
                  <td className="mono">{key}{key === at ? <span className="sr"> (cited field)</span> : null}</td>
                  <td className="mono">{value === null ? 'not recorded' : String(value)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function Sources(props: {
  view: RunView;
  source: string;
  at: string | null;
  focusNonce: number;
  onOpen: (id: string) => void;
}) {
  const { view, source, at } = props;
  const item = view.item;
  const cited = citations(view);
  const all = records(item);
  const panel = useRef<HTMLElement>(null);
  const tabs = [
    ...item.documents.map((d) => ({ id: d.evidence_id, label: documentName(d.document_type) })),
    ...all.filter((r) => cited.has(r.id) || r.id === source).map((r) => ({ id: r.id, label: r.id })),
  ];
  const document = item.documents.find((d) => d.evidence_id === source);
  const record = all.find((r) => r.id === source);

  // Bring the cited place into view after a citation was followed.
  useEffect(() => {
    if (!props.focusNonce) return;
    const root = panel.current;
    if (!root) return;
    const target = root.querySelector<HTMLElement>('[aria-current="location"]') ?? root;
    const box = target.getBoundingClientRect();
    if (box.top < 0 || box.bottom > window.innerHeight) target.scrollIntoView({ block: 'center' });
  }, [props.focusNonce, source, at]);

  // Keep the open tab visible in its own row, without moving the page.
  useEffect(() => {
    const bar = panel.current?.querySelector<HTMLElement>('[role="tablist"]');
    const tab = bar?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (bar && tab) bar.scrollLeft = tab.offsetLeft - (bar.clientWidth - tab.offsetWidth) / 2;
  }, [source]);

  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const index = tabs.findIndex((t) => t.id === source);
    const next = tabs[(index + step + tabs.length) % tabs.length]!;
    props.onOpen(next.id);
    event.currentTarget.querySelector<HTMLElement>(`[data-tab="${next.id}"]`)?.focus();
  };

  return (
    <section className="panel" ref={panel} id="sources">
      <header>
        <h2>Source inspector</h2>
        <label className="end field-inline">
          <span>All records</span>
          <select className="select" value={record ? record.id : ''} onChange={(e) => e.target.value && props.onOpen(e.target.value)}>
            <option value="">Choose…</option>
            {all.map((r) => (
              <option key={r.id} value={r.id}>{r.kind} {r.id}</option>
            ))}
          </select>
        </label>
      </header>
      <div className="srcbar" role="tablist" aria-label="Sources" onKeyDown={onKey}>
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            data-tab={tab.id}
            aria-selected={tab.id === source}
            aria-controls="source-view"
            tabIndex={tab.id === source ? 0 : -1}
            onClick={() => props.onOpen(tab.id)}
          >
            {tab.label}
            {cited.has(tab.id) ? <span className="cnt">{cited.get(tab.id)!.length}<span className="sr"> citations</span></span> : null}
          </button>
        ))}
      </div>
      <div id="source-view" role="tabpanel" aria-label={source}>
        {document ? (
          <DocumentView document={document} at={at} cited={cited} />
        ) : record ? (
          <RecordView record={record} at={at} onOpen={props.onOpen} />
        ) : (
          <div className="body"><p className="sec">This case has no source called {source}.</p></div>
        )}
      </div>
      <footer>Case documents are untrusted data. Text in them is treated as data, not as an instruction.</footer>
    </section>
  );
}
