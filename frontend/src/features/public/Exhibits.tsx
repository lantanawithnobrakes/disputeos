/** What a walkthrough shows beside its text. Everything here is read from the run. */
import type { EvidenceRef, LedgerEntry } from '../../contract/types.ts';
import { runById, type Dataset, type RunView } from '../../domain/data.ts';
import { documentLines, lineRange, records } from '../../domain/evidence.ts';
import { count, duration, money, stamp } from '../../domain/format.ts';
import { modelAnswerOf, resultOf, rulesGave } from '../../domain/result.ts';
import { actionName, documentName, readable, terminationName, toolErrorText, variantName } from '../../domain/words.ts';
import type { Exhibit } from '../../content/demos.ts';
import { Icon, Origin, Result, StatusTag } from '../../ui/ui.tsx';

function Frame({ view, title, children }: { view: RunView; title: string; children: React.ReactNode }) {
  return (
    <figure className="exhibit">
      <figcaption>
        <b>{title}</b>
        <Origin mode={view.origin} />
      </figcaption>
      {children}
    </figure>
  );
}

export function SourceLines({ view, source, around = 1 }: { view: RunView; source: EvidenceRef; around?: number }) {
  const document = view.item.documents.find((d) => d.evidence_id === source.source_id);
  const range = source.lines ? lineRange(source.lines) : null;
  if (!document || !range) return <p className="sub">The source is not in this file.</p>;
  const lines = documentLines(document);
  const from = Math.max(1, range[0] - around);
  const to = Math.min(lines.length, range[1] + around);
  return (
    <div className="doc">
      {lines.slice(from - 1, to).map((text, i) => {
        const number = from + i;
        const hit = number >= range[0] && number <= range[1];
        const at = hit && source.quote ? text.indexOf(source.quote) : -1;
        return (
          <div key={number} className={hit ? 'ln hit' : 'ln'}>
            <i>{number}</i>
            <span>
              {at < 0 ? text : <>{text.slice(0, at)}<mark>{source.quote}</mark>{text.slice(at + source.quote!.length)}</>}
            </span>
          </div>
        );
      })}
    </div>
  );
}

export function LedgerChange({ entry }: { entry: LedgerEntry }) {
  const side = (e: LedgerEntry, old: boolean) => (
    <div className={old ? 'old' : undefined}>
      <h3><Icon name={e.origin === 'LLM' ? 'model' : 'code'} small />{e.origin === 'LLM' ? 'Model' : 'Records'} <StatusTag value={e.status} /></h3>
      <p>{e.explanation}</p>
      <p className="mono small">{e.evidence_refs.map((r) => `${r.source_id} ${r.lines ?? r.field ?? ''}`).join(', ')}</p>
    </div>
  );
  if (!entry.replaces) return side(entry, false);
  return (
    <div className="shift">
      {side(entry.replaces, true)}
      <div className="arrow" aria-label="replaced by"><Icon name="right" /></div>
      {side(entry, false)}
    </div>
  );
}

