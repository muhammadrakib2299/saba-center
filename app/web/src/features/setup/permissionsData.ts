// The capabilities this app actually exercises. Kept in step with the backend source of truth,
// app/server/services/device_permissions.py — the two lists must match by `name`. The camera,
// microphone, host keyboard/mouse, screen-capture, registry-write and security-settings items
// were removed: the app never used them, so granting them meant nothing.
//
// Live availability (is a capability actually in effect on this device?) is NOT here — it comes
// from the backend per request, in `getDevicePermissions().availability[name]`.

export interface Capability {
  id: string;
  name: string;
  desc: string;
  icon: string;
  category: string;
  sensitive: boolean;
}

export interface CapabilityGroup {
  name: string;
  items: Capability[];
}

const cap = (
  id: string,
  name: string,
  desc: string,
  icon: string,
  category: string,
  sensitive: boolean,
): Capability => ({ id, name, desc, icon, category, sensitive });

export const CAPABILITY_GROUPS: CapabilityGroup[] = [
  {
    name: "System & OS",
    items: [
      cap("admin_privilege", "Administrator Privilege", "Whether this app runs elevated", "♢", "System & OS", true),
      cap("process_monitoring", "Process Monitoring", "List running processes (e.g. Telegram)", "▥", "System & OS", false),
      cap("process_control", "Process Control", "Start or stop the apps TG Lab launches", "▣", "System & OS", true),
      cap("command_execution", "Command Execution", "Run the bundled tools (adb, Chromium, npm)", "›_", "System & OS", true),
      cap("system_info_access", "System Information Access", "Read OS and hardware details", "ⓘ", "System & OS", false),
      cap("registry_read", "Registry Read", "Read the registry to locate an installed browser", "▤", "System & OS", false),
      cap("software_install", "Software Installation", "Install a tunnel helper via winget (start.bat)", "⬇", "System & OS", true),
      cap("env_vars_access", "Environment Variables Access", "Read this app's own environment settings", "{ }", "System & OS", false),
    ],
  },
  {
    name: "Files & Data",
    items: [
      cap("file_read", "File Read", "Read account files and this app's data", "▤", "Files & Data", false),
      cap("file_write", "File Write", "Write to the vault, exports and staging", "▧", "Files & Data", false),
      cap("file_delete", "File Delete", "Remove sold-account working files (archived first)", "▥", "Files & Data", true),
      cap("folder_management", "Folder Management Access", "Create and organise the data folders", "▱", "Files & Data", false),
      cap("database_access", "Database Access", "Read and write the local SQLite database", "▤", "Files & Data", false),
      cap("app_config_access", "Application Configuration Access", "Read or edit this app's settings", "⚙", "Files & Data", false),
      cap("log_access", "Log Access", "Read this app's diagnostic logs", "≡", "Files & Data", false),
      cap("audit_log_access", "Audit Log Access", "Read the permission and action history", "▤", "Files & Data", false),
    ],
  },
  {
    name: "Network & Browser",
    items: [
      cap("network_access", "Network Access", "Reach Telegram, proxies and buyer bots", "◎", "Network & Browser", false),
      cap("network_diagnostics", "Network Diagnostics", "Check connectivity and the tunnel", "⌁", "Network & Browser", false),
      cap("firewall_management", "Firewall Management", "Open port 8765 for WiFi import (start.bat)", "⬟", "Network & Browser", true),
      cap("api_access", "API Access", "Call the configured provider and buyer APIs", "⇄", "Network & Browser", false),
      cap("remote_access", "Remote Access", "Accept account deliveries over a tunnel", "⌁", "Network & Browser", true),
      cap("browser_automation", "Browser Automation", "Launch Chromium / Telegram for TG Lab", "◎", "Network & Browser", false),
      cap("browser_profile_access", "Browser Profile Access", "Use isolated per-account profiles", "◉", "Network & Browser", true),
    ],
  },
  {
    name: "Devices & Approval",
    items: [
      cap("device_info_access", "Device Information Access", "Read this device's OS and hardware", "▣", "Devices & Approval", false),
      cap("privileged_approval", "Privileged Operation Approval", "Require confirmation for destructive actions", "✓", "Devices & Approval", true),
    ],
  },
];

export const ALL_CAPABILITIES: Capability[] = CAPABILITY_GROUPS.flatMap((g) => g.items);

export const SENSITIVE_CAPABILITIES: Set<string> = new Set(
  ALL_CAPABILITIES.filter((c) => c.sensitive).map((c) => c.name),
);

export const DEFAULT_SELECTED_PERMISSIONS: Set<string> = new Set(
  ALL_CAPABILITIES.map((c) => c.name),
);
