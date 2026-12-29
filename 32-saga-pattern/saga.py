"""Saga Pattern: orchestrator with reverse-order, idempotent compensations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


class StepFailedError(RuntimeError):
    """Raised when a forward saga step cannot complete."""


@dataclass(frozen=True)
class SagaStep:
    """One forward action paired with its undoing compensating action."""

    name: str
    action: Callable[[dict[str, Any]], str]
    compensate: Callable[[dict[str, Any]], str]


@dataclass
class SagaExecutionResult:
    """Outcome and audit log of running a saga."""

    saga_id: str
    status: str  # "COMMITTED" | "ROLLED_BACK" | "COMPENSATION_FAILED"
    completed_steps: list[str] = field(default_factory=list)
    compensated_steps: list[str] = field(default_factory=list)
    failed_step: str | None = None
    failed_compensations: list[str] = field(default_factory=list)
    log: list[str] = field(default_factory=list)


class SagaOrchestrator:
    """Coordinates a multi-step workflow and compensates in reverse on failure."""

    def __init__(self) -> None:
        self._applied_keys: set[str] = set()

    def run(
        self,
        saga_id: str,
        steps: list[SagaStep],
        context: dict[str, Any],
    ) -> SagaExecutionResult:
        """Execute forward steps; on failure, compensate completed steps in reverse."""
        result = SagaExecutionResult(saga_id=saga_id, status="COMMITTED")
        completed: list[SagaStep] = []

        for step in steps:
            fwd_key = f"{saga_id}:fwd:{step.name}"
            if fwd_key in self._applied_keys:
                result.completed_steps.append(step.name)
                result.log.append(f"[forward] {step.name}: skipped (idempotent)")
                completed.append(step)
                continue

            try:
                detail = step.action(context)
                self._applied_keys.add(fwd_key)
                completed.append(step)
                result.completed_steps.append(step.name)
                result.log.append(f"[forward] {step.name}: ok ({detail})")
            except Exception as exc:
                result.failed_step = step.name
                result.status = "ROLLED_BACK"
                result.log.append(f"[forward] {step.name}: FAILED ({exc})")
                self._compensate(saga_id, completed, context, result)
                return result

        return result

    def compensate_only(
        self,
        saga_id: str,
        steps: list[SagaStep],
        context: dict[str, Any],
    ) -> SagaExecutionResult:
        """Re-run compensations for a saga to verify idempotent retry safety."""
        result = SagaExecutionResult(saga_id=saga_id, status="ROLLED_BACK")
        self._compensate(saga_id, steps, context, result)
        return result

    def _compensate(
        self,
        saga_id: str,
        completed: list[SagaStep],
        context: dict[str, Any],
        result: SagaExecutionResult,
    ) -> None:
        # Reverse order ensures downstream side effects unwind before upstream ones.
        for step in reversed(completed):
            comp_key = f"{saga_id}:comp:{step.name}"
            if comp_key in self._applied_keys:
                result.compensated_steps.append(step.name)
                result.log.append(f"[compensate] {step.name}: skipped (idempotent)")
                continue

            try:
                detail = step.compensate(context)
                self._applied_keys.add(comp_key)
                result.compensated_steps.append(step.name)
                result.log.append(f"[compensate] {step.name}: ok ({detail})")
            except Exception as exc:
                result.failed_compensations.append(step.name)
                result.status = "COMPENSATION_FAILED"
                result.log.append(f"[compensate] {step.name}: FAILED ({exc})")


class OrderServices:
    """In-memory inventory, payment, and shipping state for order sagas."""

    def __init__(self, stock: int = 10, balance: int = 200) -> None:
        self.stock = stock
        self.balance = balance
        self.shipments: list[str] = []

    def reserve_inventory(self, ctx: dict[str, Any]) -> str:
        qty = int(ctx["qty"])
        if self.stock < qty:
            raise StepFailedError(f"only {self.stock} in stock")
        self.stock -= qty
        return f"stock={self.stock}"

    def release_inventory(self, ctx: dict[str, Any]) -> str:
        qty = int(ctx["qty"])
        self.stock += qty
        return f"stock={self.stock}"

    def charge_payment(self, ctx: dict[str, Any]) -> str:
        amount = int(ctx["amount"])
        if self.balance < amount:
            raise StepFailedError("insufficient funds")
        self.balance -= amount
        return f"balance={self.balance}"

    def refund_payment(self, ctx: dict[str, Any]) -> str:
        amount = int(ctx["amount"])
        self.balance += amount
        return f"balance={self.balance}"

    def create_shipment(self, ctx: dict[str, Any]) -> str:
        if ctx.get("fail_shipping"):
            raise StepFailedError("carrier unavailable")
        order_id = str(ctx["order_id"])
        self.shipments.append(order_id)
        return f"shipments={len(self.shipments)}"

    def cancel_shipment(self, ctx: dict[str, Any]) -> str:
        order_id = str(ctx["order_id"])
        if order_id in self.shipments:
            self.shipments.remove(order_id)
        return f"shipments={len(self.shipments)}"


def build_order_steps(services: OrderServices) -> list[SagaStep]:
    """Build the three-step order workflow with paired compensations."""
    return [
        SagaStep("reserve_inventory", services.reserve_inventory, services.release_inventory),
        SagaStep("charge_payment", services.charge_payment, services.refund_payment),
        SagaStep("create_shipment", services.create_shipment, services.cancel_shipment),
    ]
