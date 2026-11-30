// Excel hisobot — backend src/sheets/schemas.py bilan bir xil

export type SheetStep = "sheet_read" | "sheet_plan" | "sheet_write";

export interface SheetKpi {
  label: string;
  value: string;
  note: string;
}

export interface SheetSeries {
  name: string;
  values: (number | null)[];
}

export interface SheetChart {
  type: "bar" | "hbar" | "line" | "donut";
  title: string;
  subtitle: string;
  labels: string[];
  series: SheetSeries[];
  unit: string;
  /** false — birlikning o'zida "mln" bor, son qisqartirilmaydi */
  compact: boolean;
  /** Halqaning oxirgi bo'lagi — "Boshqalar" */
  rest: boolean;
}

export interface SheetNote {
  level: "info" | "warn";
  text: string;
}

export interface SheetReport {
  title: string;
  about: string;
  kpis: SheetKpi[];
  charts: SheetChart[];
  insights: string[];
  notes: SheetNote[];
  tables: string[];
  table: number;
  by_model: boolean;
}
