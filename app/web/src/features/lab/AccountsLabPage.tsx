/**
 * Accounts Lab — a placeholder that says what it will be.
 *
 * A "coming soon" screen earns its place only if it tells you what is coming and why it
 * matters, so this one does: a workbench for preparing accounts before they are sold.
 */

import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Page, PageFill, PageHeader, Pill } from "../../components/ui";

const PLANNED = [
  {
    icon: <Icon.Fingerprint size={15} {...ICON} />,
    title: "Profile polish",
    body: "Give an account a name, a photo, a username and a bio in one pass, so it looks like a person and not a blank.",
  },
  {
    icon: <Icon.Activity size={15} {...ICON} />,
    title: "Warm-up",
    body: "Light, scheduled activity — a few reads, a joined channel — for accounts that would otherwise sit cold until sold.",
  },
  {
    icon: <Icon.Secure size={15} {...ICON} />,
    title: "Session hygiene",
    body: "Close stray authorisations, set or clear the cloud password, and record it — the 2FA gap fixed before a buyer finds it.",
  },
  {
    icon: <Icon.Layers size={15} {...ICON} />,
    title: "Batches and templates",
    body: "Apply one recipe to many accounts and watch it land row by row, with the same audit trail as everything else.",
  },
];

export function AccountsLabPage() {
  return (
    <Page>
      <PageHeader
        title="Accounts Lab"
        icon={<Icon.Lab size={17} {...ICON} />}
        subtitle="A workbench for preparing accounts before they are sold"
        actions={<Pill value="coming soon" kind="plain" tone="accent" dot />}
      />
      <PageFill className="scroll-area">
        <div className="mx-auto max-w-3xl pt-10">
          <div className="panel rise px-8 py-10 text-center">
            <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-[16px] bg-accent-soft text-accent">
              <Icon.Lab size={26} {...ICON} />
            </span>
            <h2 className="mt-4 text-[20px] font-semibold text-ink">Coming soon</h2>
            <p className="mx-auto mt-2 max-w-xl text-[13px] leading-relaxed text-muted">
              The Accounts Lab is where an account gets ready to sell: a real-looking profile,
              a little warm-up activity, a clean session with the two-step password known and
              stored — so every number you offer looks like a person and sells at the top of
              the list rather than the bottom.
            </p>
            <p className="mt-3 text-[11.5px] text-faint">
              Nothing here touches selling. Inventory, Prices and Sell work exactly as they do
              today.
            </p>
          </div>

          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {PLANNED.map((item, index) => (
              <div key={item.title} className={`panel rise rise-${(index % 4) + 1} flex gap-3 p-4`}>
                <span className="mt-px flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] bg-sunken text-muted ring-1 ring-line">
                  {item.icon}
                </span>
                <div>
                  <p className="text-[13px] font-semibold text-ink">{item.title}</p>
                  <p className="mt-0.5 text-[12px] leading-relaxed text-muted">{item.body}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </PageFill>
    </Page>
  );
}
