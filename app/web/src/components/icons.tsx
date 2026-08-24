/**
 * The icon set.
 *
 * Hand-drawn on a 24x24 grid, one stroke weight (1.7), round caps, currentColor
 * throughout — so an icon inherits whatever the text around it is doing and follows the
 * theme without a second definition. Inline rather than a package: the whole set below is
 * smaller than the import statement for a library, and nothing here needs tree-shaking.
 *
 * Names describe the thing, not the screen, so Package can be inventory today and
 * something else later without a rename.
 */

import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

function Svg({ size = 16, children, ...props }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...props}
    >
      {children}
    </svg>
  );
}

/* ------------------------------------------------------------------ navigation */

export const Gauge = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z" />
    <path d="m13.4 10.6 4.1-4.1" />
    <path d="M3.6 18a9 9 0 1 1 16.8 0" />
  </Svg>
);

export const Package = (p: IconProps) => (
  <Svg {...p}>
    <path d="m3.3 7 8.7 5 8.7-5" />
    <path d="M12 12v9.5" />
    <path d="M20.7 16.5v-9L12 2.5 3.3 7.5v9L12 21.5l8.7-5Z" />
    <path d="m7.65 4.75 8.7 5" />
  </Svg>
);

export const Send = (p: IconProps) => (
  <Svg {...p}>
    <path d="M21.4 3.6 2.9 10.1c-.8.3-.8 1.4 0 1.7l7.2 2.5 2.5 7.2c.3.8 1.4.8 1.7 0l6.5-18.5c.3-.7-.4-1.4-1.4-1.4Z" />
    <path d="m10.1 14.3 4.6-4.6" />
  </Svg>
);

export const Tag = (p: IconProps) => (
  <Svg {...p}>
    <path d="M11.6 2.7H4.3a1.6 1.6 0 0 0-1.6 1.6v7.3c0 .4.2.8.5 1.1l8.4 8.4a1.6 1.6 0 0 0 2.3 0l7-7a1.6 1.6 0 0 0 0-2.3l-8.4-8.4a1.6 1.6 0 0 0-1.1-.5Z" />
    <path d="M7 7h.01" />
  </Svg>
);

export const Receipt = (p: IconProps) => (
  <Svg {...p}>
    <path d="M5 2.5v19l2.3-1.6 2.4 1.6 2.3-1.6 2.4 1.6 2.3-1.6 2.3 1.6v-19l-2.3 1.6L16.7 2.5l-2.3 1.6L12 2.5 9.7 4.1 7.3 2.5 5 4.1Z" />
    <path d="M8.5 9h7" />
    <path d="M8.5 13h4.5" />
  </Svg>
);

export const Bot = (p: IconProps) => (
  <Svg {...p}>
    <rect x="3.5" y="8" width="17" height="12" rx="2.5" />
    <path d="M12 8V4.5" />
    <circle cx="12" cy="3" r="1.4" />
    <path d="M8.5 13v1.5" />
    <path d="M15.5 13v1.5" />
    <path d="M1.5 13v3" />
    <path d="M22.5 13v3" />
  </Svg>
);

export const Upload = (p: IconProps) => (
  <Svg {...p}>
    <path d="M21 15v3.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 18.5V15" />
    <path d="m7.5 8 4.5-4.5L16.5 8" />
    <path d="M12 3.5V15.5" />
  </Svg>
);

export const Sliders = (p: IconProps) => (
  <Svg {...p}>
    <path d="M4 6h9" />
    <path d="M17 6h3" />
    <path d="M4 12h3" />
    <path d="M11 12h9" />
    <path d="M4 18h9" />
    <path d="M17 18h3" />
    <circle cx="15" cy="6" r="2" />
    <circle cx="9" cy="12" r="2" />
    <circle cx="15" cy="18" r="2" />
  </Svg>
);

/* ----------------------------------------------------------------------- shell */

export const PanelLeft = (p: IconProps) => (
  <Svg {...p}>
    <rect x="3" y="3.5" width="18" height="17" rx="2.5" />
    <path d="M9.5 3.5v17" />
  </Svg>
);

