import type { CSSProperties } from "react";
import brandSymbol from "./assets/brand-symbol.png";

export type IconName =
  | "plus"
  | "folder"
  | "arrow-right"
  | "record"
  | "list"
  | "mic"
  | "play"
  | "shield"
  | "export"
  | "lock"
  | "refresh"
  | "alert"
  | "check"
  | "close"
  | "terminal"
  | "chevron"
  | "grid"
  | "clock"
  | "spark"
  | "file"
  | "info"
  | "home"
  | "settings"
  | "copy"
  | "presentation";

const paths: Record<IconName, JSX.Element> = {
  plus: <path d="M12 5v14M5 12h14" />,
  info: (
    <path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm0 4v8m0 4h.01" />
  ),
  folder: (
    <path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2h7.5A2.5 2.5 0 0 1 21 9.5v7A2.5 2.5 0 0 1 18.5 19h-13A2.5 2.5 0 0 1 3 16.5z" />
  ),
  "arrow-right": <path d="M5 12h14M13 6l6 6-6 6" />,
  record: (
    <>
      <circle cx="12" cy="12" r="8" />
      <circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none" />
    </>
  ),
  list: <path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01" />,
  mic: (
    <>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7" />
    </>
  ),
  play: <path d="M8 5.5v13l11-6.5z" />,
  shield: (
    <>
      <path d="M12 3l7 2.8v5.7c0 4.1-2.9 7-7 9.5-4.1-2.5-7-5.4-7-9.5V5.8z" />
      <path d="M9 12l2.2 2.2L15.5 10" />
    </>
  ),
  export: <path d="M12 3v12M7.5 10.5L12 15l4.5-4.5M5 21h14" />,
  lock: (
    <>
      <rect x="5" y="10.5" width="14" height="10" rx="2.5" />
      <path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" />
    </>
  ),
  refresh: <path d="M20 11a8 8 0 0 0-14.5-3.5L4 9M4 4v5h5M4 13a8 8 0 0 0 14.5 3.5L20 15M20 20v-5h-5" />,
  alert: (
    <>
      <path d="M12 4.5l8.5 15h-17z" />
      <path d="M12 10v4.5M12 17.4h.01" />
    </>
  ),
  check: <path d="M5 12.5l4.2 4.2L19 6.8" />,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  terminal: (
    <>
      <rect x="3" y="4.5" width="18" height="15" rx="2.5" />
      <path d="M7 9.5l3 2.5-3 2.5M12.5 15H17" />
    </>
  ),
  chevron: <path d="M9 6l6 6-6 6" />,
  grid: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.6" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.6" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.6" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.6" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5V12l3 2" />
    </>
  ),
  spark: <path d="M12 3l1.9 5.4L19.5 10l-5.6 1.6L12 17l-1.9-5.4L4.5 10l5.6-1.6z" />,
  file: (
    <>
      <path d="M6 3.5h7l5 5V20a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1z" />
      <path d="M13 3.5V9h5M8.5 13h7M8.5 16.5h5" />
    </>
  ),
  home: (
    <>
      <path d="M4 11.5L12 4l8 7.5" />
      <path d="M6 9.5V20h12V9.5" />
      <path d="M9.5 20v-5.5h5V20" />
    </>
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3.2" />
      <path d="M12 2.8v3M12 18.2v3M2.8 12h3M18.2 12h3M5.5 5.5l2.1 2.1M16.4 16.4l2.1 2.1M18.5 5.5l-2.1 2.1M7.6 16.4l-2.1 2.1" />
    </>
  ),
  copy: (
    <>
      <rect x="9" y="9" width="11" height="11" rx="2.5" />
      <path d="M5 15H4.5A1.5 1.5 0 0 1 3 13.5v-9A1.5 1.5 0 0 1 4.5 3h9A1.5 1.5 0 0 1 15 4.5V5" />
    </>
  ),
  presentation: (
    <>
      <rect x="3.5" y="4" width="17" height="12" rx="2" />
      <path d="M12 16v3M8.5 21l3.5-2 3.5 2M8 13l3-3 2.5 2L16 9.5" />
    </>
  ),
};

export function Icon({
  name,
  size = 18,
  style,
}: {
  name: IconName;
  size?: number;
  style?: CSSProperties;
}) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={style}
    >
      {paths[name]}
    </svg>
  );
}

/**
 * Approved Vouchreel symbol (derived unaltered from branding/master-logo.png;
 * see branding/variants/symbol.png). Rendered at natural aspect — never stretched.
 */
export function BrandMark({ size = 34 }: { size?: number }) {
  return (
    <span className="brandmark" style={{ height: size }}>
      <img
        className="brandmark-img"
        src={brandSymbol}
        alt=""
        width={Math.round(size * 1.166)}
        height={size}
        draggable={false}
      />
    </span>
  );
}
