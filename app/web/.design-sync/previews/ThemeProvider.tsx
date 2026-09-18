import type { Theme } from "tgsell-ui";
import { Icon, ICON, Panel, Segmented, ThemeProvider, useTheme } from "tgsell-ui";

function Appearance() {
  const { theme, resolved, setTheme } = useTheme();
  return (
    <Panel title="Appearance" hint={`showing ${resolved}`}>
      <Segmented
        ariaLabel="Theme"
        value={theme}
        onChange={(next) => setTheme(next as Theme)}
        options={[
          { value: "light", label: <><Icon.Sun size={12} {...ICON} />Light</> },
          { value: "dark", label: <><Icon.Moon size={12} {...ICON} />Dark</> },
          { value: "system", label: <><Icon.Monitor size={12} {...ICON} />Follow Windows</> },
        ]}
      />
      <p className="mt-2 text-sm text-muted">
        Follow Windows stores nothing, so the app switches with the system at sunset.
      </p>
    </Panel>
  );
}

/** Wrap the app once. `useTheme()` reads and sets light, dark or system; dark is the
 *  `data-theme="dark"` attribute on <html>, which the provider manages. */
export const Switcher = () => (
  <ThemeProvider>
    <div className="bg-app p-3" style={{ maxWidth: 460 }}>
      <Appearance />
    </div>
  </ThemeProvider>
);
