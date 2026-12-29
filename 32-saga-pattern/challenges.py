"""Challenges for Chapter 32: Saga Pattern.

Run `python challenges.py` to test your solutions.
"""

from __future__ import annotations

import unittest

from saga import SagaOrchestrator, SagaStep


class ChallengeTest(unittest.TestCase):
    def test_step_max_retries_recovers_transient_failure(self) -> None:
        """Challenge 1: add `max_retries` to SagaStep so transient forward failures
        retry before triggering compensation."""
        attempts = {"count": 0}

        def flaky(ctx: dict) -> str:
            attempts["count"] += 1
            if attempts["count"] < 2:
                raise RuntimeError("transient network error")
            return "ok"

        step = SagaStep("flaky", flaky, lambda ctx: "undo", max_retries=2)
        res = SagaOrchestrator().run("c1", [step], {})
        self.assertEqual(res.status, "COMMITTED")
        self.assertEqual(attempts["count"], 2)

    def test_orchestrator_resume_continues_from_checkpoint(self) -> None:
        """Challenge 2: add `resume(saga_id, steps, context)` to SagaOrchestrator
        to skip already-completed steps and finish remaining work."""
        orch = SagaOrchestrator()
        self.assertTrue(
            hasattr(orch, "resume"),
            "SagaOrchestrator needs a `resume` method",
        )
        calls: list[str] = []
        steps = [
            SagaStep("s1", lambda ctx: calls.append("s1") or "ok", lambda ctx: "u1"),
            SagaStep("s2", lambda ctx: calls.append("s2") or "ok", lambda ctx: "u2"),
        ]
        orch._applied_keys.add("c2:fwd:s1")
        res = orch.resume("c2", steps, {})
        self.assertEqual(res.status, "COMMITTED")
        self.assertEqual(calls, ["s2"])


if __name__ == "__main__":
    unittest.main()
