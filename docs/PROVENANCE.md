# Provenance

The stage skills adapt the existing `thedotmack/claude-mem` build flow, inspected on December 13, 2026. The following upstream Git blob IDs identify the reviewed inputs (not the new files):

| Skill | Git blob |
|---|---|
| make-plan | 2e26d6a7f3c828bca92ca9639a85eb9fa6d2501b |
| do | c0171ec5626b639cf57ecf45a8dc1e4c702555e5 |
| babysit | 850bef67b894cf429213968cc3049777e80b81ea |
| release | 7c3bc883a6b1ebb1117ffa061f77b0cc01ff1ed8 |
| build | 4d58829df345ce7c285bcc2def973168ee7f427a |
| build-and-release | 30cb34875bb33e773f6ec8663f04b5868841eb11 |
| version-bump | 4f9878f9bfac7036dfdda7e87da053558692d4aa |
| childhood | 909dd298c7e72528339d1b86906c22e38622299e |

Upstream: https://github.com/thedotmack/claude-mem/tree/main/plugin/skills

The design is also derived from the founder's Prompt Designer and Prompt Intelligence skills and the December 13 build-flow retrospective, which is not published. That retrospective was a proposal: historical exact prompt versions were not recovered, so its causal hypotheses are not proven. New source uses concise adaptations rather than importing repo-specific release commands. Existing native `version-bump` remains specific to upstream Claude-Mem. `build` and `build-and-release` are subsumed by the endpoint setting of `cmem-build`.
