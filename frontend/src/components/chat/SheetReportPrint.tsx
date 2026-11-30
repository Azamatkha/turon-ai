import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import SheetChartView from "./charts/SheetChartView";
import type { ScaleWords } from "../../utils/chartScale";
import type { SheetReport } from "../../types/sheetReport";
import type { ChatStaticStrings } from "../../types/i18n";
import styles from "./SheetReportPrint.module.css";

interface Props {
  report: SheetReport;
  words: ScaleWords;
  s: ChatStaticStrings;
  onDone: () => void;
}

// A4 yotiq, 8mm chekka (96dpi) — 1062 x 733. Brauzer yoki printer o'z chekkasini
// (10-12 mm) qo'ysa ham o'ng chet kesilmasin: biroz torroq.
const PAGE_W = 1020;
const PAGE_H = 690;
const GAP = 10;

/** Nechta diagramma bo'lsa, shuncha ustun: 5 ta -> 3 + 2. */
function rowsOf<T>(items: T[]): T[][] {
  const n = items.length;
  if (n <= 3) return [items];
  const first = Math.ceil(n / 2);
  return [items.slice(0, first), items.slice(first)];
}

/** Bitta A4 sahifa. Yashirin joyda chiziladi, balandligi o'lchanib, sahifaga
 *  sig'adigan qilib kichraytiriladi, keyin chop etish oynasi ochiladi. */
export default function SheetReportPrint({ report, words, s, onDone }: Props) {
  const pageRef = useRef<HTMLDivElement>(null);
  const rows = rowsOf(report.charts);
  const baseH = rows.length === 1 ? 330 : 150;
  const [chartH, setChartH] = useState(baseH);
  const [zoom, setZoom] = useState<number | null>(null);
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;

  useLayoutEffect(() => {
    const el = pageRef.current;
    if (!el) return;
    const h = Math.max(el.offsetHeight, 1);
    // Joy ortib qolsa, diagrammalar balandroq bo'ladi; sig'masa — hammasi kichrayadi
    if (h < PAGE_H) setChartH((v) => v + Math.floor((PAGE_H - h) / rows.length));
    setZoom(Math.min(1, PAGE_H / h));
    // Faqat bir marta, dastlabki o'lchovda
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useLayoutEffect(() => {
    if (zoom === null) return;
    const done = () => onDoneRef.current();
    window.addEventListener("afterprint", done);
    const id = window.setTimeout(() => window.print(), 60);
    return () => {
      window.clearTimeout(id);
      window.removeEventListener("afterprint", done);
    };
  }, [zoom]);

  return createPortal(
    <div className={`tu-print-root ${styles.root} ${zoom === null ? styles.measure : ""}`}>
      <style>{"@media print { @page { size: A4 landscape; margin: 8mm; } }"}</style>
      <div ref={pageRef} className={styles.page} style={{ width: PAGE_W, zoom: zoom ?? 1 }}>
        <h1 className={styles.title}>{report.title}</h1>
        {report.about && <p className={styles.about}>{report.about}</p>}
        <div className={styles.kpis}>
          {report.kpis.map((k) => (
            <div key={k.label} className={styles.kpi}>
              <div className={styles.kpiLabel}>{k.label}</div>
              <div className={styles.kpiValue}>{k.value}</div>
              {k.note && <div className={styles.kpiNote}>{k.note}</div>}
            </div>
          ))}
        </div>
        {rows.map((row, r) => {
          const cell = (PAGE_W - GAP * (row.length - 1)) / row.length;
          return (
            <div key={r} className={styles.row} style={{ gridTemplateColumns: `repeat(${row.length}, 1fr)` }}>
              {row.map((c, i) => (
                <section key={i} className={styles.card}>
                  <h2 className={styles.cardTitle}>{c.title}</h2>
                  <div className={styles.cardSub}>{[c.subtitle, c.unit].filter(Boolean).join(" · ")}</div>
                  <SheetChartView chart={c} words={words} width={cell - 24} height={chartH} />
                </section>
              ))}
            </div>
          );
        })}
        {report.insights.length > 0 && (
          <ul className={styles.insights}>
            {report.insights.map((t) => <li key={t}>{t}</li>)}
          </ul>
        )}
        <footer className={styles.foot}>
          <span>{s.srBasis}: {report.notes.map((n) => (n.level === "warn" ? "⚠ " : "") + n.text).join(" ")}</span>
          <span>Turon AI</span>
        </footer>
      </div>
    </div>,
    document.body
  );
}
