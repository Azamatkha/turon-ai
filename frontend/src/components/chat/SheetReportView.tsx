import { useState } from "react";
import { MdBarChart, MdTableRows, MdWarningAmber } from "react-icons/md";
import SheetChartView from "./charts/SheetChartView";
import { fmtNumber, type ScaleWords } from "../../utils/chartScale";
import type { SheetChart, SheetReport } from "../../types/sheetReport";
import type { ChatStaticStrings } from "../../types/i18n";
import styles from "./SheetReportView.module.css";

interface Props {
  report: SheetReport;
  words: ScaleWords;
  s: ChatStaticStrings;
  /** Boshqa jadval tanlandi (faylda bir nechta bo'lsa) */
  onPickTable: (index: number) => void;
}

/** Tayyor hisobot sahifasi (ekran uchun). */
export default function SheetReportView({ report, words, s, onPickTable }: Props) {
  return (
    <div className={styles.page}>
      {report.tables.length > 1 && (
        <label className={styles.tables}>
          {s.srTables}
          <select value={report.table} onChange={(e) => onPickTable(Number(e.target.value))}>
            {report.tables.map((t, i) => <option key={i} value={i}>{t}</option>)}
          </select>
        </label>
      )}
      <h2 className={styles.title}>{report.title}</h2>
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
      <div className={styles.charts}>
        {report.charts.map((c, i) => (
          // Toq sonda oxirgisi butun kenglikda — bo'sh katak qolmasin
          <ChartCard key={i} chart={c} words={words} s={s} wide={report.charts.length > 1 ? i === report.charts.length - 1 && i % 2 === 0 : true} />
        ))}
      </div>
      {report.insights.length > 0 && (
        <section className={styles.block}>
          <h3>{s.srInsights}</h3>
          <ul>{report.insights.map((t) => <li key={t}>{t}</li>)}</ul>
        </section>
      )}
      <section className={styles.basis}>
        <h3>{s.srBasis}</h3>
        {report.notes.map((n) => (
          <div key={n.text} className={n.level === "warn" ? styles.warn : undefined}>
            {n.level === "warn" && <MdWarningAmber size={16} aria-hidden />}
            {n.text}
          </div>
        ))}
        {!report.by_model && <div>{s.srDefaultPlan}</div>}
      </section>
    </div>
  );
}

function ChartCard({ chart, words, s, wide }: { chart: SheetChart; words: ScaleWords; s: ChatStaticStrings; wide: boolean }) {
  const [asTable, setAsTable] = useState(false);
  const label = asTable ? s.srShowChart : s.srShowTable;
  return (
    <section className={`${styles.card} ${wide ? styles.wide : ""}`}>
      <div className={styles.cardHead}>
        <div>
          <h3 className={styles.cardTitle}>{chart.title}</h3>
          <div className={styles.cardSub}>{[chart.subtitle, chart.unit].filter(Boolean).join(" · ")}</div>
        </div>
        <button type="button" className={styles.toggle} onClick={() => setAsTable((v) => !v)} aria-label={label} title={label}>
          {asTable ? <MdBarChart size={18} /> : <MdTableRows size={18} />}
        </button>
      </div>
      {asTable ? <ChartTable chart={chart} words={words} /> : <SheetChartView chart={chart} words={words} />}
    </section>
  );
}

function ChartTable({ chart, words }: { chart: SheetChart; words: ScaleWords }) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th />
            {chart.series.map((x) => <th key={x.name}>{x.name}</th>)}
          </tr>
        </thead>
        <tbody>
          {chart.labels.map((label, i) => (
            <tr key={label + i}>
              <td>{label}</td>
              {chart.series.map((x) => {
                const v = x.values[i];
                return <td key={x.name}>{v === null ? "—" : fmtNumber(v, words, { unit: chart.unit === "%" ? "%" : "", compact: false })}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
