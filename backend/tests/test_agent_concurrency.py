"""Two requests racing for the same run: exactly one may execute it."""

import threading
import time
import uuid
from typing import Any

from app.core.errors import AppError
from app.services.agents import run_service as runs
from tests.agent_helpers import AG, as_person


def test_two_simultaneous_executions_of_one_run_run_the_agent_once(ag: AG) -> None:
    w = ag.world
    run_id = ag.create(w.manager_a1, "slow").json()["id"]
    outcomes: list[Any] = []

    def attempt() -> None:
        try:
            with as_person(ag.database, w.manager_a1) as (session, ctx):
                runs.execute_run(session, ctx, ag.registry, w.org_a, uuid.UUID(run_id))
            outcomes.append("ran")
        except AppError as exc:
            outcomes.append(exc.code)
        except Exception as exc:  # any other failure is a defect: record its type
            outcomes.append(type(exc).__name__)

    first = threading.Thread(target=attempt)
    second = threading.Thread(target=attempt)
    first.start()
    time.sleep(0.25)  # the first transaction is now inside the agent, still uncommitted
    second.start()
    first.join()
    second.join()

    assert sorted(outcomes) == ["invalid_run_transition", "ran"], outcomes
    assert ag.calls.executed == 1
    final = ag.api.get(w.manager_a1, f"/agent-runs/{run_id}").json()
    assert (final["status"], final["attempt"]) == ("completed", 1)
