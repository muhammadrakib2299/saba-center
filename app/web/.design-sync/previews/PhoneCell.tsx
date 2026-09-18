import { PhoneCell } from "tgsell-ui";

/** Masked by default: screens get shared. A click reveals it for ten seconds; the copy control
 *  (on hover) always copies the full number with no space in it. */
export const Masked = () => (
  <div className="flex max-w-xs flex-col gap-2 rounded-[10px] border border-line bg-surface p-3">
    <PhoneCell phone="998905550102" masked="+998 90 ••• •• 02" dial="+998" />
    <PhoneCell phone="4915155501234" masked="+49 151 •••• 1234" dial="+49" />
    <PhoneCell phone="584125550134" masked="+58 412 ••• 0134" dial="+58" />
  </div>
);

/** `reveal` forces it open; with `dial` the code is printed apart from the rest. */
export const Revealed = () => (
  <div className="flex max-w-xs flex-col gap-2 rounded-[10px] border border-line bg-surface p-3">
    <PhoneCell phone="998905550102" masked="+998 90 ••• •• 02" dial="+998" reveal />
    <PhoneCell phone="4915155501234" masked="+49 151 •••• 1234" dial="+49" reveal copy={false} />
  </div>
);
