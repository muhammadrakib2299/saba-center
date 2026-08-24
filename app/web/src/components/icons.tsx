/**
 * The icon vocabulary.
 *
 * Drawn from Lucide — a properly designed set, on a 24×24 grid with consistent optical
 * weight — rather than hand-cut paths. Hand-drawing thirty icons produced thirty slightly
 * different opinions about stroke joins and corner radii, and it showed at 14px.
 *
 * Everything is re-exported under a *semantic* name: the app asks for `Inventory`, not
 * `Boxes`. That way the picture can be reconsidered without touching eight screens, and a
 * reader of `SellPage.tsx` sees what the icon means rather than what it looks like.
 *
 * One import site, so the bundle only carries the icons actually used.
 */

import {
  Activity,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ArrowUpDown,
  Bell,
  Bot,
  Boxes,
  CalendarDays,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  CircleAlert,
  CircleCheck,
  CircleHelp,
  Copy,
  DollarSign,
  Download,
  Ellipsis,
  ExternalLink,
  Eye,
  Filter,
  Globe,
  Hash,
  History,
  Inbox,
  Info,
  KeyRound,
  LayoutDashboard,
  Link2,
  ListFilter,
  LoaderCircle,
  Lock,
  LogOut,
  Megaphone,
  Monitor,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Phone,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ScrollText,
  Search,
  Send,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  SquareArrowOutUpRight,
  Sun,
  Tags,
  Timer,
  TrendingDown,
  TrendingUp,
  Trash2,
  TriangleAlert,
  Upload,
  Users,
  Wallet,
  X,
  Zap,
} from "lucide-react";

/* --------------------------------------------------------------- navigation */

export const Dashboard = LayoutDashboard;
export const Inventory = Boxes;
export const Sell = Send;
export const Prices = Tags;
export const Sales = Wallet;
export const Buyers = Bot;
export const Imports = Upload;
export const Settings = Settings2;
export const ActivityLog = ScrollText;

/* -------------------------------------------------------------------- shell */

export const CollapseSidebar = PanelLeftClose;
export const ExpandSidebar = PanelLeftOpen;
export { Sun, Moon, Monitor, Lock, LogOut, Bell };
export const Vault = KeyRound;

/* ------------------------------------------------------------------ actions */

export {
  Check,
  CheckCheck,
  Copy,
  Download,
  Eye,
  Filter,
  Play,
  Plus,
  Search,
  Upload,
  X,
};
export const Refresh = RefreshCw;
export const Reset = RotateCcw;
export const More = Ellipsis;
export const Delete = Trash2;
export const OpenExternal = SquareArrowOutUpRight;
export const Link = Link2;
export const Columns = ListFilter;

/* ------------------------------------------------------------------ meaning */

export const Alert = TriangleAlert;
export const Critical = CircleAlert;
export const Ok = CircleCheck;
export const Help = CircleHelp;
export { Info, Zap, Globe, Users, Megaphone, Phone, Activity, History, Inbox, Hash };
export const Secure = ShieldCheck;
export const Insecure = ShieldAlert;
export const Money = DollarSign;
export const Up = TrendingUp;
export const Down = TrendingDown;
export const Clock = Timer;
export const Calendar = CalendarDays;

/* ---------------------------------------------------------------- direction */

export {
  ArrowRight,
  ArrowUp,
  ArrowDown,
  ArrowUpDown,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  ExternalLink,
};

/* -------------------------------------------------------------------- state */

/** The one icon that moves on its own. */
export const Spinner = LoaderCircle;

/**
 * Defaults every icon in the app agrees on.
 *
 * 1.75 reads as deliberate at 14–18px; Lucide's stock 2 is heavy beside 13px text, and
 * 1.5 goes muddy on a low-DPI monitor, which is what this runs on.
 */
export const ICON = { strokeWidth: 1.75, absoluteStrokeWidth: true } as const;
