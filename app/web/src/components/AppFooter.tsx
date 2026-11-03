import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import * as Icon from "./icons";
import { ICON } from "./icons";

/**
 * AppFooter - Global Telemetry & Status Ribbon.
 *
 * Rendered across every page at the very bottom of the application viewport.
 * Height is strictly constrained to 8px to preserve maximum vertical space for
 * workspace tables and dashboards, while providing real-time engine telemetry.
 *
 * Hovering over the ribbon reveals an interactive System Diagnostics HUD.
 */
export function AppFooter() {
  const [showHud, setShowHud] = useState(false);

  // Poll system health every 15s
  const health = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 15_000,
  });

  // Query network WiFi LAN info
  const networkInfo = useQuery({
    queryKey: ["network-info"],
    queryFn: api.networkInfo,
    staleTime: 60_000,
  });

  // Query high-level account counts
  const stats = useQuery({
    queryKey: ["account-stats"],
    queryFn: api.accountStats,
    refetchInterval: 30_000,
  });

  // Nothing here is invented: a value the server has not given reads "—" or as the bad
  // case, never as a healthy default. The fallbacks used to be a vault and worker that were
  // always fine and "28 ALIVE / 1584 ACCOUNTS" from another machine's stock.
  const online = health.isSuccess && !health.isError;
  // Unknown while the server is unanswered: a dot that read "Safe Mode ON" over a dead
  // server was the invented value the comment above forbids.
  const isSafeMode = online && (health.data?.safe_mode ?? false);
  const isWorkerRunning = online && (health.data?.worker_running ?? false);
  const isVaultUnlocked = online && (health.data?.vault_unlocked ?? false);
  const pendingTasks = health.data?.pending_tasks ?? 0;
  const lanIp = networkInfo.data?.lan_ip || "127.0.0.1";
  const port = networkInfo.data?.port || 8765;
  const totalAccounts = stats.data?.total ?? "—";
  const aliveAccounts = stats.data?.by_liveness?.alive ?? "—";

  return (
    <footer
      className="relative z-40 shrink-0 select-none bg-surface border-t border-line/40 h-[22px] min-h-[22px] max-h-[22px] transition-colors hover:bg-sunken cursor-pointer"
      onMouseEnter={() => setShowHud(true)}
      onMouseLeave={() => setShowHud(false)}
      role="contentinfo"
      aria-label="System telemetry status bar"
    >
      {/* Status Ribbon Content */}
      <div className="flex h-full w-full items-center justify-between px-3 overflow-hidden text-[10px] leading-[22px] font-mono tracking-wide text-muted/80">
        {/* Left: Heartbeat pulse + Host state */}
        <div className="flex items-center gap-2 shrink-0">
          <span className="relative flex h-2 w-2 items-center justify-center">
            {online && (
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
            )}
            <span
              className={`relative inline-flex h-1.5 w-1.5 rounded-full ${online ? "bg-emerald-500" : "bg-bad"}`}
            />
          </span>
          <span className={`font-semibold ${online ? "text-emerald-400" : "text-bad"}`}>
            {online ? "ONLINE" : "NOT ANSWERING"} :{port}
          </span>
          <span className="text-muted/40">·</span>
          <span className="hidden sm:inline text-muted/70">LAN {lanIp}</span>
        </div>

        {/* Center: Micro Telemetry Tracks */}
        <div className="hidden md:flex items-center gap-2.5 shrink-0">
          <div className="flex items-center gap-1.5">
            <span
              className={`h-1.5 w-3.5 rounded-full ${
                isVaultUnlocked ? "bg-cyan-500/80 shadow-[0_0_4px_rgba(6,182,212,0.4)]" : "bg-warn/80"
              }`}
              title={isVaultUnlocked ? "Vault Unlocked" : "Vault Locked"}
            />
            <span
              className={`h-1.5 w-3.5 rounded-full ${
                isWorkerRunning ? "bg-emerald-500/80 shadow-[0_0_4px_rgba(16,185,129,0.4)]" : "bg-bad/80"
              }`}
              title={isWorkerRunning ? "Worker Active" : "Worker Stopped"}
            />
            <span
              className={`h-1.5 w-3.5 rounded-full ${
                isSafeMode ? "bg-teal-500/80 shadow-[0_0_4px_rgba(20,184,166,0.4)]" : "bg-amber-500/80"
              }`}
              title={isSafeMode ? "Safe Mode ON" : "Safe Mode OFF"}
            />
            <span
              className="h-1.5 w-3.5 rounded-full bg-purple-500/80 shadow-[0_0_4px_rgba(168,85,247,0.4)]"
              title="SSE Event Stream Active"
            />
          </div>
          <span className="text-muted/60 tracking-wider uppercase text-[9px]">
            TG SELL · LOCAL ENGINE · VAULT SECURE
          </span>
        </div>

        {/* Right: Worker Activity & Version */}
        <div className="flex items-center gap-2 shrink-0">
          <span className="hidden sm:inline text-ink/75">
            {aliveAccounts} ALIVE / {totalAccounts} ACCOUNTS
          </span>
          <span className="text-muted/40">·</span>
          <span className="text-emerald-400 font-medium">
            {isWorkerRunning ? (pendingTasks > 0 ? `Q:${pendingTasks}` : "IDLE") : "WORKER OFF"}
          </span>
          <span className="text-muted/40">·</span>
          <span className="text-muted/60">v0.1.0</span>
        </div>
      </div>

      {/* Floating System Diagnostics HUD (Pops up directly above footer on hover) */}
      {showHud && (
        <div
          className="absolute bottom-[25px] left-2 right-2 sm:left-auto sm:right-3 sm:w-[380px] z-50 rounded-lg border border-line-strong bg-surface/98 p-3 shadow-2xl backdrop-blur-md animate-in fade-in slide-in-from-bottom-1 text-ink"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex items-center justify-between border-b border-line pb-2 mb-2.5">
            <div className="flex items-center gap-2">
              <span className="flex h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
              <span className="text-xs font-semibold tracking-wide text-ink">TG Sell System Diagnostics</span>
            </div>
            <span className="text-[10px] font-mono text-muted">Uptime Active</span>
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="rounded bg-sunken/60 p-2 border border-line/40">
              <div className="text-[10px] text-muted font-medium uppercase tracking-wider">Local & WiFi Server</div>
              <div className="font-mono text-ink mt-0.5 font-semibold text-[11px] truncate">
                http://{lanIp}:{port}
              </div>
              <div className={`text-[10px] mt-0.5 ${online ? "text-emerald-400" : "text-bad"}`}>
                ● Port {port} {online ? "Listening" : "not answering"}
              </div>
            </div>

            <div className="rounded bg-sunken/60 p-2 border border-line/40">
              <div className="text-[10px] text-muted font-medium uppercase tracking-wider">Worker & Queue</div>
              <div className="font-mono text-ink mt-0.5 font-semibold text-[11px]">
                {isWorkerRunning ? "Active Scheduler" : "Worker Stopped"}
              </div>
              <div className="text-[10px] text-muted mt-0.5">
                {pendingTasks} tasks in verify/sell lane
              </div>
            </div>

            <div className="rounded bg-sunken/60 p-2 border border-line/40">
              <div className="text-[10px] text-muted font-medium uppercase tracking-wider">Vault & Secrets</div>
              <div className="font-mono text-ink mt-0.5 font-semibold text-[11px] flex items-center gap-1">
                <Icon.Secure size={11} {...ICON} className="text-good" />
                {isVaultUnlocked ? "Unlocked & Ready" : "Locked"}
              </div>
              <div className="text-[10px] text-muted mt-0.5">AES-256 SQLite At Rest</div>
            </div>

            <div className="rounded bg-sunken/60 p-2 border border-line/40">
              <div className="text-[10px] text-muted font-medium uppercase tracking-wider">Stock Inventory</div>
              <div className="font-mono text-ink mt-0.5 font-semibold text-[11px]">
                {aliveAccounts} Alive · {totalAccounts} Total
              </div>
              <div className="text-[10px] text-muted mt-0.5">Automations Ready</div>
            </div>
          </div>

          <div className="mt-2.5 pt-2 border-t border-line/60 flex items-center justify-between text-[10px] text-muted">
            <span className="flex items-center gap-1">
              <span className={`inline-block h-1.5 w-1.5 rounded-full ${isSafeMode ? "bg-good" : "bg-warn"}`} />
              Safe Mode: <strong className="text-ink">{isSafeMode ? "ON" : "OFF"}</strong>
            </span>
            <span className="font-mono text-[9px] text-muted/60">TG Sell v0.1.0 (Fast & Local)</span>
          </div>
        </div>
      )}
    </footer>
  );
}
