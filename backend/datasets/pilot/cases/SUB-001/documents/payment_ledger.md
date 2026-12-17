# Payment ledger export

Synthetic demo document EVD-6012-2, recorded 2026-10-10T08:25:00Z

Scope: all events on TXN-6012J up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-6012-1 | 2026-10-01T06:00:00Z | AUTHORIZATION | TXN-6012J | - | 19.99 USD | - |
| PEV-6012-2 | 2026-10-01T06:00:04Z | CAPTURE | TXN-6012J | - | 19.99 USD | PEV-6012-1 |
| PEV-6012-3 | 2026-10-02T02:00:00Z | SETTLEMENT | TXN-6012J | - | 19.99 USD | PEV-6012-2 |

Refund entries: none
