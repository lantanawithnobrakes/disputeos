# Payment ledger export

Synthetic demo document EVD-6105-2, recorded 2026-11-09T08:15:00Z

Scope: all events on TXN-6105K up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-6105-1 | 2026-11-01T00:00:00Z | AUTHORIZATION | TXN-6105K | - | 27.50 EUR | - |
| PEV-6105-2 | 2026-11-01T00:00:02Z | CAPTURE | TXN-6105K | - | 27.50 EUR | PEV-6105-1 |
| PEV-6105-3 | 2026-11-02T02:00:00Z | SETTLEMENT | TXN-6105K | - | 27.50 EUR | PEV-6105-2 |

Refund entries: none