export function ExhibitView({ data, view, exhibit }: { data: Dataset; view: RunView; exhibit: Exhibit }) {
  const { run, item, card } = view;
  switch (exhibit.kind) {
    case 'claim': {
      const d = item.dispute;
      return (
        <Frame view={view} title={`Dispute ${d.case_id}`}>
          <blockquote>“{d.claim_text}”</blockquote>
          <dl className="kv">
            <dt>Amount</dt><dd>{money(d.disputed_amount_minor, d.currency)}</dd>
            <dt>Opened</dt><dd>{stamp(d.opened_at, true)} UTC</dd>
            <dt>Response due</dt><dd>{d.response_due_at ? `${stamp(d.response_due_at, true)} UTC` : 'Unknown'}</dd>
            {item.orders[0]?.promised_delivery_by ? <><dt>Promised by</dt><dd>{stamp(String(item.orders[0].promised_delivery_by), true)} UTC</dd></> : null}
          </dl>
        </Frame>
      );
    }
    case 'events': {
      const rows = exhibit.ids.map((id) => records(item).find((r) => r.id === id)!);
      return (
        <Frame view={view} title={exhibit.title}>
          <ol className="events">
            {rows.map((r) => (
              <li key={r.id}>
                <span className="mono small sub">{r.id}</span>
                <b>{readable(String(r.row.event_type))}</b>
                <span className="num sec">{stamp(String(r.row.occurred_at), true)}</span>
              </li>
            ))}
          </ol>
        </Frame>
      );
    }
    case 'source': {
      const document = item.documents.find((d) => d.evidence_id === exhibit.ref.source_id);
      return (
        <Frame view={view} title={`${exhibit.title} · ${exhibit.ref.source_id} ${exhibit.ref.lines}`}>
          <p className="small sub">{document ? `${documentName(document.document_type)}, written ${stamp(document.created_at, true)} UTC` : ''}</p>
          <SourceLines view={view} source={exhibit.ref} />
        </Frame>
      );
    }
    case 'change': {
      const entry = run.ledger!.entries.find((e) => e.requirement_id === exhibit.requirement)!;
      const need = card.required_evidence.find((r) => r.requirement_id === exhibit.requirement)!;
      return (
        <Frame view={view} title={`Evidence ledger · ${need.requirement_id}`}>
          <p>{need.description}</p>
          <LedgerChange entry={entry} />
        </Frame>
      );
    }
    case 'requirements':
      return (
        <Frame view={view} title="Evidence ledger">
          <ul className="reqs">
            {exhibit.ids.map((id) => {
              const entry = run.ledger!.entries.find((e) => e.requirement_id === id)!;
              return (
                <li key={id}>
                  <span className="mono nowrap">{id}</span>
                  <span>{entry.explanation}</span>
                  <StatusTag value={entry.status} />
                </li>
              );
            })}
          </ul>
        </Frame>
      );
    case 'refused': {
      const refused = view.trace.flatMap((s) => (s.kind === 'TOOL_CALL' && !s.executed ? [s] : []));
      return (
        <Frame view={view} title={refused.length === 1 ? 'The refused call' : `${refused.length} refused calls`}>
          <ul className="refusals">
            {refused.map((s) => (
              <li key={s.span_id}>
                <p><b>Step {s.sequence}</b> <span className="mono">{s.tool}</span></p>
                <div className="pre">{s.arguments}</div>
                <p className="small sec">{toolErrorText(s.error!)}</p>
              </li>
            ))}
          </ul>
        </Frame>
      );
    }
    case 'checks':
      return (
        <Frame view={view} title={`Output checks: ${run.issues.length} failed`}>
          <div className="pre">{run.issues.slice(0, 3).join('\n')}</div>
        </Frame>
      );
    case 'runs':
      return (
        <Frame view={view} title="The three recorded runs">
          <ul className="run-cards">
            {exhibit.runIds.map((id) => {
              const other = runById(data, id)!;
              const calls = other.trace.filter((s) => s.kind === 'TOOL_CALL');
              const usage = other.run.attempts.reduce(
                (sum, a) => ({ input: sum.input + (a.usage?.input_tokens ?? 0), output: sum.output + (a.usage?.output_tokens ?? 0) }),
                { input: 0, output: 0 },
              );
              const end = other.trace.find((s) => s.kind === 'RUN');
              return (
                <li key={id}>
                  <b>{other.run.variant_id} {variantName(other.run.variant_id)}</b>
                  <Result run={other.run} />
                  <span className="small sec">{end?.kind === 'RUN' ? terminationName(end.termination) : ''}</span>
                  <span className="small sec num">
                    {count(other.run.attempts.length)} model {other.run.attempts.length === 1 ? 'call' : 'calls'}, {count(calls.length)} tool calls, {count(usage.input)} / {count(usage.output)} tokens, {duration(other.run.duration_ms)}
                  </span>
                </li>
              );
            })}
          </ul>
        </Frame>
      );
    case 'chain': {
      const model = modelAnswerOf(run);
      const rules = rulesGave(run);
      const result = resultOf(run);
      return (
        <Frame view={view} title="Who said what">
          <div className="answer">
            <div><h3 className="sub">Model proposed</h3><b>{model ? actionName(model) : 'No answer'}</b></div>
            <div><h3 className="sub">Rules over the ledger gave</h3><b>{rules ? actionName(rules) : 'Not reached'}</b></div>
            <div className={result.key === 'STOPPED' ? 'final stopped' : 'final'}>
              <h3 className="sub">Recorded result</h3><b>{result.key === 'STOPPED' ? 'Stopped, no recommendation' : result.label}</b>
            </div>
          </div>
        </Frame>
      );
    }
    case 'result': {
      const result = resultOf(run);
      return (
        <div className={result.key === 'STOPPED' ? 'note stop' : 'note warn'}>
          <Icon name={result.key === 'STOPPED' ? 'halt' : 'person'} />
          <div>
            <b>{result.label}.</b> {result.reason}. {run.result.next_actions.join(' ')}
          </div>
        </div>
      );
    }
  }
}
