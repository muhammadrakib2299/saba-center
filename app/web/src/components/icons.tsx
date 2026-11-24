/**
 * The icon vocabulary.
 *
 * Drawn from Lucide — a properly designed set, on a 24×24 grid with consistent optical
 * weight — rather than hand-cut paths. Hand-drawing thirty icons produced thirty slightly
 * different opinions about stroke joins and corner radii, and it showed at 14px.
 *
 * Everything is re-exported under a *semantic* name: the app asks for `Inventory`, not
 * `Boxes`. That way the picture can be reconsidered without touching eight screens, and a
 * reader of `InventoryPage.tsx` sees what the icon means rather than what it looks like.
 *
 * One import site, so the bundle only carries the icons actually used.
 */

import {
  Activity,
  ArrowDown,
  AtSign,
  Ban,
  Camera,
  IdCard,
  Laptop,
  LockKeyhole,
  LogIn,
  Mail,
  MonitorSmartphone,
  ShieldOff,
  ShieldUser,
  Smartphone,
  Tablet,
  UserCheck,
  UserCog,
  UserPlus,
  UserX,
  UsersRound,
  ArrowDownAZ,
  ArrowRight,
  ArrowUp,
  ArrowUpAZ,
  ArrowUpDown,
  ArrowUpRight,
  BadgeCheck,
  Banknote,
  Bell,
  BookOpen,
  Bot,
  Boxes,
  CalendarDays,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  ChevronsLeft,
  ChevronsRight,
  ChevronsUpDown,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleDot,
  CircleStop,
  CircleHelp,
  CircleUserRound,
  CircleX,
  ClipboardCopy,
  Columns3,
  Command,
  Compass,
  Copy,
  CopyCheck,
  DollarSign,
  Download,
  Ellipsis,
  ExternalLink,
  Eye,
  EyeOff,
  FileSpreadsheet,
  Filter,
  Fingerprint,
  FlaskConical,
  Funnel,
  FunnelX,
  Globe,
  HandCoins,
  Hash,
  History,
  Hourglass,
  Inbox,
  Info,
  KeyRound,
  Keyboard,
  LayoutDashboard,
  Layers,
  Lightbulb,
  Link2,
  ListChecks,
  ListFilter,
  LoaderCircle,
  Lock,
  LockOpen,
  LogOut,
  Maximize2,
  Megaphone,
  Menu,
  MessageSquare,
  Minimize2,
  Minus,
  Monitor,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Phone,
  Pin,
  PinOff,
  Play,
  Plus,
  Power,
  Printer,
  RefreshCw,
  Rocket,
  RotateCcw,
  Rows3,
  Network,
  RadioTower,
  ScanSearch,
  ScrollText,
  Search,
  Send,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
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
  Wand2,
  X,
  Zap,
  Archive,
  Contact,
  FileText,
  Film,
  Image,
  MapPin,
  Mic,
  Paperclip,
  Reply,
  Snowflake,
  Sticker,
  Smile,
  PhoneCall,
  Wifi,
  Share2,
} from "lucide-react";

/* --------------------------------------------------------------- navigation */

export const Dashboard = LayoutDashboard;
/* ------------------------------------------------------------------- people */
/** The signed-in person: the account page, the rail chip. */
export const Account = CircleUserRound;
/** People who can sign in — the Users page. `Users` (two heads) is already a buyer glyph
 *  elsewhere, so the rounded pair says "people" without borrowing it. */
export const People = UsersRound;
export const Team = UsersRound;
export const AddPerson = UserPlus;
export const EditPerson = UserCog;
export const RemovePerson = UserX;
export const ActivatePerson = UserCheck;
export const Role = ShieldUser;
export const SignIn = LogIn;
export const Password = LockKeyhole;
export const Email = Mail;
export const Handle = AtSign;
export const Picture = Camera;
export const Trash = Trash2;
export const Blocked = Ban;
export const Unprotected = ShieldOff;
export const Badge = IdCard;
export const Desktop = Laptop;
export const Mobile = Smartphone;
export const TabletDevice = Tablet;
export const Devices = MonitorSmartphone;
export const Inventory = Boxes;
export const Sell = Send;
export const Prices = Tags;
export const Sales = Wallet;
export const Buyers = Bot;
export const Imports = Upload;
export const Settings = Settings2;
export const ActivityLog = ScrollText;
export const Lab = FlaskConical;
/** *You* — the Telegram accounts the app sells *from*, not the stock it sells. */
export const Profile = CircleUserRound;

