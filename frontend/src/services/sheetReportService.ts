// Excel hisobot — jadval izohsiz yuboriladi, diagrammali sahifa qaytadi
// (POST /v1/tools/sheet-report, SSE). Hech narsa serverda saqlanmaydi.

import { apiFetch } from "./authService";
import { toNewAlphabetDeep } from "../utils/newAlphabet";
import type { Lang } from "../types/lang";
import type { SheetReport, SheetStep } from "../types/sheetReport";

// Backend bilan bir xil (src/sheets/reader.py SHEET_EXTS, DOC_ANALYZE_MAX_BYTES)
export const SHEET_EXTS = ["xlsx", "xlsm", "xls", "ods", "csv"];
export const SHEET_ACCEPT = SHEET_EXTS.map((e) => "." + e).join(",");
export const SHEET_MAX_BYTES = 9 * 1024 * 1024;

const STEPS: SheetStep[] = ["sheet_read", "sheet_plan", "sheet_write"];

/** Backend aniq sababini aytgan xato — matni foydalanuvchiga ko'rsatiladi. */
export class SheetReportError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export function validateSheet(file: File): "unsupported" | "tooLarge" | null {
  const i = file.name.lastIndexOf(".");
  const ext = i < 0 ? "" : file.name.slice(i + 1).toLowerCase();
  if (!SHEET_EXTS.includes(ext)) return "unsupported";
  return file.size > SHEET_MAX_BYTES ? "tooLarge" : null;
}

type SheetEvent =
  | { type: "status"; step: string }
  | { type: "report"; report: SheetReport }
  | { type: "error"; message?: string };

interface Options {
  lang: Lang;
  /** Fayldagi jadval raqami — xodim boshqasini tanlaganda */
  table?: number;
  signal?: AbortSignal;
  onStep?: (step: SheetStep) => void;
}

export async function fetchSheetReport(file: File, opts: Options): Promise<SheetReport> {
  const form = new FormData();
  form.append("file", file);
  // Yangi alifbo backendda yo'q: matn lotinda keladi, shu yerda o'giriladi
  form.append("lang", opts.lang === "uz_new" ? "uz" : opts.lang);
  if (opts.table !== undefined) form.append("table", String(opts.table));

  const res = await apiFetch("/v1/tools/sheet-report", { method: "POST", body: form, signal: opts.signal });
  if (!res.ok || !res.body) {
    let msg = "";
    try {
      const data = (await res.json()) as { message?: unknown; detail?: unknown };
      msg = typeof data.message === "string" ? data.message : typeof data.detail === "string" ? data.detail : "";
    } catch {
      /* JSON emas */
    }
    throw new SheetReportError(res.status, msg);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let report: SheetReport | null = null;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith("data:")) continue;
      let ev: SheetEvent;
      try {
        ev = JSON.parse(line.slice(5)) as SheetEvent;
      } catch {
        continue;
      }
      if (ev.type === "status") {
        const step = STEPS.find((x) => x === ev.step);
        if (step) opts.onStep?.(step);
      } else if (ev.type === "report") {
        report = ev.report;
      } else if (ev.type === "error") {
        throw new SheetReportError(400, ev.message ?? "");
      }
    }
  }
  if (!report) throw new SheetReportError(0, "");
  return opts.lang === "uz_new" ? toNewAlphabetDeep(report) : report;
}
