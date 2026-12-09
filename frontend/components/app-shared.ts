import {
  ArrowLeftRightIcon,
  BellIcon,
  GaugeIcon,
  GridIcon,
  MapIcon,
  MessageSquareTextIcon,
  ScaleIcon,
  ShieldCheckIcon,
  TableIcon,
  type LucideIcon,
} from "lucide-react";

export type AppRoute = {
  path: string;
  /** Name shown in the sidebar, breadcrumb and page title (PRD §6). */
  title: string;
  icon: LucideIcon;
  /** One sentence: what the screen will show. */
  description: string;
};

export type AppRouteGroup = { label: string; routes: AppRoute[] };

export const routeGroups: AppRouteGroup[] = [
  {
    label: "Analiză",
    routes: [
      {
        path: "/",
        title: "Overview",
        icon: GaugeIcon,
        description:
          "KPI per brand (volum, sentiment, % churn, share of voice, zgomot la 1 milion de clienți), trend săptămânal, subiecte în creștere și datele de piață.",
      },
      {
        path: "/competitie",
        title: "Matrice competitivă",
        icon: GridIcon,
        description:
          "Heatmap brand × categorii cu sentimentul mediu și numărul de opinii; la click se văd citatele din spate.",
      },
      {
        path: "/retentie",
        title: "Rămân / Pleacă",
        icon: ScaleIcon,
        description:
          "Pentru fiecare operator: cine spune că pleacă, ce reclamă oamenii, ce îi mulțumește, ce îi atrage și ce îi împiedică să schimbe, cu procente și citate reale.",
      },
      {
        path: "/migrare",
        title: "Migrare",
        icon: ArrowLeftRightIcon,
        description:
          "Fluxuri de migrare declarate explicit, de la operatorul de origine la cel de destinație, cu motivul dominant și comentariile sursă.",
      },
      {
        path: "/geografie",
        title: "Geografie",
        icon: MapIcon,
        description:
          "Harta județelor cu sentiment, procent de churn și categoria negativă dominantă, plus topul județelor cu probleme.",
      },
    ],
  },
  {
    label: "Monitorizare",
    routes: [
      {
        path: "/alerte",
        title: "Alerte",
        icon: BellIcon,
        description:
          "Creșteri neobișnuite ale plângerilor, pe operator și subiect sau pe operator și județ, cu z-score, rezumat și citate.",
      },
    ],
  },
  {
    label: "Date",
    routes: [
      {
        path: "/explorer",
        title: "Explorer",
        icon: TableIcon,
        description:
          "Tabel filtrabil cu mențiunile analizate, opiniile extrase și linkul către sursă.",
      },
      {
        path: "/intreaba",
        title: "Întreabă datele",
        icon: MessageSquareTextIcon,
        description:
          "Întrebări în limbaj natural, transformate în interogări SQL vizibile la cerere, cu răspuns, grafic și citate.",
      },
      {
        path: "/calitate",
        title: "Calitatea datelor",
        icon: ShieldCheckIcon,
        description:
          "Volum per sursă, rulările de colectare, costurile Apify și Claude, acuratețea per câmp și comparația dintre modele.",
      },
    ],
  },
];

export const routes: AppRoute[] = routeGroups.flatMap((group) => group.routes);

export function findRoute(path: string): AppRoute | undefined {
  return routes.find((route) => route.path === path);
}
