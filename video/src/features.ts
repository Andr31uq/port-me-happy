export type Feature = {
  /** Remotion composition. */
  id: string;
  /** Name of the recording and of the rendered file. */
  clip: string;
  title: string;
  caption: string;
  /** The part shown in the showreel: from a mark of the recording (plus an offset), for some seconds. */
  reel: { mark: string | null; offset: number; seconds: number };
};

export const FEATURES: readonly Feature[] = [
  {
    id: "Overview",
    clip: "01-overview",
    title: "Overview",
    caption: "Orange cu YOXO, Digi și Vodafone, comparați dintr-o privire",
    reel: { mark: null, offset: 0.4, seconds: 10 },
  },
  {
    id: "Matrix",
    clip: "02-matrix",
    title: "Matrice competitivă",
    caption: "Cine stă mai bine și la ce, cu citatele reale la un click",
    reel: { mark: "heatmap", offset: 1.2, seconds: 10.8 },
  },
  {
    id: "Retention",
    clip: "03-retention",
    title: "Rămân / Pleacă",
    caption: "Cine spune că pleacă, ce reclamă clienții și ce îi mulțumește",
    reel: { mark: null, offset: 0.6, seconds: 10 },
  },
  {
    id: "Migration",
    clip: "04-migration",
    title: "Migrare",
    caption: "De la cine la cine: doar mutările spuse explicit de clienți",
    reel: { mark: null, offset: 0.6, seconds: 10.4 },
  },
  {
    id: "Geography",
    clip: "05-geography",
    title: "Geografie",
    caption: "Harta: unde se plâng clienții, județ cu județ",
    reel: { mark: "compare", offset: -2.6, seconds: 15.5 },
  },
  {
    id: "Alerts",
    clip: "06-alerts",
    title: "Alerte",
    caption: "Șase alerte reale din istoric: plângerile care au sărit peste normal",
    reel: { mark: null, offset: 0.4, seconds: 10.1 },
  },
  {
    id: "Explorer",
    clip: "07-explorer",
    title: "Explorer",
    caption: "Fiecare mențiune, filtrabilă până la textul original",
    reel: { mark: "search", offset: -0.5, seconds: 8.8 },
  },
  {
    id: "Ask",
    clip: "08-ask",
    title: "Întreabă datele",
    caption: "Întrebi în română, primești răspuns, grafic, citate și SQL-ul",
    reel: { mark: "question", offset: 1.6, seconds: 12.8 },
  },
  {
    id: "Rag",
    clip: "10-rag",
    title: "Căutare semantică (RAG)",
    caption: "Găsește comentariile după sens, nu doar după cuvinte",
    reel: { mark: null, offset: 0, seconds: 7.2 },
  },
  {
    id: "Quality",
    clip: "09-quality",
    title: "Calitatea datelor",
    caption: "Surse, acuratețe pe 150 de mențiuni etichetate manual și costuri",
    reel: { mark: "sources", offset: 0.6, seconds: 8.8 },
  },
];
