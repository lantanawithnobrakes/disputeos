/** User journeys through the production build, in a real browser. Run after "npm run build". */
import { writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { launch, serve } from './browser.mjs';

const root = fileURLToPath(new URL('../dist', import.meta.url));
const server = await serve(root);
const page = await launch();
const results = [];
let journey = '';

const check = (name, ok, detail) => {
  results.push({ journey, name, ok: !!ok, ...(ok ? {} : { detail }) });
};
const is = async (name, expression, expected) => {
  let actual;
  for (let i = 0; i < 40; i += 1) {
    actual = await page.evaluate(expression);
    if (JSON.stringify(actual) === JSON.stringify(expected)) break;
    await new Promise((r) => setTimeout(r, 30));
  }
  check(name, JSON.stringify(actual) === JSON.stringify(expected), { expected, actual });
};
const text = (selector) => `[...document.querySelectorAll(${JSON.stringify(selector)})].map((e) => e.textContent.trim()).join(' | ')`;
const includes = (name, selector, part) => is(name, `(${text(selector)}).includes(${JSON.stringify(part)})`, true);
const queueCases = `[...document.querySelectorAll('table.cards tbody tr a.mono')].map((a) => a.textContent)`;

async function run(name, steps) {
  journey = name;
  try {
    await steps();
  } catch (error) {
    check('the journey finished', false, error.message);
  }
}

await page.viewport(1440, 900);
await page.open(server.url);

const loaded = (chunk) => `performance.getEntriesByType('resource').some((e) => e.name.includes('/assets/${chunk}-'))`;
const hash = 'location.hash';
const top = (selector) => `Math.round(document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect().top)`;

await run('Project page', async () => {
  await includes('the first view is the project page', 'main h1', 'recommendations you can check');
  await is('it does not load the workbench code', `[${loaded('Investigation')}, ${loaded('Lab')}]`, [false, false]);
  await includes('the example is marked simulated', '.hero-proof figcaption', 'Simulated');
  await includes('real runs keep their denominator', '.proofs', '3 of 9');
  await includes('the holdout is stated as not run', '#evidence ~ div', 'No run on the 48 holdout cases');
  await includes('no saving is claimed', '.pub-foot', 'no operational saving has been measured');
  await is('three demonstrations are offered', `document.querySelectorAll('.cards .card').length`, 3);
  await page.click('.pub-bar a', 'Architecture');
  await is('the architecture link scrolls to it', `Math.abs(${top('#architecture')}) < 4`, true);
  await is('three designs are shown', `document.querySelectorAll('.arch-col').length`, 3);
  await page.click('.pub-bar a', 'Business impact');
  await includes('business impact is one click away', 'main h1', 'pay off');
  await page.click('.pub-brand');
  await page.click('.pub-bar a', 'Evaluation');
  await includes('so is the evaluation lab', 'main h1', 'evaluation');
  await is('at its own address', hash, '#/lab');
  await page.click('.nav a.brand');
  await page.click('.actions a', 'Open the application');
  await is('and the application', hash, '#/overview');
  await page.go('#/');
  await page.click('.actions a', 'Start the guided demo');
  await is('the main call to action starts a demonstration', hash, '#/demos/pnr-308');
});

await run('Guided demonstration PNR-308', async () => {
  await page.go('#/demos/pnr-308');
  await includes('provenance strip', '.prov', 'not LLM results');
  await includes('starts at the business problem', '.stepper [aria-current=step]', 'Business problem');
  await is('back is off on the first step', `document.querySelector('.walk-nav button').disabled`, true);
  await page.click('.walk-nav button', 'Next');
  await includes('the source line is quoted', '.walk-proof', 'was entered later from memory');
  await page.click('.walk-nav button', 'Next');
  await is('the step is in the link', `${hash}.includes('step=3')`, true);
  await includes('record and model are side by side', '.walk-proof .shift', 'Missing');
  await page.reload();
  await includes('a reload keeps the step', '.stepper [aria-current=step]', 'The control');
  await page.click('.walk-nav button', 'Next');
  await includes('ends with the outcome', '.walk-proof', 'Escalate to a person');
  await is('every exhibit states its origin', `[...document.querySelectorAll('.walk-proof figure')].every((f) => f.querySelector('figcaption').textContent.includes('Simulated'))`, true);
  await page.click('.walk-text a', 'Try the human review');
  await is('leads to the review of the same run', hash, '#/review/RUN-3bd4a74ee0f14472');
  await page.go('#/demos/pnr-308?step=2');
  await page.click('.walk-text a', 'Open the source line');
  await includes('leads to the exact line', '#sources [aria-current=location]', 'It may be wrong by one or two days.');
  await page.go('#/demos/pnr-308?step=99');
  await includes('a step that does not exist shows the first', '.walk-text .kicker', 'Step 1 of 4');
});

await run('Guided demonstration PNR-003', async () => {
  await page.go('#/demos/pnr-003?step=3');
  await includes('simulated', '.prov', 'not LLM results');
  await includes('the refused call is shown', '.refusals', 'record_assessment');
  await includes('with the failed check', '.walk-proof', 'but the ledger gives RECOMMEND_ACCEPT');
  await page.evaluate(`document.querySelector('.walk-nav .btn.primary').focus()`);
  await page.key('Enter');
  await includes('the keyboard moves to the outcome', '.walk-proof .answer .final', 'Stopped, no recommendation');
  await includes('a technical failure is not an escalation', '.walk-text', 'technical failure, not a business escalation');
  await page.click('.walk-nav a', 'Next demo');
  await is('leads on to the real run', hash, '#/demos/pnr-002');
});

await run('Guided demonstration PNR-002', async () => {
  await page.go('#/demos/pnr-002?step=2');
  await includes('real provenance strip', '.prov', 'language model produced these runs');
  await is('three recorded runs', `document.querySelectorAll('.run-cards li').length`, 3);
  await includes('measured usage', '.run-cards', '6,050 / 1,179 tokens');
  await page.click('.walk-nav button', 'Next');
  await is('four refused calls', `document.querySelectorAll('.refusals li').length`, 4);
  await is('without the model’s own words', `[...document.querySelectorAll('.refusals .pre')].some((e) => e.textContent.includes('explanation'))`, false);
  await page.click('.walk-nav button', 'Next');
  await includes('honest denominator', '.walk-text', '3 of 9 planned runs were executed');
  await includes('stated as recorded', '.walk-proof figcaption', 'Real LLM');
  await page.go('#/demos/nothing');
  await includes('unknown demonstration', 'main', 'There is no demonstration called nothing');
});

const figure = (id) => `document.querySelector('[data-result="${id}"]')?.textContent`;
await run('Business impact model', async () => {
  await page.go('#/impact');
  await is('default results', `[${figure('baseline')}, ${figure('savings')}, ${figure('opex')}, ${figure('net')}, ${figure('reduction')}, ${figure('payback')}, ${figure('roi')}]`,
    ['$625,000', '$250,000', '$80,000', '$170,000', '27.2%', '7.1 months', '70%']);
  await includes('labeled as illustrative', '.impact-grid', 'Illustrative');
  await is('seven drivers in the sensitivity view', `document.querySelectorAll('.tornado tbody tr').length`, 7);
  await is('the current assumptions are marked in the grid', `document.querySelector('.matrix-table td.current').textContent.startsWith('$170,000')`, true);
  await page.type('#assistedMinutes', '15');
  await is('no time saved means a loss', `[${figure('net')}, ${figure('payback')}, ${figure('roi')}]`, ['−$80,000', 'Never', '−180%']);
  await includes('and says so', '.note.warn', 'does not pay for itself');
  await page.type('#assistedMinutes', '-1');
  await includes('a negative time is refused', '#assistedMinutes-note', 'Cannot be negative');
  await includes('with no result shown', '.impact-grid .none', 'No result');
  await page.type('#assistedMinutes', '');
  await includes('an empty field is asked for', '#assistedMinutes-note', 'Enter a value');
  await page.click('button', 'Reset to the defaults');
  await is('reset restores the defaults', figure('net'), '$170,000');
  await page.type('#implementationCost', '0');
  await is('no one-time cost', `[${figure('payback')}, ${figure('roi')}]`, ['Immediate', 'Undefined']);
});

await run('Overview and drill-down', async () => {
  await page.go('#/overview');
  await includes('shows totals per currency', '.tiles', '€941.90');
  await includes('keeps currencies apart', '.tiles', 'plus $229.99. Currencies are not added up.');
  await includes('labels the data as simulated', '.prov', 'not LLM results');
  await page.click('.tiles a', '2');
  await is('the stopped tile opens the filtered queue', `location.hash.includes('result=stopped')`, true);
  await is('the queue shows the two stopped disputes', `${queueCases}.sort()`, ['DUP-002', 'PNR-003']);
  await page.click('.nav a[title="Overview"]');
  await page.select('select.select', 'real-qwen35-4b:A');
  await includes('switching to real runs changes the provenance strip', '.prov', 'language model produced these runs');
  await includes('real totals cover only the real dispute', '.tiles', 'of 1 dispute');
});

await run('Queue search, filters, ordering and routing', async () => {
  await page.go('#/disputes');
  await is('eight disputes, unknown deadline first', `[${queueCases}.length, ${queueCases}[0]]`, [8, 'SUB-303']);
  await page.type('input[type=search]', 'txn-9289a');
  await is('search by transaction ID', queueCases, ['PNR-308']);
  await page.type('input[type=search]', 'zzz');
  await includes('empty state names the search', 'section.panel', 'No dispute matches these filters');
  await page.click('button', 'Reset filters');
  await is('reset restores every dispute', `${queueCases}.length`, 8);
  await page.select('select[aria-label="Dispute type"]', 'CANCELLED_SUBSCRIPTION');
  await is('type filter', `${queueCases}.sort()`, ['SUB-001', 'SUB-101', 'SUB-303']);
  await page.select('select[aria-label="Dispute type"]', 'all');
  await page.click('.seg button', 'Recommendation ready');
  await is('result filter', `${queueCases}.sort()`, ['SUB-001']);
  await page.click('.seg button', 'All');
  await page.click('table.cards a', 'DUP-118');
  await is('a row routes to its own case', `location.hash.startsWith('#/disputes/DUP-118?run=')`, true);
  await includes('the case shown matches the link', 'main .crumb', 'DUP-118');
});

await run('Flagship investigation PNR-308', async () => {
  await page.go('#/disputes/PNR-308');
  await includes('verdict headline', '.verdict h2', 'the delivery time cannot be trusted');
  await is('the disputed requirement is selected', `document.querySelector('.req.on').dataset.req`, 'PNR-R3');
  await includes('record and model are shown side by side', '.req.on .shift', 'Satisfied');
  await includes('and the model result', '.req.on .shift', 'Missing');
  await page.click('.req.on .cite', 'EVD-9289-4 L6');
  await is('the citation opens its document', `document.querySelector('#sources [role=tab][aria-selected=true]').dataset.tab`, 'EVD-9289-4');
  await includes('at the exact line', '#sources [aria-current=location]', 'It may be wrong by one or two days.');
  await is('the line is in view', `(() => { const r = document.querySelector('#sources [aria-current=location]').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; })()`, true);
  await page.click('.req.on .cite', 'SEV-9289-3 occurred_at');
  await includes('a record citation marks the field', '#sources tr.hit', 'occurred_at');
  await page.click('.req .head-btn', 'PNR-R5');
  await is('selecting a requirement', `[document.querySelector('.req.on').dataset.req, location.hash.includes('req=PNR-R5')]`, ['PNR-R5', true]);
  await page.evaluate(`document.querySelector('#sources [role=tab][aria-selected=true]').focus()`);
  const before = await page.evaluate(`document.querySelector('#sources [role=tab][aria-selected=true]').dataset.tab`);
  await page.key('ArrowRight');
  await is('arrow keys move between source tabs', `document.querySelector('#sources [role=tab][aria-selected=true]').dataset.tab !== ${JSON.stringify(before)}`, true);
  await page.evaluate(`document.querySelector('.chron .pt[aria-label*="Label created"]').focus()`);
  await page.key('Enter');
  await includes('a chronology point works by keyboard', '.chronfoot', 'SEV-9289-1');
  await page.click('.chronfoot .cite', 'SEV-9289-1');
  await is('and opens its record', `document.querySelector('#sources [role=tab][aria-selected=true]').dataset.tab`, 'SEV-9289-1');
  await includes('the uncertain time is explained', '.chronfoot', 'It may be wrong by one or two days.');
  await is('real runs are unavailable, with a reason', `(() => { const b = [...document.querySelectorAll('[aria-label="Source of the run"] button')][1]; return [b.disabled, b.title.length > 10]; })()`, [true, true]);
  await is('the run picker lists the recorded runs', `document.querySelector('.controls select').options.length`, 1);
  await page.evaluate(`document.querySelector('[aria-label="Source of the run"] button').focus()`);
  await is('variants without a run are disabled', `[...document.querySelectorAll('[aria-label="Architecture"] button')].map((b) => b.disabled)`, [true, true, false]);
  await includes('raw proposal and result are separated', '.answer', 'Model proposed');
});

await run('Fail-safe and real runs', async () => {
  await page.select('.head select', 'PNR-003');
  await is('the case switcher routes by ID', `location.hash.startsWith('#/disputes/PNR-003')`, true);
  await includes('a stop is not an escalation', '.verdict h2', 'Stopped by fail-safe: the model’s answer contradicts the evidence');
  await includes('the refused ledger change stays visible', '.answer ~ ul', 'record_assessment');
  await page.go('#/disputes/PNR-002');
  await page.click('[aria-label="Source of the run"] button', 'Real LLM');
  await includes('real provenance', '.prov', 'language model produced these runs');
  await is('all three variants exist', `[...document.querySelectorAll('[aria-label="Architecture"] button')].map((b) => b.disabled)`, [false, false, false]);
  await page.click('[aria-label="Architecture"] button', 'A Single call');
  await includes('no ledger is stated, not faked', 'main', 'No ledger for this run');
  await includes('measured tokens', 'dl.kv', '6,050 / 1,179');
  await is('three real runs can be picked', `document.querySelector('.controls select').options.length`, 3);
  await page.evaluate(`document.querySelector('[aria-label="Architecture"] button').focus()`);
  await page.key('ArrowRight');
  await is('arrow keys move along the variant switch', `document.activeElement.textContent.startsWith('B')`, true);
  await includes('the raw answer is withheld and said to be', 'main', 'raw answer is not published');
  await is('and is not in the page', `[...document.querySelectorAll('details summary')].some((e) => e.textContent.includes('Raw model output'))`, false);
  await page.click('[aria-label="Architecture"] button', 'C Hybrid');
  await includes('the hybrid run stopped', '.verdict h2', 'Stopped by fail-safe');
});

await run('Human review', async () => {
  await page.go('#/disputes/PNR-308');
  await page.click('.verdict a.btn', 'Start review');
  await is('opens the review of the exact run', `location.hash`, '#/review/RUN-3bd4a74ee0f14472');
  await is('no decision is preselected and saving is off', `[document.querySelectorAll('input[name=decision]:checked').length, document.querySelector('form button[type=submit]').disabled]`, [0, true]);
  await page.click('summary', 'Show the whole source');
  await includes('opening evidence is tracked', 'main', 'Source opened');
  await page.click('input[value=REJECTED]');
  await is('a decision alone is not enough', `document.querySelector('form button[type=submit]').disabled`, true);
  await page.type('#why', 'The carrier note does not show a later delivery.');
  await is('a reason enables saving', `document.querySelector('form button[type=submit]').disabled`, false);
  await page.click('form button[type=submit]');
  await includes('history records it', 'main', 'The carrier note does not show a later delivery.');
  await is('the form is cleared', `[document.querySelector('#why').value, document.querySelectorAll('input[name=decision]:checked').length]`, ['', 0]);
  await page.reload();
  await includes('the review survives a reload', 'main', 'Rejected by analyst-1');
  await page.go('#/disputes');
  await includes('the queue shows it', 'table.cards', 'Rejected');
  await page.go('#/overview');
  await includes('the overview counts it', '.tiles', '7 of 8 disputes');
  await page.go('#/review/RUN-a3801a5d1f9943f5');
  await includes('a stopped run has no recommendation to confirm', 'form', 'Agree that a person must handle this');
  await page.go('#/about');
  await page.click('button', 'Reset demo reviews');
  await page.click('button', 'Delete them');
  await is('reset clears the stored reviews', `localStorage.getItem('disputeos.reviews.v1')`, '[]');
});

await run('Evaluation lab', async () => {
  await page.go('#/lab');
  await is('planned, executed, failed, not run', `[...document.querySelectorAll('.tiles .v')].map((e) => e.textContent)`, ['9', '3', '3', '6']);
  await includes('counts, with denominators', 'main', '6 of 7');
  await is('no percentage is computed', `/\\d%/.test([...document.querySelectorAll('table')].slice(1, 2).map((t) => t.textContent).join(''))`, false);
  await includes('the 9B model is not evaluated', 'main', 'Not evaluated');
  await includes('holdout totals', 'main', '48 synthetic cases: 30 core and 18 safety challenges');
  await includes('no ranking', 'main', 'No variant is ranked');
  await includes('formal semantic metrics are not available', 'main', 'No formal semantic evaluation exists');
  const finding = (id) => `document.querySelector('.exploratory [data-finding="${id}"]')?.textContent`;
  await is('exploratory findings, as counts', `[${finding('approval')}, ${finding('exact')}, ${finding('false')}, ${finding('claims')}, ${finding('rationale')}]`,
    ['68 of 72', '66 of 72', '2 of 42', '1 of 4 claims', 'All 5 rationale criteria']);
  await includes('the judge is not eligible', '.exploratory', 'NOT_ELIGIBLE');
  await includes('both false approvals were critical', '.exploratory', 'False approvals, both critical');
  await includes('the required notice is shown', '.exploratory .note', 'EXPLORATORY: an AI judge that did not meet the calibration targets');
  await includes('not supported is not called false', '.exploratory', 'does not mean the claim is false');
  await is('no percentage is computed from the findings', `/\\d%/.test(document.querySelector('.exploratory').textContent)`, false);
  await is('the findings are outside the measured results', `!!document.querySelector('.exploratory table')?.closest('.exploratory') && ![...document.querySelectorAll('.panel')].find((p) => p.textContent.startsWith('Measured results')).closest('.exploratory')`, true);
  await includes('the holdout is not evaluated', 'main', 'NOT_EVALUATED');
  await includes('and stated by the owner', 'main', 'Stated by the owner, not yet evaluated.');
  await page.select('.head select', 'simulated');
  await includes('simulated metrics are withheld', 'main', 'Withheld for simulated runs');
  await is('no semantic finding sits beside simulated figures', `document.querySelectorAll('.exploratory').length`, 0);
  await is('simulated coverage', `[...document.querySelectorAll('.tiles .v')].map((e) => e.textContent)`, ['8', '8', '2', '0']);
});

await run('Execution traces', async () => {
  await page.go('#/traces');
  await includes('opens a stopped run', 'dl.facts', 'PNR-003');
  await page.click('button.span.err', 'record_assessment');
  await includes('a refused call with its arguments', 'main', 'INVALID_ARGUMENTS');
  await includes('arguments are shown', '.pre', 'PNR-R3');
  await includes('no timing for scripted runs', '.trace', 'without a time axis');
  const step = await page.evaluate(`document.querySelector('button.span.on').dataset.span`);
  await page.key('ArrowDown');
  await is('arrow keys move between steps', `Number(document.querySelector('button.span.on').dataset.span)`, Number(step) + 1);
  await page.select('.head select', 'RUN-b18c4b17fd1a4d7a');
  await includes('real timing is shown', '.trace', 'measured start and duration');
  await page.click('button.span', 'Model call');
  await includes('token usage of a model call', 'main', '5,112');
  await page.click('button.span', 'Ledger update');
  await includes('ledger updates', 'main', 'PNR-R');
});

await run('Navigation', async () => {
  await page.go('#/disputes/DUP-118');
  await page.click('.nav a[title="Human review"]');
  await includes('human review opens the last visited dispute', 'main .head p', 'DUP-118');
  await page.click('.nav a[title="Investigation"]');
  await is('and investigation returns to it', `location.hash`, '#/disputes/DUP-118');
});

await run('Unavailable records', async () => {
  await page.go('#/disputes/PNR-999');
  await includes('unknown dispute', 'main h1', 'No dispute called PNR-999');
  await page.go('#/disputes/PNR-308?run=RUN-nothing');
  await includes('unknown run', 'main', 'There is no run RUN-nothing');
  await page.go('#/traces/RUN-nothing');
  await includes('unknown trace', 'main', 'There is no run RUN-nothing');
  await page.go('#/nowhere');
  await includes('unknown page', 'main h1', 'There is no such page');
});

const ROUTES = [
  '#/', '#/demos', '#/demos/pnr-308', '#/demos/pnr-308?step=3', '#/demos/pnr-003?step=2', '#/demos/pnr-002?step=2', '#/demos/pnr-002?step=3', '#/impact',
  '#/overview', '#/disputes', '#/disputes/PNR-308', '#/disputes/PNR-003', '#/disputes/SUB-101', '#/disputes/SUB-303', '#/disputes/DUP-001',
  '#/disputes/PNR-002?run=RUN-216ed91bbbee455f', '#/disputes/PNR-002?run=RUN-b18c4b17fd1a4d7a', '#/review', '#/review/RUN-a3801a5d1f9943f5',
  '#/lab', '#/lab?source=simulated', '#/traces', '#/traces/RUN-b18c4b17fd1a4d7a', '#/about',
];

for (const [width, height, mobile] of [[1440, 900, false], [1280, 800, false], [820, 1180, false], [390, 844, true], [320, 700, true]]) {
  await run(`Layout at ${width} px`, async () => {
    await page.viewport(width, height, mobile);
    for (const route of ROUTES) {
      await page.go(route);
      const found = await page.evaluate(`(() => {
        const limit = document.documentElement.clientWidth;
        const inScroller = (e) => { for (let p = e.parentElement; p; p = p.parentElement) { const s = getComputedStyle(p); if (/(auto|scroll|hidden)/.test(s.overflowX) && p !== document.body) return true; } return false; };
        const wide = [...document.querySelectorAll('main *, .prov *, nav *')].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.right > limit + 1 && !inScroller(e); }).slice(0, 3).map((e) => e.tagName + '.' + e.className + ' ' + e.textContent.slice(0, 40));
        return { overflow: document.documentElement.scrollWidth - limit, wide };
      })()`);
      check(`${route}: no horizontal scrolling or clipping`, found.overflow <= 0 && !found.wide.length, found);
    }
  });
}

await run('Names, structure and touch targets', async () => {
  await page.viewport(1440, 900);
  for (const route of ROUTES) {
    await page.go(route);
    const found = await page.evaluate(`(() => {
      const name = (e) => (e.getAttribute('aria-label') || e.textContent || e.getAttribute('title') || (e.labels && e.labels[0]?.textContent) || '').trim();
      const unnamed = [...document.querySelectorAll('a[href], button, input, select, textarea, summary, [role=button]')].filter((e) => !name(e)).map((e) => e.outerHTML.slice(0, 80));
      const ids = [...document.querySelectorAll('[id]')].map((e) => e.id);
      const duplicate = ids.filter((v, i) => ids.indexOf(v) !== i);
      const nested = document.querySelectorAll('button button, a button, button a, [role=button] button').length;
      return { unnamed, duplicate, nested, h1: document.querySelectorAll('h1').length };
    })()`);
    check(`${route}: controls named, ids unique, one h1, nothing nested`, !found.unnamed.length && !found.duplicate.length && !found.nested && found.h1 === 1, found);
  }
  await page.viewport(390, 844, true);
  for (const route of ['#/', '#/demos/pnr-308', '#/impact', '#/disputes', '#/disputes/PNR-308', '#/review']) {
    await page.go(route);
    const small = await page.evaluate(`[...document.querySelectorAll('nav a, .btn, .seg button, .srcbar button, .stepper button, select, input[type=search], input[type=number]')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.height < 40 && !e.classList.contains('quiet'); }).map((e) => e.textContent.trim().slice(0, 30) + ' ' + Math.round(e.getBoundingClientRect().height))`);
    check(`${route}: main controls are at least 40 px high on a phone`, !small.length, small);
  }
});

journey = 'Console';
check('no console error, warning, exception or policy violation', !page.errors.length, page.errors.slice(0, 5));

await page.close();
server.close();

const failed = results.filter((r) => !r.ok);
writeFileSync(new URL('results.json', import.meta.url), JSON.stringify({ ran: new Date().toISOString(), checks: results.length, failed: failed.length, results }, null, 1) + '\n');
for (const f of failed) console.log(`FAIL [${f.journey}] ${f.name}: ${JSON.stringify(f.detail)}`);
console.log(`${results.length - failed.length} of ${results.length} checks passed`);
process.exitCode = failed.length ? 1 : 0;
