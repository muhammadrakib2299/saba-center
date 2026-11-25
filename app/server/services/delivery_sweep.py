"""Import waiting deliveries automatically, when Site Settings say so (**D216**).

A partner's program delivers accounts with an import key (``imports.run``); the delivery is
staged and waits on the Imports page until somebody presses *Accept & Import*. A sender can ask
for an import at once (``auto_start``), but a delivery that arrived while the vault was locked,
or from a sender that did not ask, waits for a person, sometimes overnight.

This sweep, every five minutes and only while the vault is open, accepts the waiting ones the
same way the button does (``incoming_deliveries.extract_and_accept_delivery``, then one
``import_path`` task each, with the verification the button asks for). What it takes:

* **Off by default.** Accepting puts a stranger's files into the vault and dials them; that is
  a decision a person makes once in Site Settings, not a side effect.
* **Only what a program sent with a key** (sender ``key:<name>``). A person who delivered from
  this app's own page is here to press the button.
* **Never a delivery whose import stopped part way** (``stopped_at``): something ended it, and
  a person should see why before the rest is imported.
* **A refusal is not retried.** A tree the importer refuses stays pending with the reason
  (``auto_refused``), so the sweep does not refuse it again every five minutes.
* **A few per pass**, oldest first: the import lane does the work, one at a time.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..domain.errors import ConflictError, NotFoundError, ValidationError
from ..infra.logging import get_logger
from ..infra.secrets import secret_box
from . import app_settings, audit, incoming_deliveries

log = get_logger("delivery_sweep")

#: The actor the audit log names for what this sweep does.
ACTOR = "auto-import"
#: The most deliveries accepted in one pass.
PER_PASS = 3


def automatic() -> bool:
    """Has the operator switched it on?"""
    return bool(app_settings.value("import_deliveries_automatically"))


def eligible(manifest: dict[str, Any]) -> bool:
    """A waiting delivery this sweep may accept on its own."""
    return (
        manifest.get("status") == "pending"
        and not manifest.get("stopped_at")
        and not manifest.get("auto_refused")
        and str(manifest.get("sender") or "").startswith("key:")
        # A client's delivery is the hub's (D234): handed over, never imported here.
        and not isinstance(manifest.get("hub"), dict)
    )


def sweep(session: Session, *, limit: int = PER_PASS) -> dict[str, Any]:
    """Accept up to ``limit`` waiting deliveries, oldest first. Answers what it did."""
    if not automatic():
        return {"accepted": [], "skipped": "switched off"}
    if not secret_box.unlocked:
        return {"accepted": [], "skipped": "vault locked"}
    from ..worker import enqueue

    waiting = incoming_deliveries.list_incoming_deliveries(status="pending")
    chosen = [manifest for manifest in reversed(waiting) if eligible(manifest)][:limit]
    accepted: list[dict[str, Any]] = []
    refused: list[str] = []
    for found in chosen:
        delivery_id = found["id"]
        try:
            manifest, source = incoming_deliveries.extract_and_accept_delivery(
                delivery_id, actor=ACTOR
            )
        except (ValidationError, ConflictError, NotFoundError) as refusal:
            incoming_deliveries.mark_auto_refused(delivery_id, str(refusal))
            refused.append(delivery_id)
            log.warning("delivery_sweep.refused", delivery_id=delivery_id, reason=str(refusal))
            continue
        note = manifest.get("note") or f"Delivered by {manifest.get('sender')}"
        task = enqueue(
            session,
            "import_path",
            {
                "source_path": str(source),
                "note": note,
                "verify_after": True,
                "check_proxies": True,
                "scan_conversations": True,
            },
        )
        incoming_deliveries.mark_delivery_task(delivery_id, task.id)
        audit.record(
            session,
            action="import.delivery_accepted",
            actor=ACTOR,
            entity_type="task",
            entity_id=task.id,
            after={
                "delivery_id": delivery_id,
                "source_path": str(source),
                "note": note,
                "sender": manifest.get("sender"),
                "automatic": True,
            },
        )
        accepted.append({"delivery_id": delivery_id, "task_id": task.id})
        log.info("delivery_sweep.accepted", delivery_id=delivery_id, task_id=task.id)
    return {"accepted": accepted, "refused": refused}
