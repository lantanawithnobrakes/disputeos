# Traces in Arize Phoenix

Optional. Runs are saved and can be read without it (`disputeos show-trace`). Phoenix is a local, open-source viewer
for agent traces.

## Look at a run

Install Phoenix in its own environment. It has many dependencies (about 750 MB) that this project does not need.

```bash
python3.12 -m venv .venv-phoenix
.venv-phoenix/bin/python -m pip install "arize-phoenix==23.0.0"
PHOENIX_TELEMETRY_ENABLED=false PHOENIX_HOST=127.0.0.1 .venv-phoenix/bin/phoenix serve
```

In a second terminal, with this project's environment active:

```bash
disputeos export-traces evaluations/examples/variant_c_scripted_scenarios --send
```

Open `http://127.0.0.1:6006` and choose the project `disputeos-simulated`. Phoenix keeps its data in `~/.phoenix`
unless `PHOENIX_WORKING_DIR` names another folder.

## Without a server

```bash
disputeos export-traces evaluations/examples/variant_c_scripted_scenarios --out traces.json
```

This writes OpenTelemetry JSON and needs no extra package. An example is in
[`evaluations/examples/exports`](../evaluations/examples/exports).

## What is exported

| Step of a run | Kind in Phoenix | Main content |
|---|---|---|
| Run | Agent | Variant, case, result, why it stopped, who decided, hashes, `SIMULATED` or `REAL_LLM` |
| Model call | LLM | Model, turn, attempt, error, duration, tokens, estimated cost |
| Tool call | Tool | Name, arguments, error, size and record IDs of the result |
| Assessment | Chain | Requirement, status before and after, by code or by the model, sources |
| Validation | Guardrail | Problems found |
| Decision | Chain | Codes, the model's action and the final action |

Never exported: prompts, raw answers, tool results, reasoning, credentials and provider error text. Tool arguments can
contain short quotes from case documents, which are synthetic here.

- **Simulated and real runs** go to the projects `disputeos-simulated` and `disputeos-real_llm`.
- **Only this computer.** `--send` refuses any other address.
- **Cost.** Phoenix shows a cost from its own price list and 0 USD for the fake models. Our estimate is in the
  attribute `llm.cost.total`.
- **Order.** Each step is exported one microsecond later per position, so that steps of the same millisecond stay in
  order.

Checked on 2026-12-16 with Phoenix 23.0.0: the scripted runs published then (nine runs, 122 steps) arrived and were read back through
its API.
