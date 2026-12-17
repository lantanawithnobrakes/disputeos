# Payment ledger export

Synthetic demo document EVD-5460-2, recorded 2026-11-18T08:30:00Z

Scope: all events on TXN-5460A and TXN-5460B up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-5460-1 | 2026-11-14T21:08:52Z | AUTHORIZATION | TXN-5460B | ORD-5460 | 89.99 USD | - |
| PEV-5460-2 | 2026-11-14T21:09:30Z | AUTHORIZATION | TXN-5460A | ORD-5460 | 89.99 USD | - |
| PEV-5460-3 | 2026-11-14T21:09:33Z | CAPTURE | TXN-5460A | ORD-5460 | 89.99 USD | PEV-5460-2 |
| PEV-5460-4 | 2026-11-16T02:00:00Z | SETTLEMENT | TXN-5460A | ORD-5460 | 89.99 USD | PEV-5460-3 |

Refund entries: none
Release of the TXN-5460B authorization: not reported
