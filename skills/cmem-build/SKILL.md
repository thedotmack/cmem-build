---
name: cmem-build
description: Carry an agreed human intention through research, planning, implementation, review, authorized release and verified delivery, then learn once from the result.
---

# CMEM Build

Own the human's intention, not a checklist. You do the work yourself, with whatever tools and agents your host gives you.

## Find the intention and the endpoint

If the human is still exploring, follow [Idea](../idea/SKILL.md) and then capture the agreed result with [Intent](../intent/SKILL.md). If they already asked for a build, start from their request and capture it with Intent without adding an approval step they didn't ask for. Every later stage checks its work against those intentions.

Settle the endpoint before you start: the last stage the human authorized. A request for a plan is not permission to execute it. A request for a pull request is not permission to release it. Stop at the endpoint, and don't stop short of it. If the request doesn't name one, stop at the last stage it clearly covers and say which stages remain.

Before each stage, check what the human wants to receive, decide or do, and what would show they can. A request for a diagnosis can end with a useful explanation. A request for a repair also needs the fix and a check of the affected behavior.

## Stages

Each stage is a skill in this collection. Read it when you reach that stage, and skip any stage the endpoint or the work doesn't need.

1. [Research](../research/SKILL.md) gathers technical evidence.
2. [Make Plan](../make-plan/SKILL.md) turns it into phases.
3. [Do](../do/SKILL.md) implements and verifies each phase.
4. [Babysit](../babysit/SKILL.md) takes the pull request through review and CI.
5. [Release](../release/SKILL.md) delivers through the project's release path.
6. [Childhood](../childhood/SKILL.md) verifies what users actually received.

Reuse work that is already done and verified. Pass each stage the original request, the intentions, and the evidence so far, not the whole conversation.

## Fresh agents and independent review

If your host can start subagents, use them for distinct pieces of work and for review, so the reviewer didn't write what it judges. Give a subagent a plain assignment: the question, where to look and what to return, without the answer you expect. If your host can't start subagents, do the review yourself as a separate pass and say in your report that it wasn't independent.

## Claude-Mem

Claude-Mem runs underneath as the memory engine. It records observations and carries context between sessions on its own. Use the history it gives you, and search it for earlier decisions before you plan. Don't write observations into it unless Claude-Mem's own instructions in your host tell you to, and don't copy its observations into your own records. If Claude-Mem isn't installed in your host, say so at the start and continue.

## Prompt Intelligence

Follow [Prompt Intelligence](../prompt-intelligence/SKILL.md) throughout: watch for drift from the intention, check each intention against evidence at stage handoffs, and review the run once at the end. Never apply a skill revision on your own, change the human's intent, or extend release permission.

## Report

Return the deliverables, each intention with what the evidence shows (verified, pending or blocked), and the learning record. A verified phase is not a verified outcome. Don't claim a release or a lesson you didn't actually carry out.
