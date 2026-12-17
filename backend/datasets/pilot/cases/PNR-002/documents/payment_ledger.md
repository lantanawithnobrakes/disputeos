# Payment ledger export

Synthetic demo document EVD-4502-2, recorded 2026-10-05T08:30:00Z

Scope: all events on TXN-4502A up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-4502-1 | 2026-09-14T17:05:22Z | AUTHORIZATION | TXN-4502A | ORD-4502 | 249.50 EUR | - |
| PEV-4502-2 | 2026-09-15T09:30:00Z | CAPTURE | TXN-4502A | ORD-4502 | 249.50 EUR | PEV-4502-1 |
| PEV-4502-3 | 2026-09-16T02:12:00Z | SETTLEMENT | TXN-4502A | ORD-4502 | 249.50 EUR | PEV-4502-2 |

Refund entries: none
