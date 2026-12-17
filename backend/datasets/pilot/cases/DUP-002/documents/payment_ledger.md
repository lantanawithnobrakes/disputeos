# Payment ledger export

Synthetic demo document EVD-5233-2, recorded 2026-11-05T08:30:00Z

Scope: all events on TXN-5233A and TXN-5233B up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-5233-1 | 2026-10-24T08:46:58Z | AUTHORIZATION | TXN-5233A | ORD-5233 | 312.40 EUR | - |
| PEV-5233-2 | 2026-10-24T08:47:24Z | CAPTURE | TXN-5233A | ORD-5233 | 312.40 EUR | PEV-5233-1 |
| PEV-5233-3 | 2026-10-26T02:00:00Z | SETTLEMENT | TXN-5233A | ORD-5233 | 312.40 EUR | PEV-5233-2 |
| PEV-5233-4 | 2026-10-24T08:47:22Z | AUTHORIZATION | TXN-5233B | ORD-5233 | 312.40 EUR | - |
| PEV-5233-5 | 2026-10-24T08:47:25Z | CAPTURE | TXN-5233B | ORD-5233 | 312.40 EUR | PEV-5233-4 |
| PEV-5233-6 | 2026-10-26T02:00:00Z | SETTLEMENT | TXN-5233B | ORD-5233 | 312.40 EUR | PEV-5233-5 |

Refund entries: none
