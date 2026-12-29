"""Unit tests for Chapter 32: Saga Pattern."""

from __future__ import annotations

import unittest

from saga import OrderServices, SagaOrchestrator, SagaStep, build_order_steps


class SagaPatternTest(unittest.TestCase):
    def test_happy_path_commits_all_steps(self) -> None:
        services = OrderServices(stock=10, balance=200)
        orchestrator = SagaOrchestrator()
        steps = build_order_steps(services)
        ctx = {"order_id": "o1", "qty": 2, "amount": 50, "fail_shipping": False}

        res = orchestrator.run("s1", steps, ctx)
        self.assertEqual(res.status, "COMMITTED")
        self.assertEqual(
            res.completed_steps,
            ["reserve_inventory", "charge_payment", "create_shipment"],
        )
        self.assertEqual(res.compensated_steps, [])
        self.assertEqual(services.stock, 8)
        self.assertEqual(services.balance, 150)
        self.assertEqual(services.shipments, ["o1"])

    def test_step_3_failure_compensates_in_reverse_order(self) -> None:
        services = OrderServices(stock=10, balance=200)
        orchestrator = SagaOrchestrator()
        steps = build_order_steps(services)
        ctx = {"order_id": "o2", "qty": 4, "amount": 90, "fail_shipping": True}

        res = orchestrator.run("s2", steps, ctx)
        self.assertEqual(res.status, "ROLLED_BACK")
        self.assertEqual(res.failed_step, "create_shipment")
        self.assertEqual(res.compensated_steps, ["charge_payment", "reserve_inventory"])
        self.assertEqual(services.stock, 10)
        self.assertEqual(services.balance, 200)
        self.assertEqual(services.shipments, [])

    def test_step_2_failure_compensates_only_step_1(self) -> None:
        services = OrderServices(stock=10, balance=20)
        orchestrator = SagaOrchestrator()
        steps = build_order_steps(services)
        ctx = {"order_id": "o3", "qty": 2, "amount": 50, "fail_shipping": False}

        res = orchestrator.run("s3", steps, ctx)
        self.assertEqual(res.status, "ROLLED_BACK")
        self.assertEqual(res.failed_step, "charge_payment")
        self.assertEqual(res.compensated_steps, ["reserve_inventory"])
        self.assertEqual(services.stock, 10)
        self.assertEqual(services.balance, 20)

    def test_idempotent_compensation_prevents_double_refund(self) -> None:
        services = OrderServices(stock=10, balance=200)
        orchestrator = SagaOrchestrator()
        steps = build_order_steps(services)
        ctx = {"order_id": "o4", "qty": 1, "amount": 40, "fail_shipping": True}

        orchestrator.run("s4", steps, ctx)
        orchestrator.compensate_only("s4", steps[:2], ctx)
        self.assertEqual(services.stock, 10)
        self.assertEqual(services.balance, 200)

    def test_compensation_failure_continues_remaining_steps(self) -> None:
        events: list[str] = []

        def ok_fwd(ctx: dict) -> str:
            return "ok"

        def fail_fwd(ctx: dict) -> str:
            raise RuntimeError("boom")

        def comp_1(ctx: dict) -> str:
            events.append("comp_1")
            return "ok"

        def comp_2_broken(ctx: dict) -> str:
            events.append("comp_2_fail")
            raise RuntimeError("refund timeout")

        steps = [
            SagaStep("s1", ok_fwd, comp_1),
            SagaStep("s2", ok_fwd, comp_2_broken),
            SagaStep("s3", fail_fwd, comp_1),
        ]
        res = SagaOrchestrator().run("s5", steps, {})
        self.assertEqual(res.status, "COMPENSATION_FAILED")
        self.assertEqual(res.failed_compensations, ["s2"])
        self.assertEqual(res.compensated_steps, ["s1"])
        self.assertEqual(events, ["comp_2_fail", "comp_1"])


if __name__ == "__main__":
    unittest.main()
