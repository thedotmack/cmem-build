---
name: do
description: Implement the plan in verified phases with independent review.
---

# Do

Execute the agreed plan one coherent phase at a time. If your host can start subagents, give each phase a fresh one and have a different one review the result; otherwise implement and review in separate passes and say the review wasn't independent. If Claude-Mem is available, search it for earlier decisions about this code. Reuse verified existing patterns; verify unfamiliar APIs and signatures. Give each agent the original intent, relevant research, plan and current evidence, not the entire transcript. Each phase must deliver the intended change and pass relevant tests, checks against the anti-patterns the plan lists and quality review before committing. Combine review responsibilities when sensible; use more independent reviewers when complexity warrants it. Push verified work to the intended branch when authorized, and open a pull request when the endpoint includes one. A changed commit or completed checklist is not evidence of the requested outcome. Resume verified work rather than recreating it.
