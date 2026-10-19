"""TG Lab software endpoints: inspection and native desktop/portable/android launching."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ...domain.errors import AppError, ValidationError
from ...services import softwares, tglab_prepare
from ..deps import require_operator

router = APIRouter(prefix="/tglab", tags=["tglab"])


class LaunchPortableIn(BaseModel):
    phone: str | None = None
    isolated: bool = False


class LaunchDesktopIn(BaseModel):
    phone: str | None = None


class PrepareIn(BaseModel):
    phone: str
    serial: str | None = None


@router.post("/prepare/portable")
def prepare_portable(payload: PrepareIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Open Telegram Portable for one account, routed through that account's own exit.

    For registering or signing in by hand: an isolated profile, the exit delivered as a
    credential-free proxy, and the account's own phone/country/device surfaced. Refuses, rather
    than dialling direct, if the account has no exit.
    """
    try:
        return tglab_prepare.prepare_portable(payload.phone)
    except AppError:
        raise
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/prepare/android")
def prepare_android(payload: PrepareIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Prepare the Android Telegram in an emulator/device for one account, behind its exit."""
    try:
        return tglab_prepare.prepare_android(payload.phone, serial=payload.serial)
    except AppError:
        raise
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/prepare/stop")
def prepare_stop(payload: PrepareIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Close the account's exit bridge when the operator is done with the prepared client."""
    return tglab_prepare.stop(payload.phone)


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


class LaunchAndroidIn(BaseModel):
    phone: str | None = None
    serial: str | None = None


@router.post("/android/launch")
def launch_android(payload: LaunchAndroidIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Launch the real official Telegram Android app via ADB or interactive emulator."""
    try:
        return softwares.launch_android_app(phone=payload.phone, serial=payload.serial)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


class LaunchScrcpyIn(BaseModel):
    serial: str | None = None
    phone: str | None = None


@router.post("/android/scrcpy")
def launch_scrcpy(payload: LaunchScrcpyIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Launch scrcpy screen mirroring for connected Android device/emulator."""
    try:
        return softwares.launch_scrcpy(serial=payload.serial, phone=payload.phone)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


class InstallApkIn(BaseModel):
    serial: str | None = None


@router.post("/android/install-apk")
def install_apk(payload: InstallApkIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Sideload and install tools/softwares/Telegram.apk via ADB."""
    try:
        return softwares.install_telegram_apk(serial=payload.serial)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


class ConnectAdbIn(BaseModel):
    address: str


@router.post("/android/connect")
def connect_adb(payload: ConnectAdbIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Connect to a wireless ADB or emulator address."""
    try:
        return softwares.connect_adb(address=payload.address)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


class InjectTextIn(BaseModel):
    text: str
    serial: str | None = None


@router.post("/android/input-text")
def inject_text(payload: InjectTextIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Type text directly into the focused field on the Android device via ADB."""
    try:
        return softwares.inject_adb_text(text=payload.text, serial=payload.serial)
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/android/install-emulator")
def install_emulator(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Launch the LDPlayer 9 setup installer from tools/softwares."""
    try:
        return softwares.launch_emulator_installer()
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.get("/android/devices")
def get_adb_devices(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Return list of connected Android devices in ADB."""
    try:
        devices = softwares.get_adb_devices()
        return {"ok": True, "devices": devices, "count": len(devices)}
    except Exception as exc:
        raise ValidationError(str(exc)) from exc
