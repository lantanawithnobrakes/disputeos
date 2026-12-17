# Payment ledger export

Synthetic demo document EVD-3271-1, recorded 2026-04-17T10:17:00Z

Transactions: TXN-3271A. Complete up to the recorded time.

event=PEV-3271-1 time=2026-03-31T10:13:06Z type=AUTHORIZATION transaction=TXN-3271A order=ORD-3271 amount=315.00 EUR related=-
event=PEV-3271-2 time=2026-03-31T10:13:12Z type=CAPTURE transaction=TXN-3271A order=ORD-3271 amount=315.00 EUR related=PEV-3271-1
event=PEV-3271-3 time=2026-04-02T02:10:00Z type=SETTLEMENT transaction=TXN-3271A order=ORD-3271 amount=315.00 EUR related=PEV-3271-2

No refund is recorded up to the export time
