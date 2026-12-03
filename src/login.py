"""Open XEQ at login, with SMAppService.mainAppService (ServiceManagement, macOS 13+): Apple's
public API for "add this app to Login Items".

macOS keeps this setting, not settings.json: the user can also change it in System Settings >
General > Login Items, so the UI asks status() each time instead of remembering it.

Only for the installed XEQ.app. Run from source, the "main app" would be Python itself, so it is
reported as not available there.

SMAppService status: 0 not registered, 1 enabled, 2 requires approval (switched off by the user in
System Settings; only they can switch it back on there), 3 not found.
"""

import ServiceManagement as SM

from paths import FROZEN


def status():
    """{"available": bool, "enabled": bool, "approval": bool (waiting for the user in System Settings)}"""
    if not FROZEN:
        return {"available": False, "enabled": False, "approval": False}
    st = SM.SMAppService.mainAppService().status()
    return {"available": True, "enabled": st == SM.SMAppServiceStatusEnabled,
            "approval": st == SM.SMAppServiceStatusRequiresApproval}


def set_enabled(on):
    """Add XEQ to / remove it from Login Items. If macOS wants the user's approval, System Settings
    opens at Login Items. Returns status()."""
    if not FROZEN:
        raise RuntimeError("Open at login works in the installed XEQ.app, not when run from source")
    service = SM.SMAppService.mainAppService()
    if on:
        ok, err = service.registerAndReturnError_(None)
    elif service.status() in (SM.SMAppServiceStatusEnabled, SM.SMAppServiceStatusRequiresApproval):
        ok, err = service.unregisterAndReturnError_(None)
    else:  # not registered / not found (what macOS says before the first registration): nothing to remove
        ok, err = True, None
    if service.status() == SM.SMAppServiceStatusRequiresApproval:
        SM.SMAppService.openSystemSettingsLoginItems()
    elif not ok:
        raise OSError(str(err.localizedDescription()) if err is not None else "Login Items: unknown error")
    return status()
