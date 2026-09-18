import { Steps } from "tgsell-ui";

export const ImportInProgress = () => (
  <div className="max-w-md">
    <Steps
      active={1}
      steps={[
        { title: "Choose a delivery folder", body: "D:\\Deliveries\\2026-09-18, 459 pairs", done: true },
        {
          title: "Review what was found",
          body: "Numbers already held, half pairs and unreadable files are flagged before anything is copied.",
        },
        { title: "Import and verify", body: "Every account is dialled to prove it still signs in." },
      ]}
    />
  </div>
);

export const AllDone = () => (
  <div className="max-w-md">
    <Steps
      steps={[
        { title: "Connect a Telegram account", done: true },
        { title: "Import a delivery", done: true },
        { title: "Make your first sale", done: true },
      ]}
    />
  </div>
);
