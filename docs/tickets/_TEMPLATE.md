# T-<nnn> — <short title>

- **Milestone:** J<n> (see `docs/CONTEXT.md` §8)
- **Assignee:** Claude subagent | Codex | Antigravity (user) | Claude (orchestrator)
- **Branch / worktree:** `t<nnn>-<slug>`
- **Status:** todo | in progress | review | done

## Goal
One or two sentences: what exists when this is done.

## Context
Links to CONTEXT.md sections, prior code to port (e.g. `../Phosphate_Detection_/src/recalage.py::correlation_de_phase`).

## Files allowed to change
- `backend/geocore/...`
- `backend/tests/unit/...`

## Interface to respect
```python
def example(reference: np.ndarray, moving: np.ndarray, *, fc: float = 0.15) -> ShiftResult: ...
```

## Acceptance criteria
- [ ] …
- [ ] Offline tests added and passing
- [ ] Lint clean

## Test command
```powershell
pytest -q backend/tests/unit/test_<x>.py ; ruff check backend
```

## Notes (delegate fills in)
- Files changed:
- Commands run + result:
- Open questions:

## Review (orchestrator fills in)
- Diff read: yes/no · Tests re-run: result · Scientific rules §4 checked: yes/no · Decision: merge / changes requested
