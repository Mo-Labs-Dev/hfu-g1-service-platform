// Robo Studio modules: every page belongs to one module. The start page launcher shows the modules,
// the header shows only the pages of the module you are in (switch with the ▾ module button).

export const BRAND = "Robo Studio";
export const BRAND_SUB = "HFU · Institut für Produkt und Service Engineering";

export type Role = "admin" | "operator" | "viewer";

export type StudioModule = {
  id: string;
  name: string;
  icon: string;
  description: string;
  adminOnly?: boolean;
  pages: { label: string; href: string }[];
};

export const MODULES: StudioModule[] = [
  {
    id: "operations",
    name: "Operations",
    icon: "🎛️",
    description: "Run the lab day: overview, services, live view, shows and missions",
    pages: [
      { label: "Dashboard", href: "/studio" },
      { label: "Mission Control", href: "/studio/mission" },
      { label: "Live View", href: "/studio/live" },
      { label: "Shows & Missions", href: "/studio/show" },
    ],
  },
  {
    id: "robots",
    name: "Robots",
    icon: "🤖",
    description: "Connect robots (G1, A1, simulation), autonomy, safety checks and VR teleop",
    pages: [
      { label: "Robots", href: "/studio/robots" },
      { label: "Autonomy", href: "/studio/autonomy" },
      { label: "Safety Tests", href: "/studio/safety" },
      { label: "VR Teleop", href: "/studio/vr" },
    ],
  },
  {
    id: "navigation",
    name: "Navigation",
    icon: "🗺️",
    description: "Lab map, destinations, no-go zones and the walking simulation",
    pages: [
      { label: "Lab Map", href: "/studio/lab-map" },
      { label: "Simulation", href: "/studio/simulation" },
    ],
  },
  {
    id: "interaction",
    name: "Interaction",
    icon: "💬",
    description: "Conversations, speaking cards, the visitor app, the camera, the greeter and dancing",
    pages: [
      { label: "Interaction", href: "/studio/interaction" },
      { label: "Visitor App", href: "/studio/app" },
      { label: "Vision", href: "/studio/vision" },
      { label: "Greeter", href: "/studio/greeter" },
      { label: "Dance", href: "/studio/dance" },
    ],
  },
  {
    id: "research",
    name: "Research",
    icon: "📊",
    description: "Evaluation runs and results for the thesis, and the study sessions",
    pages: [
      { label: "Evaluation", href: "/studio/evaluation" },
      { label: "Study", href: "/studio/study" },
    ],
  },
  {
    id: "admin",
    name: "Administration",
    icon: "⚙️",
    description: "Updates, services, logs, users and settings",
    adminOnly: true,
    pages: [
      { label: "System", href: "/studio/system" },
      { label: "Users", href: "/studio/users" },
      { label: "Settings", href: "/studio/settings" },
    ],
  },
];

function matches(pathname: string, href: string): boolean {
  if (href === "/studio") return pathname === "/studio";
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** Module of a page; pages that are in no module (older tools) count as Operations. */
export function moduleFor(pathname: string): StudioModule {
  return MODULES.find((m) => m.pages.some((p) => matches(pathname, p.href))) ?? MODULES[0];
}

export function isActivePage(pathname: string, href: string): boolean {
  return matches(pathname, href);
}

export function visibleModules(role: Role | null | undefined): StudioModule[] {
  return MODULES.filter((m) => !m.adminOnly || role === "admin");
}

export const ROLE_TEXT: Record<Role, string> = {
  admin: "Admin – everything, incl. users and updates",
  operator: "Operator – runs robots, maps, shows and missions",
  viewer: "Viewer – looks only (STOP always works)",
};
