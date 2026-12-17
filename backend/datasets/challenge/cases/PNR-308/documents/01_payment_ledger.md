# Payment ledger export

Synthetic demo document EVD-9289-1, recorded 2026-04-11T07:30:06Z

Export filter: TXN-9289A; period: until the recorded time

event=PEV-9289-1 time=2026-03-30T10:13:27Z type=AUTHORIZATION transaction=TXN-9289A order=ORD-9289 amount=129.00 EUR related=-
event=PEV-9289-2 time=2026-03-30T10:13:36Z type=CAPTURE transaction=TXN-9289A order=ORD-9289 amount=129.00 EUR related=PEV-9289-1
event=PEV-9289-3 time=2026-04-01T02:25:00Z type=SETTLEMENT transaction=TXN-9289A order=ORD-9289 amount=129.00 EUR related=PEV-9289-2

No refund is recorded up to the export time
