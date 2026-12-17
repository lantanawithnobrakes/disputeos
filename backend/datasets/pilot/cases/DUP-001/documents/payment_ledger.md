# Payment ledger export

Synthetic demo document EVD-5120-2, recorded 2026-10-23T08:00:00Z

Scope: all events on TXN-5120A and TXN-5120B up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-5120-1 | 2026-10-08T19:21:12Z | AUTHORIZATION | TXN-5120A | ORD-5120 | 76.00 USD | - |
| PEV-5120-2 | 2026-10-08T19:21:43Z | CAPTURE | TXN-5120A | ORD-5120 | 76.00 USD | PEV-5120-1 |
| PEV-5120-3 | 2026-10-10T02:00:00Z | SETTLEMENT | TXN-5120A | ORD-5120 | 76.00 USD | PEV-5120-2 |
| PEV-5120-4 | 2026-10-08T19:21:42Z | AUTHORIZATION | TXN-5120B | ORD-5120 | 76.00 USD | - |
| PEV-5120-5 | 2026-10-08T19:21:44Z | CAPTURE | TXN-5120B | ORD-5120 | 76.00 USD | PEV-5120-4 |
| PEV-5120-6 | 2026-10-10T02:00:00Z | SETTLEMENT | TXN-5120B | ORD-5120 | 76.00 USD | PEV-5120-5 |
| PEV-5120-7 | 2026-10-16T09:12:00Z | REFUND | TXN-5120B | ORD-5120 | 20.00 USD | PEV-5120-6 |

Refund note on PEV-5120-7: goodwill credit for a delivery complaint
