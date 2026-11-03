"""A re-*Open* — or *Send the proxy again* — never puts a second Telegram on the same profile.

``launch_portable`` starts ``Telegram.exe -many -workdir <profile>``: ``-many`` turns Telegram's
own single-instance guard off, so every Open while the account's Telegram was already up started
a second full instance on the same tdata. Now the one running the profile is ended first (the
same match *Close* uses — the ``-workdir`` on its command line, and no other Telegram), waited
for, and this launch takes its place; the result and the steps say so.

Nothing real runs: the process list, the ending and the launch are seams.
"""

from __future__ import annotations

import subprocess

from test_exit_bridge import _write_sidecar, db  # noqa: F401
from test_tglab_opens_in_one_click import EXIT, PHONE

from app.server.services import softwares, tglab_prepare

LINK = "tg://socks?server=127.0.0.1&port=41000"


def _cmd(workdir: str) -> str:
    return subprocess.list2cmdline(
        [r"D:\tools\softwares\Telegram-portable\Telegram.exe", "-many", "-workdir", workdir]
    )


def _launcher(monkeypatch, tmp_path, running: list[tuple[int, str]]) -> dict:
    exe = tmp_path / "Telegram.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(softwares, "portable_exe", lambda: exe)
    monkeypatch.setattr(softwares.device_permissions, "require_capability", lambda name: None)
    monkeypatch.setattr(softwares, "_telegram_processes", lambda: running)
    seen: dict = {"started": [], "ended": [], "waited": []}
    monkeypatch.setattr(softwares, "_terminate", seen["ended"].append)
    monkeypatch.setattr(
        softwares, "_wait_until_gone", lambda pids, timeout_s=5.0: seen["waited"].append(pids)
    )

    class _Proc:
        pid = 4242

    def popen(args, **_kwargs):
        seen["started"].append(list(args))
        return _Proc()

    monkeypatch.setattr(subprocess, "Popen", popen)
    return seen


def test_a_telegram_already_on_the_profile_is_closed_and_this_launch_takes_its_place(
    monkeypatch, tmp_path
):
    mine = str(softwares.portable_profile(PHONE))
    (softwares.portable_profile(PHONE) / "tdata").mkdir(parents=True)  # it has been opened
    seen = _launcher(
        monkeypatch,
        tmp_path,
        [
            (101, _cmd(mine)),  # this account's, open from the last Open
            (102, _cmd(mine + "0")),  # another account's
            (103, r'"C:\Users\op\AppData\Roaming\Telegram Desktop\Telegram.exe"'),  # the operator's
        ],
    )

    result = softwares.launch_portable(PHONE, deep_link=LINK)

    assert seen["ended"] == [101] and seen["waited"] == [[101]]
    (args,) = seen["started"]
    assert args[args.index("-workdir") + 1] == mine and args[-1] == LINK
    assert result["relaunched"] == 1 and "closed and reopened" in result["message"]


def test_a_profile_never_opened_is_launched_without_a_process_list(monkeypatch, tmp_path):
    def never():
        raise AssertionError("the process list was asked for a profile with no tdata")

    seen = _launcher(monkeypatch, tmp_path, [])
    monkeypatch.setattr(softwares, "_telegram_processes", never)

    result = softwares.launch_portable(PHONE)

    assert len(seen["started"]) == 1 and seen["ended"] == []
    assert result["relaunched"] == 0 and "reopened" not in result["message"]


def test_open_says_it_reopened_rather_than_opened(monkeypatch):
    _write_sidecar(PHONE, EXIT)
    monkeypatch.setattr(
        softwares,
        "launch_portable",
        lambda phone, *, deep_link=None: {
            "ok": True,
            "pid": 1,
            "mode": "isolated",
            "relaunched": 1,
        },
    )

    result = tglab_prepare.prepare_portable(PHONE, resend_proxy=True)

    assert result["relaunched"] == 1
    assert "closed and reopened" in result["steps"][0]
    assert "not two on the same data" in result["steps"][0]
