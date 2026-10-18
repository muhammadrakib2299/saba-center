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

export const CAPABILITY_GROUPS: CapabilityGroup[] = [
  {
    name: "System & OS",
    items: [
      {
        id: "admin_privilege",
        name: "Administrator Privilege",
        desc: "Elevated system operations",
        icon: "♢",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "process_monitoring",
        name: "Process Monitoring",
        desc: "View process status and usage",
        icon: "▥",
        category: "System & OS",
        sensitive: false,
      },
      {
        id: "process_control",
        name: "Process Control",
        desc: "Start or stop approved processes",
        icon: "▣",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "windows_service_access",
        name: "Windows Service Access",
        desc: "Manage Windows services",
        icon: "⚙",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "system_info_access",
        name: "System Information Access",
        desc: "Read OS and hardware details",
        icon: "ⓘ",
        category: "System & OS",
        sensitive: false,
      },
      {
        id: "command_execution",
        name: "Command Execution",
        desc: "Run approved shell commands",
        icon: "›_",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "startup_management",
        name: "Startup Management",
        desc: "Manage startup entries",
        icon: "↗",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "scheduled_tasks",
        name: "Scheduled Task Management",
        desc: "Manage scheduled tasks",
        icon: "◷",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "registry_read",
        name: "Registry Read",
        desc: "Read approved registry values",
        icon: "▤",
        category: "System & OS",
        sensitive: false,
      },
      {
        id: "registry_write",
        name: "Registry Write",
        desc: "Modify registry values",
        icon: "▧",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "software_install",
        name: "Software Installation",
        desc: "Install or update software",
        icon: "⬇",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "power_management",
        name: "Power Management",
        desc: "Sleep, restart or shut down",
        icon: "⏻",
        category: "System & OS",
        sensitive: true,
      },
      {
        id: "env_vars_access",
        name: "Environment Variables Access",
        desc: "Read or change environment variables",
        icon: "{ }",
        category: "System & OS",
        sensitive: false,
      },
    ],
  },
  {
    name: "Screen & Input",
    items: [
      {
        id: "screen_capture",
        name: "Screen Capture Access",
        desc: "Capture screen or windows",
        icon: "▣",
        category: "Screen & Input",
        sensitive: false,
      },
      {
        id: "mouse_control",
        name: "Mouse Control",
        desc: "Move and click mouse",
        icon: "◉",
        category: "Screen & Input",
        sensitive: false,
      },
      {
        id: "keyboard_control",
        name: "Keyboard Control",
        desc: "Send keyboard input",
        icon: "⌨",
        category: "Screen & Input",
        sensitive: false,
      },
      {
        id: "ui_automation",
        name: "UI Automation Access",
        desc: "Automate UI controls",
        icon: "✥",
        category: "Screen & Input",
        sensitive: false,
      },
      {
        id: "clipboard_read",
        name: "Clipboard Read",
        desc: "Read clipboard content",
        icon: "▤",
        category: "Screen & Input",
        sensitive: false,
      },
      {
        id: "clipboard_write",
        name: "Clipboard Write",
        desc: "Write clipboard content",
        icon: "▧",
        category: "Screen & Input",
        sensitive: false,
      },
      {
        id: "notification_access",
        name: "Notification Access",
        desc: "Access supported notifications",
        icon: "♧",
        category: "Screen & Input",
        sensitive: false,
      },
    ],
  },
  {
    name: "Files & Data",
    items: [
      {
        id: "file_read",
        name: "File Read",
        desc: "Read approved files",
        icon: "▤",
        category: "Files & Data",
        sensitive: false,
      },
      {
        id: "file_write",
        name: "File Write",
        desc: "Create or edit files",
        icon: "▧",
        category: "Files & Data",
        sensitive: false,
      },
      {
        id: "file_delete",
        name: "File Delete",
        desc: "Delete approved files",
        icon: "▥",
        category: "Files & Data",
        sensitive: true,
      },
      {
        id: "folder_management",
        name: "Folder Management Access",
        desc: "Create, move or rename folders",
        icon: "▱",
        category: "Files & Data",
        sensitive: false,
      },
      {
        id: "database_access",
        name: "Database Access",
        desc: "Connect and query databases",
        icon: "▤",
        category: "Files & Data",
        sensitive: false,
      },
      {
        id: "app_config_access",
        name: "Application Configuration Access",
        desc: "Read or edit app settings",
        icon: "⚙",
        category: "Files & Data",
        sensitive: false,
      },
      {
        id: "log_access",
        name: "Log Access",
        desc: "Read diagnostic logs",
        icon: "≡",
        category: "Files & Data",
        sensitive: false,
      },
      {
        id: "audit_log_access",
        name: "Audit Log Access",
        desc: "Read permission and action history",
        icon: "▤",
        category: "Files & Data",
        sensitive: false,
      },
    ],
  },
  {
    name: "Network & Browser",
    items: [
      {
        id: "network_access",
        name: "Network Access",
        desc: "Connect to network services",
        icon: "◎",
        category: "Network & Browser",
        sensitive: false,
      },
      {
        id: "network_diagnostics",
        name: "Network Diagnostics",
        desc: "Check DNS and connectivity",
        icon: "⌁",
        category: "Network & Browser",
        sensitive: false,
      },
      {
        id: "firewall_management",
        name: "Firewall Management",
        desc: "Manage firewall rules",
        icon: "⬟",
        category: "Network & Browser",
        sensitive: true,
      },
      {
        id: "browser_automation",
        name: "Browser Automation",
        desc: "Automate approved browser flows",
        icon: "◎",
        category: "Network & Browser",
        sensitive: false,
      },
      {
        id: "browser_profile_access",
        name: "Browser Profile Access",
        desc: "Access approved profile metadata",
        icon: "◉",
        category: "Network & Browser",
        sensitive: true,
      },
      {
        id: "api_access",
        name: "API Access",
        desc: "Call configured API endpoints",
        icon: "⇄",
        category: "Network & Browser",
        sensitive: false,
      },
      {
        id: "remote_access",
        name: "Remote Access",
        desc: "Connect to approved remote systems",
        icon: "⌁",
        category: "Network & Browser",
        sensitive: true,
      },
    ],
  },
  {
    name: "Devices & Media",
    items: [
      {
        id: "device_info_access",
        name: "Device Information Access",
        desc: "Read device and driver details",
        icon: "▣",
        category: "Devices & Media",
        sensitive: false,
      },
      {
        id: "audio_access",
        name: "Audio Access",
        desc: "Use microphone or audio input",
        icon: "♫",
        category: "Devices & Media",
        sensitive: true,
      },
      {
        id: "camera_access",
        name: "Camera Access",
        desc: "Capture camera images or frames",
        icon: "▣",
        category: "Devices & Media",
        sensitive: true,
      },
    ],
  },
  {
    name: "Security & Approval",
    items: [
      {
        id: "security_settings_mgmt",
        name: "Security Settings Management",
        desc: "Manage approved security settings",
        icon: "⬟",
        category: "Security & Approval",
        sensitive: true,
      },
      {
        id: "privileged_approval",
        name: "Privileged Operation Approval",
        desc: "Require approval for sensitive actions",
        icon: "✓",
        category: "Security & Approval",
        sensitive: true,
      },
    ],
  },
];

export const ALL_CAPABILITIES: Capability[] = CAPABILITY_GROUPS.flatMap((g) => g.items);

export const SENSITIVE_CAPABILITIES: Set<string> = new Set(
  ALL_CAPABILITIES.filter((c) => c.sensitive).map((c) => c.name)
);

export const DEFAULT_SELECTED_PERMISSIONS: Set<string> = new Set(
  ALL_CAPABILITIES.map((c) => c.name)
);
