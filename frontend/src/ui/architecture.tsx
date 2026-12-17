/** The three designs side by side: what flows where, who decides, and what all three share. */
import { Icon, type IconName } from './ui.tsx';
import './architecture.css';

type Actor = 'code' | 'model' | 'person';
const ACTOR: Record<Actor, [IconName, string]> = { code: ['code', 'Code'], model: ['model', 'Model'], person: ['person', 'Person'] };

function Step({ by, title, text }: { by: Actor; title: string; text: string }) {
  const [icon, name] = ACTOR[by];
  return (
    <li className={`arch-step ${by}`}>
      <span className="arch-actor"><Icon name={icon} small />{name}</span>
      <b>{title}</b>
      <span className="sec">{text}</span>
    </li>
  );
}

const VARIANTS: { id: string; name: string; authority: string; steps: [Actor, string, string][] }[] = [
  {
    id: 'A',
    name: 'Single call',
    authority: 'The model decides',
    steps: [
      ['code', 'Assembles the case', 'Every record and document goes into one prompt.'],
      ['model', 'Reads and recommends', 'One call. No tools and no working notes.'],
    ],
  },
  {
    id: 'B',
    name: 'Tool agent',
    authority: 'The model decides',
    steps: [
      ['model', 'Chooses what to read', 'Seven read-only tools, called in a loop with limits on turns, calls, refusals, tokens and time.'],
      ['model', 'Recommends', 'A final answer in a fixed structure.'],
    ],
  },
  {
    id: 'C',
    name: 'Hybrid',
    authority: 'Policy rules in code decide',
    steps: [
      ['code', 'Settles what records can', 'One ledger line per policy requirement, from structured records.'],
      ['model', 'Reads the documents', 'Same tools, plus notes on open requirements. It may dispute a settled line; the line is not overwritten.'],
      ['code', 'Applies the policy', 'A defense or an acceptance stands only if the model and the rules agree.'],
    ],
  },
];

export function Architecture({ level = 3 }: { level?: 2 | 3 }) {
  const Heading = level === 2 ? 'h2' : 'h3';
  return (
    <div className="arch">
      <div className="arch-shared">
        <div>
          <b>Case</b>
          <span className="sec">Payment, order, shipment and subscription records, plus documents. All synthetic.</span>
        </div>
        <Icon name="right" />
        <div>
          <b><Icon name="code" small /> Safety gate</b>
          <span className="sec">No model is asked if no policy applies, or the deadline is unknown or has passed.</span>
        </div>
      </div>

      <div className="arch-columns">
        {VARIANTS.map((v) => (
          <section key={v.id} className={v.id === 'C' ? 'arch-col hybrid' : 'arch-col'} aria-label={`Variant ${v.id}, ${v.name}`}>
            <Heading className="arch-name"><span className="arch-id">{v.id}</span> {v.name}</Heading>
            <ol>
              {v.steps.map(([by, title, text]) => <Step key={title} by={by} title={title} text={text} />)}
            </ol>
            <p className="arch-authority"><span className="sub">Decision authority</span><b>{v.authority}</b></p>
          </section>
        ))}
      </div>

      <ol className="arch-shared after" aria-label="Safeguards shared by all three">
        <li>
          <b><Icon name="check" small /> Output checks</b>
          <span className="sec">Structure, cited sources and quotes, wording and facts. A passed check does not prove that a source supports a claim.</span>
        </li>
        <li>
          <b><Icon name="halt" small /> Fail-safe</b>
          <span className="sec">A failed check or an exhausted limit ends the run with no recommendation. That is a technical failure, not a business escalation.</span>
        </li>
        <li>
          <b><Icon name="person" small /> Human review</b>
          <span className="sec">Every result waits for a person. Nothing is filed, refunded or paid.</span>
        </li>
      </ol>
    </div>
  );
}
