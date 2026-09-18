import { useState } from "react";
import { Field, inputClass, selectClass, textareaClass } from "tgsell-ui";

/** Field is the label, hint and error around a control. The controls themselves are plain
 *  elements styled with the exported class strings: inputClass, selectClass, textareaClass. */
export const TextInput = () => {
  const [name, setName] = useState("TG GET");
  return (
    <div className="max-w-sm">
      <Field label="Buyer name" hint="Exactly as the bot signs its messages.">
        <input className={inputClass} value={name} onChange={(event) => setName(event.target.value)} />
      </Field>
    </div>
  );
};

export const WithError = () => (
  <div className="max-w-sm">
    <Field label="Floor price" error="Set a floor: nobody is watching when a plan fires.">
      <input className={inputClass} placeholder="$1.00" />
    </Field>
  </div>
);

export const SelectWithRightSlot = () => (
  <div className="max-w-sm">
    <Field label="Speak through" right={<span className="text-xs text-faint">2 connected</span>}>
      <select className={selectClass} defaultValue="idle">
        <option value="idle">+998 90 ••• •• 02, idle</option>
        <option value="busy">+49 151 •••• 1234, in a run</option>
      </select>
    </Field>
  </div>
);

export const Textarea = () => (
  <div className="max-w-sm">
    <Field label="Note" hint="Two or three words. Saved when you leave the box.">
      <textarea className={textareaClass} defaultValue="Waiting on the SMS recovery" />
    </Field>
  </div>
);
