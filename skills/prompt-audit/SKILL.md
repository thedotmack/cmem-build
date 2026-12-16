---
name: prompt-audit
description: Audit instruction interactions and likely behavior without rewriting by default.
---

# Prompt Audit

Try following the draft literally. Could every step succeed while the human's request remains unmet? Could it require work beyond what they authorized? Check the weakest example the draft would accept. Flag the specific wording that lets it pass. Judge an intermediate step by what it contributes to the next one.

Identify each substantive instruction's intended behavior, possible second-order effects, and interactions with other instructions. Compare against the actual human objective and observed outcomes when available. Distinguish instructions from access, capability and execution problems. Focus on consequential drift, overprompting, circular behavior, proxy completion and premature delivery; do not invent likelihood percentages or force an edit. Provide evidence, uncertainty and the smallest useful change for Prompt Designer to consider.
