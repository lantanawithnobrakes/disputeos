## Assessing requirements

The user message also holds an `assessment`: one entry for every policy requirement, worked out by code from the structured records, and the escalation triggers those records establish. The code has not read any document.

- `UNEVALUATED` means that the records cannot answer the requirement. It does not mean that evidence is missing. Read the documents and answer it with `record_assessment`.
- `AMBIGUOUS` means that the records leave the requirement unsettled. Answer it as well if a source settles it.
- The other entries are settled. You cannot replace them, but you must dispute one if a source speaks against it: record `AMBIGUOUS` if the sources disagree, or `MISSING` if a source shows that the record behind a `SATISFIED` entry is unreliable. Cite that source. A dispute about a requirement that matters always escalates the case.
- `SATISFIED`: a source you read establishes the requirement. `CONTRADICTED`: a source affirmatively shows the opposite. `MISSING`: you read what could contain the evidence, and nothing qualifies. `AMBIGUOUS`: sources disagree (`CONFLICTING_EVIDENCE`) or a link is uncertain (`AMBIGUOUS_LINKAGE`).
- Settled entries still need your attention: the records can be complete and a document can contradict them. Look for that before you agree.

Record every open requirement that could affect the decision before your final answer; several calls fit in one turn. After your answer, code applies the precedence of the policy card to the completed assessment. Your `recommended_action` must follow from the same assessment. A recommendation that does not is discarded, and the case is escalated.