/* -------------------------------------------------------------------- shell */

export const CollapseSidebar = PanelLeftClose;
export const ExpandSidebar = PanelLeftOpen;
export { Sun, Moon, Monitor, Lock, LogOut, Power, Bell, Command, Compass, Keyboard, BookOpen, Menu };
/** The open padlock, for a vault that is currently unlocked. */
export const Unlock = LockOpen;
export const Vault = KeyRound;
export const Help = CircleHelp;
export const Tour = Compass;
export const Guide = BookOpen;

/* ------------------------------------------------------------------ actions */

export {
  Check,
  CheckCheck,
  Copy,
  CopyCheck,
  Download,
  Printer,
  Eye,
  EyeOff,
  Filter,
  Funnel,
  FunnelX,
  Pin,
  PinOff,
  Play,
  Plus,
  Search,
  Upload,
  X,
  ClipboardCopy,
  Minus,
  Pencil,
  SlidersHorizontal,
};
export const Close = X;
export const Refresh = RefreshCw;
export const Reset = RotateCcw;
export const More = Ellipsis;
export const Delete = Trash2;
export const OpenExternal = SquareArrowOutUpRight;
export const LiveRun = Zap;
export const Link = Link2;
export const Columns = Columns3;
export const Density = Rows3;
export const Export = FileSpreadsheet;
export const Report = ScrollText;
export const Scan = ScanSearch;
export const SellByHand = HandCoins;
export const Otp = KeyRound;
export const Verify = BadgeCheck;
export const SortAsc = ArrowDownAZ;
/** Put a dialog away without ending what it is watching. A single rule rather than an OS
 *  window glyph: this is not a window, and drawing it like one promises a title bar. */
export const Minimize = Minus;
export const Fullscreen = Maximize2;
export const ExitFullscreen = Minimize2;
export const Maximize = Maximize2;
export { Maximize2, Minimize2 };
export const SortDesc = ArrowUpAZ;

/* ------------------------------------------------------------------ meaning */

export const Alert = TriangleAlert;
export const Critical = CircleAlert;
export const Ok = CircleCheck;
export const Fail = CircleX;
/** End work that is running, keeping what it did — not a cancel, which is `Fail`'s cross. */
export const Stop = CircleStop;
export const Pending = CircleDashed;
export const Dot = CircleDot;
export {
  Info,
  Zap,
  Globe,
  Users,
  Megaphone,
  Phone,
  Activity,
  History,
  Inbox,
  Hash,
  Sparkles,
  Rocket,
  Lightbulb,
  ListChecks,
  Layers,
  Fingerprint,
  MessageSquare,
  Hourglass,
  Wand2,
  Banknote,
  Bot,
};
export const Secure = ShieldCheck;
export const Shield = ShieldCheck;
export const ShieldCheckIcon = ShieldCheck;
export { ShieldCheck };
export const Insecure = ShieldAlert;
export const Money = DollarSign;
export const Up = TrendingUp;
export const Down = TrendingDown;
export const Frozen = Snowflake;
export const Clock = Timer;
export const Calendar = CalendarDays;
/** The hub (D220): the fleet of desktops and the one log, on center.sabamobela.com. */
export const Hub = Network;
/** A desktop seen in the last few minutes. */
export const Online = RadioTower;
/** The AI assistant (D221), on center.sabamobela.com only. */
export const Assistant = Sparkles;

/* ---------------------------------------------------------------- direction */

export {
  ArrowRight,
  ArrowUp,
  ArrowDown,
  ArrowUpDown,
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  ChevronsUpDown,
  ExternalLink,
  ListFilter,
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

/* ----------------------------------------------------------------- messages */
/** What a message carried, for the live conversation reader. One glyph per kind. */
export const Photo = Image;
export const File = Paperclip;
export const Voice = Mic;
export const Video = Film;
export const Location = MapPin;
export const Document = FileText;
export const Share = Share2;
export { Sticker, Contact, Reply, Archive, Send, Smile, PhoneCall, Paperclip, Mic, Wifi };
