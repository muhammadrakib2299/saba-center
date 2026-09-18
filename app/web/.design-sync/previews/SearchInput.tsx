import { useState } from "react";
import { SearchInput } from "tgsell-ui";

export const WithShortcut = () => {
  const [query, setQuery] = useState("");
  return (
    <div className="max-w-xs">
      <SearchInput value={query} onChange={setQuery} placeholder="Number, note or holder" shortcut="/" />
    </div>
  );
};

/** With a value, the key hint gives way to a clear button. */
export const WithValue = () => {
  const [query, setQuery] = useState("+49151");
  return (
    <div className="max-w-xs">
      <SearchInput value={query} onChange={setQuery} placeholder="Search accounts" shortcut="/" />
    </div>
  );
};
