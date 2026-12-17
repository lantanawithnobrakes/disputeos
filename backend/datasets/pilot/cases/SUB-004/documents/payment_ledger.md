# Payment ledger export

Synthetic demo document EVD-6244-2, recorded 2026-10-30T08:15:00Z

Scope: all events on TXN-6244H up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-6244-1 | 2026-10-10T07:00:00Z | AUTHORIZATION | TXN-6244H | - | 34.00 USD | - |
| PEV-6244-2 | 2026-10-10T07:00:03Z | CAPTURE | TXN-6244H | - | 34.00 USD | PEV-6244-1 |
| PEV-6244-3 | 2026-10-11T02:00:00Z | SETTLEMENT | TXN-6244H | - | 34.00 USD | PEV-6244-2 |

Refund entries: none
