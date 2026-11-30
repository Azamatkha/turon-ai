// Excel hisobot diagrammalari uchun sof hisoblar: o'q bo'linmalari va son formati.

export interface ScaleWords {
  mln: string;
  mlrd: string;
  trln: string;
}

/** O'q uchun "chiroyli" bo'linmalar: 0 doim ichida. */
export function niceTicks(min: number, max: number, count = 4): number[] {
  const lo = Math.min(0, min);
  // Hamma qiymat nol bo'lsa ham o'q chiziladi
  const hi = Math.max(0, max) || (lo < 0 ? 0 : 1);
  const span = hi - lo;
  const raw = span / count;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * pow).find((x) => x >= raw) ?? 10 * pow;
  const out: number[] = [];
  const first = Math.floor(lo / step + 1e-9);
  const last = Math.ceil(hi / step - 1e-9);
  for (let i = first; i <= last; i++) out.push(Number((i * step).toPrecision(12)));
  return out;
}

/** Backend strings.fmt_number bilan bir xil: 1234567 -> "1,23 mln". */
export function fmtNumber(value: number, words: ScaleWords, opts: { unit?: string; compact?: boolean } = {}): string {
  const { unit = "", compact = true } = opts;
  let v = value;
  let suffix = "";
  if (compact) {
    const scales: [number, string][] = [[1e12, words.trln], [1e9, words.mlrd], [1e6, words.mln]];
    for (const [limit, word] of scales) {
      if (Math.abs(v) >= limit) {
        v /= limit;
        suffix = " " + word;
        break;
      }
    }
  }
  const abs = Math.abs(v);
  const digits = suffix ? 2 : abs >= 1000 ? 0 : abs >= 10 ? 1 : 2;
  let text = v.toFixed(digits);
  if (text.includes(".")) text = text.replace(/\.?0+$/, "");
  if (text === "-0") text = "0";
  const [int, frac] = text.split(".");
  text = int.replace(/\B(?=(\d{3})+(?!\d))/g, " ") + (frac ? "," + frac : "");
  return text + suffix + (unit === "%" ? "%" : unit ? " " + unit : "");
}

/** x o'qidagi yorliqlardan nechtada bittasi yozilsin (ustma-ust tushmasin). */
export function labelStep(labels: string[], slotWidth: number, charWidth = 6.4): number {
  const longest = Math.max(0, ...labels.map((l) => l.length));
  return Math.max(1, Math.ceil((longest * charWidth + 10) / Math.max(slotWidth, 1)));
}

export function clip(text: string, max: number): string {
  return text.length > max ? text.slice(0, Math.max(1, max - 1)).trimEnd() + "…" : text;
}
