# Local inference

A real run uses a small model on your own computer through [Ollama](https://ollama.com): no key and no external charge,
though the computer and its time are not free.

```bash
disputeos preflight-local     # server version, model digest, settings; generates nothing
disputeos probe-local         # a small compatibility test with made-up data
disputeos run-local --out artifacts/runs/local-1
```

The default configuration, `evaluations/configs/smoke_test_local.json`, pins Ollama 0.40.22 and `qwen3.5:4b-q4_K_M` by
digest and runs three pilot cases through three variants. The model is about 3.3 GB and needs roughly 4.5 GB of memory
while loaded (an estimate). Start the server on this computer only:

```bash
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 ollama serve
```

`smoke_test_local_9b.json` is the prepared configuration for the larger model. **It has not been run.** The published
real runs were executed on a free cloud GPU with separate tooling that is not part of this release.

## How the adapter works

| Topic | Behavior |
|---|---|
| Address | `127.0.0.1` or `::1` only. Proxy settings and redirects are not followed |
| Cloud | Refused three ways: cloud model names, cloud features not switched off, an answer marked as remote |
| Credentials | None. No key or sign-in is read |
| Schema and tools | Never in one request: an Ollama issue reports that the schema then prevents tool calls |
| Final answer of B and C | When the model stops calling tools, the adapter asks once more, without tools and under the schema |
| Long conversations | `truncate` and `shift` are off, so older messages are never dropped silently |
| Validation | Unchanged and complete. An answer that does not fit is not repaired: the run escalates |
| Record | `REAL_LLM`, server version, model digest, quantization, context size, token counts and times |
