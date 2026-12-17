# Payment ledger export

Synthetic demo document EVD-4417-2, recorded 2026-10-22T07:30:00Z

Scope: all events on TXN-4417A up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-4417-1 | 2026-10-05T10:12:41Z | AUTHORIZATION | TXN-4417A | ORD-4417 | 189.00 USD | - |
| PEV-4417-2 | 2026-10-06T08:00:12Z | CAPTURE | TXN-4417A | ORD-4417 | 189.00 USD | PEV-4417-1 |
| PEV-4417-3 | 2026-10-07T02:10:00Z | SETTLEMENT | TXN-4417A | ORD-4417 | 189.00 USD | PEV-4417-2 |

Refund entries: none
