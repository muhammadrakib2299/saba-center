/**
 * The design-sync entry: the web app's shared components, and nothing else.
 *
 * Every export is the app's own code from `src/components/` — nothing here is a second
 * implementation. What stays out is what cannot stand on its own outside the app: the
 * pages (`src/features/*`), the pieces bound to the router or the API (`CommandPalette`,
 * `NotificationBell`, `TourProvider`), the readiness blocker tables, and `Tip`, which is
 * the charts' own hover box rather than something a screen places.
 *
 * Named, not `export *`: two files export `money`, and the surface a design agent builds
 * with should be a list somebody chose.
 */

/* ------------------------------------------------------------------ layout */
export {
  Page,
  PageHeader,
  PageBody,
  PageFill,
  Footer,
  Panel,
  Grid,
  Split,
  HeaderToolsContext,
} from "../../src/components/ui";

/* -------------------------------------------------------------- navigation */
export { Tabs, Segmented, Steps } from "../../src/components/ui";
export { Pagination, PageStepper, PageRange } from "../../src/components/table";

/* ---------------------------------------------------------- actions, forms */
export {
  Button,
  IconButton,
  CopyButton,
  Field,
  SearchInput,
  SecretInput,
  Checkbox,
  Toggle,
  FilterChips,
} from "../../src/components/ui";

/* ------------------------------------------------------------ menus, overlays */
export {
  Dropdown,
  Popover,
  MenuItem,
  MenuLabel,
  MenuDivider,
  Modal,
  Drawer,
  ConfirmDialog,
} from "../../src/components/ui";

/* ------------------------------------------------------------ data display */
export { DataTable } from "../../src/components/table";
export {
  Stat,
  Pill,
  Count,
  Kbd,
  Row,
  IdentityCell,
  PhoneCell,
  CountryCell,
  CopyValue,
  RelativeTime,
  Age,
  BrandMark,
} from "../../src/components/ui";
export { Flag } from "../../src/components/flag";

/* ---------------------------------------------------------------- feedback */
export {
  Banner,
  Callout,
  EmptyState,
  ErrorState,
  Loading,
  Progress,
  SkeletonText,
  SkeletonRows,
  SkeletonTiles,
  SkeletonChart,
} from "../../src/components/ui";
export { ErrorBoundary } from "../../src/components/boundary";

/* ------------------------------------------------------------------ charts */
export {
  Bars,
  AreaLine,
  HBars,
  Donut,
  Sparkline,
  PriceHeat,
  MiniStack,
  SERIES,
} from "../../src/components/charts";
export { PriceChart } from "../../src/components/PriceChart";

/* ------------------------------------------------------- the sale vocabulary */
export {
  VerifiedPill,
  SaidCell,
  SourceCell,
  NotStated,
  WhenCell,
  Window,
  verifiedWord,
  sourceWord,
  saidWord,
  underQuote,
  windowSort,
  duration,
  SOURCE_WORD,
} from "../../src/components/sale";

/* --------------------------------------------------------------- providers */
export { ThemeProvider, useTheme } from "../../src/components/theme";
export { ToastProvider, useToast } from "../../src/components/toast";

/* ------------------------------------------------------------------- icons */
export * as Icon from "../../src/components/icons";
export { ICON } from "../../src/components/icons";

/* ------------------------------------------------ helpers the components use */
export {
  cx,
  money,
  plural,
  dayLabel,
  timeLabel,
  humanWindow,
  toneClass,
  flagOf,
  inputClass,
  selectClass,
  textareaClass,
  useCopy,
  useWidth,
  useTicker,
  useHotkey,
  AVAILABILITY_TONE,
  AVAILABILITY_LABEL,
  LIVENESS_TONE,
} from "../../src/components/ui";
export { countryName, isoLabel } from "../../src/components/countries";

/* ------------------------------------------------------------------- types */
export type { HeaderTools, FilterChip, Tone } from "../../src/components/ui";
export type { Column, SortState, QuickFilter, Align, Option } from "../../src/components/table";
export type { Point } from "../../src/components/charts";
export type { ChartSeries } from "../../src/components/PriceChart";
export type { SaleLike, VerifiedWord } from "../../src/components/sale";
export type { Theme } from "../../src/components/theme";
