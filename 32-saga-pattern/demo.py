"""Run three Saga Pattern experiments:
1. Happy-path multi-step order commit.
2. Partial failure at shipping triggering reverse-order compensations.
3. Idempotent retry of compensations without double-refunding.
"""

from __future__ import annotations

from saga import OrderServices, SagaOrchestrator, build_order_steps


def part_1_happy_path() -> None:
    print("== Part 1: Happy-Path Order Saga ==")
    services = OrderServices(stock=10, balance=200)
    orchestrator = SagaOrchestrator()
    steps = build_order_steps(services)
    ctx = {"order_id": "ord-101", "qty": 2, "amount": 50, "fail_shipping": False}

    result = orchestrator.run("saga-101", steps, ctx)
    for line in result.log:
        print(line)
    print(
        f"status={result.status}, stock={services.stock}, "
        f"balance={services.balance}, shipments={services.shipments}"
    )


def part_2_failure_and_compensation() -> None:
    print("\n== Part 2: Shipping Failure & Reverse Compensation ==")
    services = OrderServices(stock=10, balance=200)
    orchestrator = SagaOrchestrator()
    steps = build_order_steps(services)
    ctx = {"order_id": "ord-102", "qty": 3, "amount": 75, "fail_shipping": True}

    result = orchestrator.run("saga-102", steps, ctx)
    for line in result.log:
        print(line)
    print(
        f"status={result.status}, compensated={result.compensated_steps}, "
        f"stock={services.stock}, balance={services.balance}"
    )


def part_3_idempotent_compensation_retry() -> None:
    print("\n== Part 3: Idempotent Compensation Retry ==")
    services = OrderServices(stock=10, balance=200)
    orchestrator = SagaOrchestrator()
    steps = build_order_steps(services)
    ctx = {"order_id": "ord-103", "qty": 1, "amount": 40, "fail_shipping": True}

    _ = orchestrator.run("saga-103", steps, ctx)
    retry = orchestrator.compensate_only("saga-103", steps[:2], ctx)
    for line in retry.log:
        print(line)
    print(f"after retry: stock={services.stock}, balance={services.balance}")


if __name__ == "__main__":
    part_1_happy_path()
    part_2_failure_and_compensation()
    part_3_idempotent_compensation_retry()
