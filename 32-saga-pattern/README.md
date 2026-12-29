# 32 · Saga Pattern

> Coordinate multi-service workflows with local transactions and reverse-order compensating actions when a step fails.

![Animated recording of the demo](../assets/demos/32-saga-pattern.svg)

## The problem

In a microservices architecture, an order workflow spans separate databases—inventory, payments, and shipping. A single ACID database transaction cannot span three independent services, and distributed two-phase commit (2PC) holds locks across network boundaries, stalling throughput when any participant slows down or disconnects. When step 3 (`create_shipment`) fails after steps 1 and 2 have already committed locally, the system is left in a half-finished state unless previous steps are explicitly undone.

## What the demo proves

`python demo.py` runs three deterministic experiments against `OrderServices`:

1. **Happy-Path Order Saga:** `reserve_inventory`, `charge_payment`, and `create_shipment` all succeed, ending with `status=COMMITTED`, `stock=8`, `balance=150`, and `shipments=['ord-101']`.
2. **Shipping Failure & Reverse Compensation:** `create_shipment` raises `StepFailedError`, triggering `refund_payment` then `release_inventory` in reverse order (`ROLLED_BACK`) and restoring `stock=10`, `balance=200`.
3. **Idempotent Compensation Retry:** Re-running compensation for the already-rolled-back saga skips both steps (`skipped (idempotent)`) so the customer is never refunded twice.

<!-- demo-output:start -->
```text
== Part 1: Happy-Path Order Saga ==
[forward] reserve_inventory: ok (stock=8)
[forward] charge_payment: ok (balance=150)
[forward] create_shipment: ok (shipments=1)
status=COMMITTED, stock=8, balance=150, shipments=['ord-101']

== Part 2: Shipping Failure & Reverse Compensation ==
[forward] reserve_inventory: ok (stock=7)
[forward] charge_payment: ok (balance=125)
[forward] create_shipment: FAILED (carrier unavailable)
[compensate] charge_payment: ok (balance=200)
[compensate] reserve_inventory: ok (stock=10)
status=ROLLED_BACK, compensated=['charge_payment', 'reserve_inventory'], stock=10, balance=200

== Part 3: Idempotent Compensation Retry ==
[compensate] charge_payment: skipped (idempotent)
[compensate] reserve_inventory: skipped (idempotent)
after retry: stock=10, balance=200
```
<!-- demo-output:end -->

![Saga Pattern architecture](../assets/32-saga-pattern.svg)

## How it works

1. **Local transactions (`T1, T2, ..., Tn`):** Each step commits a local transaction in its own service instead of holding distributed locks.
2. **Reverse-order compensations (`Cn-1, ..., C1`):** When step `k` fails, the orchestrator walks backwards through every completed step `k-1 .. 1` and invokes its semantic undo action (`refund_payment`, `release_inventory`).
3. **Idempotency & compensation failures:** Both forward and compensating actions are keyed by `(saga_id, phase, step.name)` so retries are safe. If a compensation fails, the orchestrator records `COMPENSATION_FAILED` and continues compensating earlier steps rather than aborting the rollback mid-way.

## Trade-offs

- **Saga (eventual consistency) vs. 2PC (atomic transactions):** Sagas avoid cross-service locks and keep high availability, at the cost of temporary intermediate visibility (e.g., inventory is briefly reserved before shipping fails) and needing explicit compensating logic for every reversible step.
- **Orchestration vs. choreography:** A central `SagaOrchestrator` makes the workflow, failure handling, and observability explicit in one place, whereas event-driven choreography avoids a single coordinator but scatters workflow state across services.

## The code

All in [saga.py](saga.py):

