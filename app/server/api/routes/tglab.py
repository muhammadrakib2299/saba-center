"""TG Lab: open a real Telegram for one account, through that account's exit — and nothing else.

Every launch here is a *prepared* one (``services/tglab_prepare``): the account's bridge first,
then the client pointed at it. The launches that went around the exit — the shared Portable
profile, the operator's own Telegram Desktop, Android's *open blank* — are gone, and so is *Kill
Telegram*, which ended every Telegram on the machine; *Close* ends this account's
(``docs/TODO.md``, the TG Lab review, T2 and T3).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ...domain.errors import AppError, ValidationError
from ...services import softwares, tglab_prepare
from ..deps import require_operator

router = APIRouter(prefix="/tglab", tags=["tglab"])


class PrepareIn(BaseModel):
    phone: str
    serial: str | None = None
    resend_proxy: bool = False
    """Hand Portable the proxy again even though its profile has it saved — *Send the proxy
    again*, for a Telegram whose proxy was switched off by hand."""


@router.post("/prepare/portable")
def prepare_portable(payload: PrepareIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Open Telegram Portable for one account, routed through that account's own exit.

    For registering or signing in by hand: an isolated profile, the exit delivered as a
    credential-free proxy, and the account's own phone/country/device surfaced. Refuses, rather
    than dialling direct, if the account has no exit.
    """
    try:
        return tglab_prepare.prepare_portable(payload.phone, resend_proxy=payload.resend_proxy)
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


class CloseIn(BaseModel):
    phone: str


@router.post("/close")
def close(payload: CloseIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Done with this account: end the Telegram running its profile and close its exit bridge.

    Only this account's — a Telegram belongs to an account by its profile folder. Every other
    Telegram on the machine, the operator's own included, is left alone.
    """
    return tglab_prepare.close(payload.phone)


@router.get("/clients/{phone}")
def client_status(phone: str, _: str = Depends(require_operator)) -> dict[str, Any]:
    """What this account's Telegram is doing: each bridge's connections — the *connected through
    the exit* light — whether the proxy is saved in its profile, whether it is signed in there.
    Cheap enough to ask every couple of seconds: no process list, no adb."""
    return tglab_prepare.client_status(phone)


class ClipboardIn(BaseModel):
    text: str = Field(min_length=1, max_length=256)


@router.post("/clipboard")
def clipboard(payload: ClipboardIn, _: str = Depends(require_operator)) -> dict[str, Any]:
    """Put a phone, a login code or a 2FA password on this machine's clipboard.

    The login code arrives while the operator is in the Telegram window, and a page in the
    background cannot write the clipboard. The server runs on the operator's own machine, so it
    does. Never logged.
    """
    return {"ok": softwares.set_clipboard(payload.text)}


@router.get("/softwares")
def softwares_status(_: str = Depends(require_operator)) -> dict[str, Any]:
    """What is installed and attached: Portable, the APK and its version, ADB and its devices,
    and where the emulator stands (``android.emulator``: installed, missing, or being set up)."""
    return softwares.get_softwares_status()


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
    """Open the account's isolated portable data directory in Windows File Explorer. The account
    is looked up first, as *Open* does: the folder is named after the row, never the request."""
    try:
        return tglab_prepare.open_profile_folder(payload.phone)
    except AppError:
        raise
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


@router.post("/android/emulator")
def start_emulator(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Start the Android emulator installed here — the emulator only, never Telegram in it."""
    try:
        return softwares.start_emulator()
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
    """*Download and install LDPlayer 9*: run an installer dropped into tools/softwares, or
    download LDPlayer's own and install it silently in the background. Answers at once; the
    progress is in ``GET /tglab/softwares`` → ``android.emulator`` (``state``, ``detail``)."""
    try:
        return softwares.install_emulator()
    except AppError:
        raise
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
