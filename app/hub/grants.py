"""What the hub's own database role may do, table by table (H-15, D199, D203).

The hub connects as a role that is neither a superuser nor `BYPASSRLS` and owns nothing it is
limited by (D199): row-level security is then the second lock it is meant to be. This is the
least each table needs, written once -- the deployment grants exactly this
(`app/hub/provision.py`), and the tests run the hub as a role granted exactly this
(`tests/hub_database.py`), so what is proven is what is deployed.

A table the hub's migrations add must be added here too: a test holds this list to the models.
"""

from __future__ import annotations

#: Rights per table. The log is read and appended to, never changed (its trigger refuses that to
#: anyone anyway); its head is moved on, never added; a revocation is kept, read and swept.
HUB_GRANTS: dict[str, str] = {
    "tenants": "select, insert, update, delete",
    "proof_ids": "select, insert, update, delete",
    "installations": "select, insert, update, delete",
    "events": "select, insert",
    "event_receipts": "select, insert",
    "device_cursors": "select, insert, update",
    "event_chain_head": "select, update",
    "revocations": "select, insert, delete",
    # H-20: a batch is opened, filled and committed, then the worker writes how it came out; a
    # file's bytes arrive and its state moves on. Neither is ever deleted by the hub's role.
    "intake_batches": "select, insert, update",
    "intake_files": "select, insert, update",
    # H-21, H-22: the worker adds an account; its state moves on (leases, H-30). Never deleted.
    "accounts": "select, insert, update",
    # H-24: raised by a request a limit refused, read and marked seen by staff; never deleted.
    "alerts": "select, insert, update",
    # H-30: a lease is granted, renewed and ended; it is the record of who held what, never
    # deleted.
    "leases": "select, insert, update",
    # H-33: staff's switches (today the fleet's stop), read by the door for every program.
    "hub_flags": "select, insert, update",
    # H-41: the log's daily anchors are added, never changed or removed.
    "chain_anchors": "select, insert",
    # Todo §29: cross-computer offer marks — added and upgraded as outcomes settle; never deleted.
    "offer_marks": "select, insert, update",
}
