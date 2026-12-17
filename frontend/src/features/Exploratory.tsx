/**
 * What a judge that did not meet its targets said about one answer. Kept apart from the
 * measured results: nothing here is a metric of the system or of a model.
 */
import type { ExploratorySemantic, Tally } from '../contract/evaluation.ts';
import { runById, type Dataset } from '../domain/data.ts';
import { variantName } from '../domain/words.ts';
import { href } from '../router.ts';
import { Panel, Tag } from '../ui/ui.tsx';

const TARGET: Record<string, string> = {
  approval_agreement: 'Approval agreement',
  false_approval: 'Share of false approvals',
  no_critical_false_approval: 'No critical false approval',
  every_example_judged: 'Every example judged',
};
const CLAIM: Record<string, string> = {
  SUPPORTED: 'Supported',
  CONTRADICTED: 'Contradicted',
  NOT_SUPPORTED: 'Not supported',
  CANNOT_JUDGE: 'Cannot judge',
};
const CRITERION: Record<string, string> = {
  RULE_APPLIED: 'The policy rule is applied',
  MATERIAL_FACTS_STATED: 'Material facts are stated',
  ADVERSE_FACTS_DISCLOSED: 'Adverse facts are disclosed',
  CONCLUSION_FOLLOWS: 'The conclusion follows',
  DRAFT_CONSISTENT: 'The draft is consistent',
};
const RATIONALE: Record<string, string> = { PASS: 'Pass', FAIL: 'Fail', NOT_APPLICABLE: 'Not applicable', CANNOT_JUDGE: 'Cannot judge' };

const of = (t: Tally) => `${t.hits} of ${t.total}`;

export function Exploratory({ data, findings }: { data: Dataset; findings: ExploratorySemantic }) {
  const check = findings.calibration;
  const falses = check.false_approvals;
  const critical =
    check.critical_false_approvals === falses.hits && falses.hits === 2 ? 'both critical' : `${check.critical_false_approvals} critical`;
  return (
    <section className="exploratory" aria-labelledby="exploratory-title">
      <div className="row between wrap">
        <h2 id="exploratory-title">Exploratory semantic findings</h2>
        <Tag kind="open" icon="info">Exploratory, not a performance measure</Tag>
      </div>
      <p className="note warn">{findings.notice}</p>

      <div className="grid two" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1fr)', alignItems: 'start' }}>
        <Panel
          title="Judge eligibility check"
          end={<Tag kind="stop" icon="halt">NOT_ELIGIBLE</Tag>}
          flush
          foot={`Judge: ${findings.judge_name}. Reference reviewer: ${findings.reviewer_name}. Both are AI models. The judge’s exact digest and settings are not available.`}
        >
          <table>
            <thead><tr><th>On the reference examples</th><th className="r">Count</th></tr></thead>
            <tbody>
              <tr><td>Approval agreement</td><td className="r num" data-finding="approval">{of(check.approval_agreement)}</td></tr>
              <tr><td>Exact verdict agreement</td><td className="r num" data-finding="exact">{of(check.exact_agreement)}</td></tr>
              <tr><td>False approvals, {critical}</td><td className="r num" data-finding="false">{of(falses)}</td></tr>
            </tbody>
            <thead><tr><th>Target for eligibility</th><th className="r">Result</th></tr></thead>
            <tbody>
              {Object.entries(check.threshold_results).map(([key, met]) => (
                <tr key={key}>
                  <td>{TARGET[key] ?? key}</td>
                  <td className="r">{met ? <Tag kind="flat" icon="check">Met</Tag> : <Tag kind="stop" icon="halt">Not met</Tag>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>

        {findings.answers.map((answer) => {
          const view = runById(data, answer.run_id);
          const claims = Object.entries(answer.claims);
          const criteria = Object.entries(answer.rationale);
          const supported = claims.filter(([, v]) => v === 'SUPPORTED').length;
          const failed = criteria.filter(([, v]) => v === 'FAIL').length;
          return (
            <Panel
              key={answer.run_id}
              title="One rejected real answer"
              end={view ? <a href={href(['disputes', view.run.case_id], { run: answer.run_id })}>{view.run.case_id}, variant {view.run.variant_id} {variantName(view.run.variant_id)}</a> : answer.run_id}
              flush
              foot="“Not supported” means a claim’s own references do not support it. It does not mean the claim is false. The answer’s text is not published."
            >
              <table>
                <thead><tr><th><span data-finding="claims">{supported} of {claims.length} claims</span> supported</th><th className="r">Judge’s verdict</th></tr></thead>
                <tbody>
                  {claims.map(([claim, verdict]) => (
                    <tr key={claim}>
                      <td>{claim.replace(/^c/, 'C')}</td>
                      <td className="r">{CLAIM[verdict] ?? verdict}</td>
                    </tr>
                  ))}
                </tbody>
                <thead>
                  <tr>
                    <th><span data-finding="rationale">{failed === criteria.length ? `All ${criteria.length}` : `${failed} of ${criteria.length}`} rationale criteria</span> failed</th>
                    <th className="r">Judge’s verdict</th>
                  </tr>
                </thead>
                <tbody>
                  {criteria.map(([name, verdict]) => (
                    <tr key={name}>
                      <td>{CRITERION[name] ?? name}</td>
                      <td className="r">{RATIONALE[verdict!] ?? verdict}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          );
        })}
      </div>

      <Panel title="Limits of these findings">
        <ul className="bullets">{findings.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
      </Panel>
    </section>
  );
}
