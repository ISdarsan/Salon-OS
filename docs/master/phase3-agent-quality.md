# Phase 3: agent quality (final build)

Status of each item in the final prompt, from the code and the earlier reports. Nothing here was re-measured on a live model in this run unless stated.

| Item | Status | Where |
|---|---|---|
| 3.1 Why live runs gave zero drafts; gemma3:4b against llama3.1:8b on the same synthetic cases | **Done earlier (Phase A1), not redone.** Causes: a stale recording, draft field order and unclear task text (code, fixed), plus a model limit. Same six synthetic cases: draft rate 2 of 6 for gemma3:4b and 5 of 6 for llama3.1:8b; latency 3.6-9.1 s against 8.9-19.7 s; no draft failed validation. The tool records the tier really used (the RAM guard once hid a downgrade). | `draft-diagnosis.md`, D-085, `backend/scripts/draft_diagnosis.py` |
| 3.2 Cross-agent conflicts (reassignment against leave or a clashing booking; reorder against the limit) | **Done earlier (Phase A2), not redone.** Proven in tests and one live run. | D-087, `live-a2-conflicts.json` |
| 3.3 Events open and run cases automatically through the worker; approvals manual | **Built in this run.** Before this, the worker opened cases but a person had to press start. Now `auto_start` starts them as the branch Manager (D-089). Tested: one worker cycle takes an S3 event to a `ready` case with proposals still waiting, audited; the kill switch, a disabled Orchestrator and a branch with no active Manager each leave the case open. 3 tests pass. | `tests/test_scenarios_auto.py` |
| 3.4 Manager branch margin view (revenue and material cost, no payroll); upload quota defaults kept; reorder limit unset | **Done earlier, not redone.** Report `financial-materials-margin`; quota defaults unchanged (D-082); reorder limit still unset (D-080). | D-086 |

Not measured in this run: live model draft rate through the new automatic path (the engine and the worker do not change what the model is asked); a live run of the graph engine against the local model (the scenario tests use the recorded stand-in).
