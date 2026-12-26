"""Two pairs that bring the same new exit at once get one row, and neither import fails.

``get_or_create`` looked and then wrote. Four pairs are in hand at a time since D264, and two
folders may be read at once, so both could look before either had written: the second then met the
unique key of ``proxies`` and its pair was set aside as *unexpected failure* (``todo.md`` §50).
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.infra.db import session_scope
from app.server.infra.models import Proxy
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import proxies


def test_the_one_that_came_second_takes_the_row_that_is_there(monkeypatch) -> None:
    ensure_schema()
    secret_box.unlock(bytes(range(32)))
    value = ProxyValue(kind="socks5", host="10.0.0.1", port=1080, username="u", password="p")
    encrypt = secret_box.encrypt
    first: list[int] = []

    def meanwhile(*args, **more):
        if not first:
            first.append(0)
            with session_scope() as another:
                first[0] = proxies.get_or_create(another, value).id
        return encrypt(*args, **more)

    monkeypatch.setattr(secret_box, "encrypt", meanwhile)
    with session_scope() as session:
        mine = proxies.get_or_create(session, value)
        assert mine.id == first[0]
        assert session.scalar(select(func.count(Proxy.id))) == 1
    secret_box.lock()
