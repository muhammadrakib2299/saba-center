/**
 * What Device access says under its two boxes, in a word or three (`DevicePermissionsTab.tsx`).
 *
 * **Allow device access**: on, partly on or off, and how many of the capabilities it allows the
 * last check found not working. **Run as Administrator**: whether this copy runs elevated, and
 * how many capabilities an elevated restart would mend.
 *
 * **In the installed app the Administrator capabilities are not counted** (D237; the second
 * review, 2026-11-25). There the second box is not drawn, since its restart is `start.bat`'s, and
 * a person with standard rights read *On · 3 not working* under the first with nothing saying
 * which three or why: Administrator Privilege, Firewall Management and Software Installation.
 * Nothing in the installed app uses them, and nothing there could give them. Where the restart is
 * offered they count, and the second box says how many need it.
 *
 * Pure, so the node tests hold it; the tab only draws what comes out of here.
 */
import type { DevicePermissionsResponse, DeviceVerification } from "../../api/client";

export type DeviceAccessWords = { access: string; admin: string };

export function deviceAccessWords(
  data: DevicePermissionsResponse,
  verification: DeviceVerification | null,
  { checking, elevateHere }: { checking: boolean; elevateHere: boolean },
): DeviceAccessWords {
  /* A result taken at a different elevation than the process now holds is stale: an elevated
     restart fixes the admin capabilities, and the old result would still ask for one. Until the
     next check the state reads the live availability instead. */
  const stale = verification ? verification.is_admin !== data.device_info.is_admin : false;
  const current = verification && !stale ? verification : null;
  const needsElevation = current ? current.needs_elevation : (data.needs_elevation ?? []);
  const isAdmin = Boolean(data.device_info.is_admin);
  const allAccess = Boolean(data.all_access);
  const partly = !allAccess && data.granted_count > 0;
  const uncounted = new Set(elevateHere ? [] : (data.admin_capabilities ?? []));
  const failing = current
    ? Object.entries(current.results).filter(
        ([name, result]) => result.granted && !result.ok && !uncounted.has(name),
      ).length
    : 0;

  const access = checking
    ? "Checking…"
    : allAccess
      ? failing > 0
        ? `On · ${failing} not working`
        : "On"
      : partly
        ? "Partly on"
        : "Off";
  const admin = isAdmin
    ? "Yes"
    : needsElevation.length > 0
      ? `No · ${needsElevation.length} need it`
      : "No · not needed";
  return { access, admin };
}