export const Sun = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2.5v2M12 19.5v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M2.5 12h2M19.5 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4" />
  </Svg>
);

export const Moon = (p: IconProps) => (
  <Svg {...p}>
    <path d="M20.5 14.3A8.6 8.6 0 0 1 9.7 3.5a8.6 8.6 0 1 0 10.8 10.8Z" />
  </Svg>
);

export const Monitor = (p: IconProps) => (
  <Svg {...p}>
    <rect x="2.5" y="3.5" width="19" height="13" rx="2" />
    <path d="M8.5 20.5h7" />
    <path d="M12 16.5v4" />
  </Svg>
);

export const Lock = (p: IconProps) => (
  <Svg {...p}>
    <rect x="4" y="10.5" width="16" height="10.5" rx="2" />
    <path d="M7.8 10.5V7.2a4.2 4.2 0 0 1 8.4 0v3.3" />
  </Svg>
);

export const Key = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="7.5" cy="15.5" r="4" />
    <path d="m10.4 12.6 9-9" />
    <path d="m16.5 6.5 2.5 2.5" />
    <path d="m14 9 2.5 2.5" />
  </Svg>
);

export const Search = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="10.5" cy="10.5" r="6.5" />
    <path d="m20 20-4.9-4.9" />
  </Svg>
);

export const Refresh = (p: IconProps) => (
  <Svg {...p}>
    <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1" />
    <path d="M20.5 3.5V9H15" />
  </Svg>
);

export const Plus = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 5v14M5 12h14" />
  </Svg>
);

export const Check = (p: IconProps) => (
  <Svg {...p}>
    <path d="m4.5 12.5 5 5 10-11" />
  </Svg>
);

export const X = (p: IconProps) => (
  <Svg {...p}>
    <path d="M6 6l12 12M18 6 6 18" />
  </Svg>
);

export const Alert = (p: IconProps) => (
  <Svg {...p}>
    <path d="M10.3 3.6 1.9 18a2 2 0 0 0 1.7 3h16.8a2 2 0 0 0 1.7-3L13.7 3.6a2 2 0 0 0-3.4 0Z" />
    <path d="M12 9v4.5" />
    <path d="M12 17.2h.01" />
  </Svg>
);

export const Info = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9.2" />
    <path d="M12 11v5.5" />
    <path d="M12 7.7h.01" />
  </Svg>
);

export const ChevronDown = (p: IconProps) => (
  <Svg {...p}>
    <path d="m6 9.5 6 6 6-6" />
  </Svg>
);

export const ChevronRight = (p: IconProps) => (
  <Svg {...p}>
    <path d="m9.5 5.5 6 6.5-6 6.5" />
  </Svg>
);

export const ArrowRight = (p: IconProps) => (
  <Svg {...p}>
    <path d="M4 12h15.5" />
    <path d="m13.5 6 6 6-6 6" />
  </Svg>
);

export const Filter = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3.5 5h17l-6.8 8v6.5l-3.4-2V13Z" />
  </Svg>
);

export const Trash = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3.8 6h16.4" />
    <path d="M8.5 6V4.3a1.5 1.5 0 0 1 1.5-1.5h4a1.5 1.5 0 0 1 1.5 1.5V6" />
    <path d="M18.3 6v13.2a2 2 0 0 1-2 2H7.7a2 2 0 0 1-2-2V6" />
    <path d="M10.3 11v5.5M13.7 11v5.5" />
  </Svg>
);

export const Copy = (p: IconProps) => (
  <Svg {...p}>
    <rect x="8.5" y="8.5" width="12.5" height="12.5" rx="2" />
    <path d="M15.5 8.5v-3a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v8.5a2 2 0 0 0 2 2h3" />
  </Svg>
);

export const Play = (p: IconProps) => (
  <Svg {...p}>
    <path d="M7 4.5 19.5 12 7 19.5Z" />
  </Svg>
);