- [`SagaStep`](saga.py#L14-L20): pairs one forward action with its undoing compensating action.
- [`SagaExecutionResult`](saga.py#L23-L32): records final status (`COMMITTED`, `ROLLED_BACK`, `COMPENSATION_FAILED`) and step-by-step audit log.
- [`SagaOrchestrator`](saga.py#L35-L108): executes forward steps, tracks idempotency keys, and runs `_compensate()` in reverse order on failure.
- [`OrderServices`](saga.py#L111-L154) and [`build_order_steps`](saga.py#L157-L163): in-memory inventory, payment, and shipping services wired into a 3-step order workflow.

## Run it

```bash
python demo.py
python -m unittest
```

## How it's done in production

- **Temporal** executes durable sagas as workflows where each activity's result is persisted in an event history; on failure, the workflow runs registered compensation activities in reverse order with automatic retries.
- **AWS Step Functions** implements orchestrated sagas using `Catch` transitions in Amazon States Language to route any task failure into a chain of compensating Lambda/service states.
- **Stripe & payment-order systems** pair sagas with **idempotency keys** and **semantic locks** (e.g., `pending` order status) so concurrent reads don't treat an in-flight saga as finalized.

## Interview angle

1. "What is the Saga Pattern and when do you use it over 2PC?" A saga breaks a distributed transaction into a sequence of local transactions paired with compensating actions. Use it when services own separate databases and 2PC locking would hurt availability or latency. *Likely follow-up:* what property of ACID does a saga give up? Isolation—intermediate states are visible before the saga finishes.
2. "Why do compensating actions run in reverse order?" Because downstream steps often depend on upstream side effects (e.g., cancelling a shipment or refunding a payment before releasing inventory). *Likely follow-up:* can compensations run in parallel? Only for independent steps that don't depend on each other's state.
3. "Orchestration vs. choreography in sagas?" Orchestration uses a central coordinator that commands each step; choreography lets each service emit events that trigger the next service. *Likely follow-up:* when does choreography break down? When workflows grow past 4–5 steps and cyclic dependencies or silent failures become hard to trace.
4. "What happens if a compensating transaction itself fails?" You cannot roll back a rollback—the orchestrator must retry idempotently (with backoff) and escalate to a dead-letter queue or manual intervention while still compensating earlier steps. *Likely follow-up:* why must compensations be idempotent? Because network timeouts force at-least-once retries.
5. "How do you prevent dirty reads during an in-flight saga?" Use semantic locks (e.g., marking an order `PENDING` or reserving stock in a `reserved` column) until the pivot transaction succeeds. *Likely follow-up:* what is a pivot transaction? The step after which the saga is guaranteed to complete forward (only retryable steps follow it).
6. "Can every action in a saga be compensated?" No—sending an email or dispensing cash cannot be physically undone. Place non-compensable actions after the pivot transaction or use a delayed/confirmed trigger. *Likely follow-up:* how do you handle an email notification? Send it only after the saga commits, via an outbox event.
7. "How do you guarantee a saga step and its outbox event commit together?" Write the domain update and the outbox event in the same local ACID database transaction, then publish asynchronously. *Likely follow-up:* what if the relay publishes the event twice? Consumers deduplicate using the event's idempotency key.
8. "What is the difference between a retryable step and a compensatable step?" Compensatable steps can be semantically undone before the pivot; retryable steps follow the pivot and must eventually succeed via idempotent retries.

## Red flags

- Assuming a failed step automatically rolls back earlier microservices without explicit compensating transactions.
- Writing non-idempotent compensations (e.g., `balance += amount` without an idempotency key), causing double refunds on retry.
- Putting non-reversible side effects (emails, webhooks) before steps that can still fail.
- Ignoring compensation failures instead of retrying and alerting on `COMPENSATION_FAILED`.

## Challenges

Build these yourself in `saga.py`, then run `python challenges.py`.

1. **Transient forward retries:** add `max_retries` to `SagaStep` so transient forward-step errors retry before triggering compensation.
2. **Resume from checkpoint:** add `resume(saga_id, steps, context)` to `SagaOrchestrator` to skip already-completed steps and finish remaining work.

## Go further

- Hector Garcia-Molina & Kenneth Salem, [Sagas (1987)](https://www.cs.princeton.edu/research/techreports/TR-070-86): the original paper introducing long-lived transactions and compensating actions.
- Chris Richardson, [Pattern: Saga](https://microservices.io/patterns/data/saga.html): choreography vs. orchestration, pivot transactions, and semantic locks.
- Temporal Docs, [Compensating Actions / Saga Pattern](https://docs.temporal.io/): durable execution and idempotent rollback workflows.
- AWS Prescriptive Guidance, [Saga Orchestration Pattern](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/saga-orchestration.html): Step Functions state machines for distributed compensation.
