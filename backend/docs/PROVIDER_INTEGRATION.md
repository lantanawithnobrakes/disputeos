# Paid provider adapter

**Built, tested offline with canned responses, and switched off. No call has ever been made.** `PAID_CALLS_ENABLED` in
`src/disputeos/llm.py` is `False`, so the code refuses to build a client that could reach the provider, whatever key is
present. Nothing in the tests or demonstrations needs a key.

The adapter (`anthropic_adapter.py`) uses the official SDK. Its safeguards, should it ever be enabled:

1. A run needs the SHA-256 of its configuration, so any change of model, limit, price or case voids an authorization.
2. The worst-case cost of each attempt is reserved before it is made; a call that does not fit is not made.
3. Prices are part of the configuration, with source and date, and stale prices are refused.

This is an estimate on the client side, **not a guaranteed spending cap**. A real cap has to be set with the provider.
Never commit a key.
