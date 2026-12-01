import {
  Activity, BookOpenText, Building2, Compass, FlaskConical, GitCompareArrows, Gauge, History, LayoutGrid, MessageSquareText,
  Newspaper, Radio, Settings2, Swords, Telescope, type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; key: string; group: string; desc: string };

export const NAV: NavItem[] = [
  { href: "/command", label: "Command centre", icon: Gauge, key: "c", group: "Watch", desc: "This week’s moves, alerts, reviews, health" },
  { href: "/moves", label: "Moves", icon: Radio, key: "m", group: "Watch", desc: "Strategic moves and website changes to confirm or reject" },
  { href: "/competitors", label: "Competitors", icon: Building2, key: "p", group: "Watch", desc: "Companies, tracked pages, schedules, run now" },
  { href: "/runs", label: "Runs", icon: Activity, key: "r", group: "Watch", desc: "Run log and the live algorithm view" },
  { href: "/history", label: "History & diff", icon: History, key: "h", group: "Watch", desc: "Snapshot timeline, compare any two versions" },
  { href: "/positioning", label: "Positioning", icon: LayoutGrid, key: "o", group: "Understand", desc: "Feature matrix, pricing ladder, gaps, overlap" },
  { href: "/battlecards", label: "Battlecards", icon: Swords, key: "b", group: "Understand", desc: "Cited battlecards per competitor, PDF export" },
  { href: "/briefings", label: "Briefings", icon: Newspaper, key: "w", group: "Understand", desc: "Weekly briefings archive" },
  { href: "/ask", label: "Ask RivalWatch", icon: MessageSquareText, key: "a", group: "Understand", desc: "Questions answered only from stored evidence" },
  { href: "/discovery", label: "Discovery", icon: Telescope, key: "d", group: "Expand", desc: "Suggested competitors to approve" },
  { href: "/alerts", label: "Alerts", icon: Compass, key: "l", group: "Expand", desc: "Alert inbox, rules, Telegram / email" },
  { href: "/settings", label: "Settings", icon: Settings2, key: "s", group: "System", desc: "Models, retry/delay, schedules, workspace, export" },
  { href: "/evaluation", label: "Evaluation", icon: FlaskConical, key: "e", group: "System", desc: "Measured results (blind held-out set)" },
  { href: "/methodology", label: "Methodology", icon: BookOpenText, key: "y", group: "System", desc: "Architecture, algorithm, ethics, limitations" },
];

export const GROUPS = ["Watch", "Understand", "Expand", "System"] as const;
export const DIFF_ICON = GitCompareArrows;
