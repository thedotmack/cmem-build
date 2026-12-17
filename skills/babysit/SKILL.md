---
name: babysit
description: Follow a pull request through actionable review and CI.
---

# Babysit

Identify the exact PR, head and base. Inspect required checks, mergeability, review decision, comments and all unresolved review threads, including paginated results. Verify findings against the current head, fix real issues, run relevant checks and push focused changes. Resolve threads only when genuinely addressed. Prefer supported notifications or watch mechanisms; use bounded external CI status checks if necessary, not an endless loop. Finish only with acceptable review status and required checks, or an explicit repository-authorized exception, with no unresolved actionable findings. If review or checks are still pending after a bounded wait, stop and report them. Report inaccessible checks, pending review, exact head and next action. Do not merge merely because this skill was invoked.