export const Clock = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9.2" />
    <path d="M12 6.8V12l3.4 2" />
  </Svg>
);

export const TrendingUp = (p: IconProps) => (
  <Svg {...p}>
    <path d="m3 16.5 6-6 4 4 7.5-7.5" />
    <path d="M15 7h5.5v5.5" />
  </Svg>
);

export const BarChart = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3.5 20.5h17" />
    <path d="M6.5 20.5v-7" />
    <path d="M11.5 20.5V6" />
    <path d="M16.5 20.5v-10" />
  </Svg>
);

export const Dollar = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 2.5v19" />
    <path d="M16.5 6.8H9.8a3.1 3.1 0 0 0 0 6.2h4.4a3.1 3.1 0 0 1 0 6.2H6.8" />
  </Svg>
);

export const Users = (p: IconProps) => (
  <Svg {...p}>
    <path d="M15.8 20.5v-1.8a3.6 3.6 0 0 0-3.6-3.6H6.1a3.6 3.6 0 0 0-3.6 3.6v1.8" />
    <circle cx="9.15" cy="7.6" r="3.6" />
    <path d="M21.5 20.5v-1.8a3.6 3.6 0 0 0-2.7-3.5" />
    <path d="M15.8 4.2a3.6 3.6 0 0 1 0 7" />
  </Svg>
);

export const Megaphone = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3 11v2a2 2 0 0 0 2 2h1.5l9.5 5V4l-9.5 5H5a2 2 0 0 0-2 2Z" />
    <path d="M19.5 9.5a3.5 3.5 0 0 1 0 5" />
    <path d="M6.5 15v4.5" />
  </Svg>
);

export const Phone = (p: IconProps) => (
  <Svg {...p}>
    <path d="M21 16.9v2.6a1.8 1.8 0 0 1-2 1.8 17.6 17.6 0 0 1-7.7-2.7 17.4 17.4 0 0 1-5.3-5.3A17.6 17.6 0 0 1 3.3 5.5 1.8 1.8 0 0 1 5.1 3.5h2.6a1.8 1.8 0 0 1 1.8 1.5c.1.9.3 1.7.7 2.5a1.8 1.8 0 0 1-.4 1.9L8.7 10.5a14 14 0 0 0 5 5l1.1-1.1a1.8 1.8 0 0 1 1.9-.4c.8.3 1.6.6 2.5.7a1.8 1.8 0 0 1 1.5 1.8Z" />
  </Svg>
);

export const Shield = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 21.5s7.5-3.5 7.5-9.5V5.5L12 2.5 4.5 5.5V12c0 6 7.5 9.5 7.5 9.5Z" />
    <path d="m9 12 2 2 4-4" />
  </Svg>
);

export const Activity = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3 12h4l3-8 4 16 3-8h4" />
  </Svg>
);

export const Globe = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9.2" />
    <path d="M2.8 12h18.4" />
    <path d="M12 2.8a14 14 0 0 1 0 18.4 14 14 0 0 1 0-18.4Z" />
  </Svg>
);

export const LogOut = (p: IconProps) => (
  <Svg {...p}>
    <path d="M9.5 21H5.5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
    <path d="m15.5 16.5 5-4.5-5-4.5" />
    <path d="M20.5 12H9.5" />
  </Svg>
);

export const Link = (p: IconProps) => (
  <Svg {...p}>
    <path d="M10 13.5a4 4 0 0 0 6 .5l2.5-2.5a4 4 0 0 0-5.7-5.7L11.5 7" />
    <path d="M14 10.5a4 4 0 0 0-6-.5L5.5 12.5a4 4 0 0 0 5.7 5.7L12.5 17" />
  </Svg>
);

/** The one animated icon: a ring with a quarter arc spinning. */
export const Spinner = ({ size = 16, className, ...props }: IconProps) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    className={["animate-spin", className].filter(Boolean).join(" ")}
    aria-hidden="true"
    {...props}
  >
    <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth={2.4} opacity={0.25} />
    <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth={2.4} strokeLinecap="round" />
  </svg>
);
