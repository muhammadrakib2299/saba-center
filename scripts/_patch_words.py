"""One-shot: shorter, not less informative."""

from pathlib import Path

p = Path("app/web/src/features/inventory/ManualSell.tsx")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------- 1. the blocker: heading, reason, risk
old_gloss_start = s.index("/** What the operator can actually do about each blocker.")
old_gloss_end = s.index("function NotReady(")
new_gloss = '''/** One short line per blocker: whose problem it is, and whether waiting fixes it.
 *
 *  These were paragraphs. The information was right and the shape was wrong — a person who
 *  cannot sell an account wants to know *what now*, not to read three sentences to find it.
 *  Kept to one line each, because the difference between "wait" and "press Fresh exit" is the
 *  whole of what this has to say (**Q10** for why we do not close another session ourselves). */
const WHAT_NOW: Record<string, string> = {
  other_sessions: "Wait for it to drop, or sell to a buyer that does not check. We cannot close it.",
  exit: "Try Fresh exit from the row menu.",
  alive: "Verify it — that alone makes it sellable.",
  credentials: "The pair arrived incomplete. Nothing here can fix it.",
  twofa: "Check the sidecar under Files for the password.",
  country: "The number does not resolve to a country, so no price applies.",
  buyer: "No buyer pays for this country today. It may sell tomorrow.",
};

'''
s = s[:old_gloss_start] + new_gloss + s[old_gloss_end:]

old = '''      <h3 className="flex items-start gap-2 text-[13px] font-semibold text-ink">
        <Icon.Alert size={14} {...ICON} className="mt-[2px] shrink-0 text-warn" />
        <span>
          Not sellable —{" "}
          <span className="text-warn">
            {(blocker && (BLOCKER_SENTENCE[blocker] ?? blocker)) ?? "a check has not passed"}
          </span>
        </span>
      </h3>
      <p className="mt-1.5 text-[12px] leading-relaxed text-muted">{WHAT_NOW[blocker ?? ""] ?? FALLBACK_WHAT_NOW}</p>'''
new = '''      {/* Heading, reason, what to do — three lines the eye can take in at once, rather than
          one sentence carrying all three. */}
      <h3 className="flex items-center gap-2 text-[13px] font-semibold text-ink">
        <Icon.Alert size={14} {...ICON} className="shrink-0 text-warn" />
        Can&apos;t sell
      </h3>
      <p className="mt-1 text-[12.5px] font-medium text-warn">
        {(blocker && (BLOCKER_SENTENCE[blocker] ?? blocker)) ?? "a check has not passed"}
      </p>
      <p className="mt-0.5 text-[12px] text-muted">{WHAT_NOW[blocker ?? ""] ?? FALLBACK_WHAT_NOW}</p>'''
assert old in s, "NotReady heading not found"
s = s.replace(old, new, 1)

old = '''const FALLBACK_WHAT_NOW =
  "You can still record a sale you agreed another way; recording never connects to Telegram."; '''.rstrip()
if old in s:
    s = s.replace(old, 'const FALLBACK_WHAT_NOW = "You can still record a sale agreed another way.";', 1)
else:
    old2 = '''const FALLBACK_WHAT_NOW =
  "You can still record a sale you agreed another way; recording never connects to Telegram.";'''
    assert old2 in s, "fallback not found"
    s = s.replace(old2, 'const FALLBACK_WHAT_NOW = "You can still record a sale agreed another way.";', 1)

# ---------------------------------------------- 2. step 2, waiting
old = '''                <p className="flex items-start gap-2 text-[12px] leading-relaxed text-muted">
                  <Icon.Info size={13} {...ICON} className="mt-0.5 shrink-0 text-faint" />
                  <span>
                    Telegram sends the code only once the buyer starts the sign-in. Wait for it to
                    ask — reading early finds nothing and spends an attempt.
                  </span>
                </p>'''
new = '''                <p className="text-[12px] text-muted">
                  Telegram sends the code once the buyer starts login. Reading early finds
                  nothing.
                </p>'''
assert old in s, "step 2 waiting text not found"
s = s.replace(old, new, 1)

# ---------------------------------------------- 3. the OTP callout
old = '''                <Callout tone="good" compact>
                  <span className="font-medium">The buyer has asked for the code.</span> Seen in{" "}
                  {shown?.display_name ?? "the buyer"}&apos;s own chat — you did not have to
                  tell us.
                </Callout>'''
new = '''                <Callout tone="good" compact>
                  <span className="font-medium">Buyer asked for the code.</span> Seen in{" "}
                  {shown?.display_name ?? "the buyer"}&apos;s chat.
                </Callout>'''
assert old in s, "OTP callout not found"
s = s.replace(old, new, 1)

# ---------------------------------------------- 4. toasts
pairs = [
    ('toast.error("Could not do that"', 'toast.error("Couldn\'t move account"'),
    ('toast.error("Could not record that"', 'toast.error("Couldn\'t record sale"'),
    ('toast.error("Could not read that"', 'toast.error("Couldn\'t read code"'),
    ('toast.success("The buyer asked for the code", `Read it below for +${account.phone}.`)',
     'toast.success("Buyer asked for the code", `+${account.phone}`)'),
]
for old_t, new_t in pairs:
    if old_t in s:
        s = s.replace(old_t, new_t, 1)

old = '''      toast.success(
        fate === "quarantine" ? "Set aside" : `Moved to ${fate}`,
        `+${account.phone} is out of Sellable. Release it from the row menu to put it back.`,
      );'''
new = '''      toast.success(
        fate === "quarantine" ? "Set aside" : `Moved to ${fate}`,
        "Release from the row menu to undo.",
      );'''
assert old in s, "fate toast not found"
s = s.replace(old, new, 1)

# ---------------------------------------------- 5. the section blurb
old = '''      <p className="mt-1 text-[12px] leading-relaxed text-muted">
        If the buyer refused it or the account is gone, move it out of Sellable into the right
        bucket. Nothing is dialled and no sign-out happens — you can put it back any time.
        {/* Said plainly, because the grid below now mixes verdicts with waits, and the
            difference between them is the whole point of separating them. */}{" "}
        <span className="text-faint">
          If it <em>did</em> sell, record it in step 3 instead — that is what writes it to the
          books.
        </span>
      </p>'''
new = '''      <p className="mt-1 text-[12px] text-muted">
        Moves it out of Sellable. Nothing is dialled, and you can put it back.{" "}
        <span className="text-faint">If it sold, record it in step 3 instead.</span>
      </p>'''
assert old in s, "fate blurb not found"
s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("ManualSell: shorter")
