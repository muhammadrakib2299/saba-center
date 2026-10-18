"""TG Lab software endpoints: inspection and native desktop/portable/android launching."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ...domain.errors import ValidationError
from ...services import softwares
from ..deps import require_operator

router = APIRouter(prefix="/tglab", tags=["tglab"])


class LaunchPortableIn(BaseModel):
    phone: str | None = None
    isolated: bool = False


class LaunchDesktopIn(BaseModel):
    phone: str | None = None


@router.get("/softwares")
def softwares_status(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Inspect availability, paths, versions, and running status of Telegram software packages."""
    return softwares.get_softwares_status()


@router.post("/launch/portable")
def launch_portable(
    payload: LaunchPortableIn, _: str = Depends(require_operator)
) -> dict[str, Any]:
    """Launch official Telegram Portable (Telegram.exe) in a detached desktop window."""
    try:
        return softwares.launch_portable(phone=payload.phone, isolated=payload.isolated)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/launch/desktop-installer")
def launch_desktop_installer(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Launch the Telegram Desktop Windows x64 setup installer."""
    try:
        return softwares.launch_desktop_installer()
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/launch/desktop-app")
def launch_desktop_app(
    payload: LaunchDesktopIn, _: str = Depends(require_operator)
) -> dict[str, Any]:
    """Launch installed Telegram Desktop or invoke the tg:// protocol."""
    try:
        return softwares.launch_desktop_app(phone=payload.phone)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/launch/apk")
def launch_apk(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Highlight Telegram.apk in Windows File Explorer or initiate sideloading."""
    try:
        return softwares.reveal_apk()
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/open-folder")
def open_softwares_folder(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Open the Softwares directory in Windows File Explorer."""
    try:
        return softwares.reveal_softwares_folder()
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


class OpenProfileIn(BaseModel):
    phone: str


@router.post("/open-profile-folder")
def open_profile_folder(
    payload: OpenProfileIn, _: str = Depends(require_operator)
) -> dict[str, Any]:
    """Open the account's isolated portable data directory in Windows File Explorer."""
    try:
        return softwares.open_isolated_folder(phone=payload.phone)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/kill-telegram")
def kill_telegram(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Terminate running Telegram.exe processes."""
    try:
        return softwares.kill_telegram_processes()
    except Exception as exc:
        raise ValidationError(str(exc)) from exc
