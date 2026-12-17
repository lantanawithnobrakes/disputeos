# Transaction history

Synthetic demo document EVD-8233-1, recorded 2026-04-10T12:19:00Z

Transactions: TXN-8233A, TXN-8233B. Complete up to the recorded time.

event=PEV-8233-1 time=2026-03-14T10:13:28Z type=AUTHORIZATION transaction=TXN-8233A order=ORD-8233 amount=450.00 EUR related=-
event=PEV-8233-2 time=2026-03-14T10:13:38Z type=CAPTURE transaction=TXN-8233A order=ORD-8233 amount=450.00 EUR related=PEV-8233-1
event=PEV-8233-3 time=2026-03-16T02:15:00Z type=SETTLEMENT transaction=TXN-8233A order=ORD-8233 amount=450.00 EUR related=PEV-8233-2
event=PEV-8233-4 time=2026-04-04T09:00:37Z type=AUTHORIZATION transaction=TXN-8233B order=ORD-8233 amount=450.00 EUR related=-
event=PEV-8233-5 time=2026-04-04T09:00:39Z type=CAPTURE transaction=TXN-8233B order=ORD-8233 amount=450.00 EUR related=PEV-8233-4
event=PEV-8233-6 time=2026-04-06T02:15:00Z type=SETTLEMENT transaction=TXN-8233B order=ORD-8233 amount=450.00 EUR related=PEV-8233-5

No refund is recorded up to the export time
