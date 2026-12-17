# Payment ledger export

Synthetic demo document EVD-4688-2, recorded 2026-11-11T08:15:00Z

Scope: all events on TXN-4688A up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-4688-1 | 2026-10-20T20:01:28Z | AUTHORIZATION | TXN-4688A | ORD-4688 | 134.00 USD | - |
| PEV-4688-2 | 2026-10-21T10:00:00Z | CAPTURE | TXN-4688A | ORD-4688 | 134.00 USD | PEV-4688-1 |
| PEV-4688-3 | 2026-10-22T02:15:00Z | SETTLEMENT | TXN-4688A | ORD-4688 | 134.00 USD | PEV-4688-2 |

Refund entries: none
