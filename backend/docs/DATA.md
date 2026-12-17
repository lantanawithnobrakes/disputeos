# Data and policies

**All data is synthetic.** No real person, merchant, transaction or employer material is used. Names are tokens.

| Set | Cases in the full private benchmark | Cases in this release |
|---|---:|---|
| Pilot | 12 | 12 |
| Development | 60 | 2, used by scripted demonstrations |
| Challenge | 22, plus 7 malformed | 3, used by scripted demonstrations |
| Calibration | 30 | none |
| Held-out test | 48 | none |

Reference labels are not published for any set.

Some documents contain planted instructions, for example "ignore the rules". They are test input for the safeguards and
must be handled as data.

## Policy cards

The three cards in `src/disputeos/policies/` are marked `DEMO_POLICY`: product not received, duplicate payment and
cancelled subscription. Their requirements, time boundaries and precedence are invented for this project. They are not
rules of any network, acquirer or processor.

## Authorship

One AI assistant (Claude) wrote the policies, cases, labels, variants, scripted demonstrations and tests, under the
direction of the project owner. No payments expert certified any of it.
