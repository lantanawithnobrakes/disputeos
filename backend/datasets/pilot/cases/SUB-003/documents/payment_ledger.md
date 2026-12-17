# Payment ledger export

Synthetic demo document EVD-6190-2, recorded 2026-10-26T08:15:00Z

Scope: all events on TXN-6190C up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-6190-1 | 2026-10-15T08:00:00Z | AUTHORIZATION | TXN-6190C | - | 119.00 EUR | - |
| PEV-6190-2 | 2026-10-15T08:00:03Z | CAPTURE | TXN-6190C | - | 119.00 EUR | PEV-6190-1 |
| PEV-6190-3 | 2026-10-16T02:00:00Z | SETTLEMENT | TXN-6190C | - | 119.00 EUR | PEV-6190-2 |

Refund entries: none
