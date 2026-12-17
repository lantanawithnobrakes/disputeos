# Payment ledger export

Synthetic demo document EVD-5307-3, recorded 2026-12-03T08:30:00Z

Scope: all events on TXN-5307A and TXN-5311A up to the recorded time

| Event | Time (UTC) | Type | Transaction | Order | Amount | Related |
|---|---|---|---|---|---|---|
| PEV-5307-1 | 2026-11-18T09:14:31Z | AUTHORIZATION | TXN-5307A | ORD-5307 | 45.00 USD | - |
| PEV-5307-2 | 2026-11-18T15:00:00Z | CAPTURE | TXN-5307A | ORD-5307 | 45.00 USD | PEV-5307-1 |
| PEV-5307-3 | 2026-11-20T02:00:00Z | SETTLEMENT | TXN-5307A | ORD-5307 | 45.00 USD | PEV-5307-2 |
| PEV-5307-4 | 2026-11-18T12:40:45Z | AUTHORIZATION | TXN-5311A | ORD-5311 | 45.00 USD | - |
| PEV-5307-5 | 2026-11-18T15:00:00Z | CAPTURE | TXN-5311A | ORD-5311 | 45.00 USD | PEV-5307-4 |
| PEV-5307-6 | 2026-11-20T02:00:00Z | SETTLEMENT | TXN-5311A | ORD-5311 | 45.00 USD | PEV-5307-5 |

Refund entries: none
