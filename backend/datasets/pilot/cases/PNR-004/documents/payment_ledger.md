# Payment ledger export

Synthetic demo document EVD-4731-2, recorded 2026-11-14T09:30:00Z

Scope: all events on TXN-4731A up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-4731-1 | 2026-10-29T11:30:19Z | AUTHORIZATION | TXN-4731A | ORD-4731 | 58.90 USD | - |
| PEV-4731-2 | 2026-10-30T09:00:00Z | CAPTURE | TXN-4731A | ORD-4731 | 58.90 USD | PEV-4731-1 |
| PEV-4731-3 | 2026-10-31T02:05:00Z | SETTLEMENT | TXN-4731A | ORD-4731 | 58.90 USD | PEV-4731-2 |

Refund entries: none
