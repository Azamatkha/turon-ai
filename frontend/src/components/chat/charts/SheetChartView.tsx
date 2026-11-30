import { useEffect, useRef, useState } from "react";
import DonutChart from "../../admin/DonutChart";
import { clip, fmtNumber, labelStep, niceTicks, type ScaleWords } from "../../../utils/chartScale";
import type { SheetChart } from "../../../types/sheetReport";
import styles from "./SheetChartView.module.css";

const COLORS = [1, 2, 3, 4, 5, 6].map((n) => `var(--chart-${n})`);

interface Props {
  chart: SheetChart;
  words: ScaleWords;
  /** Chop etishda kenglik o'lchanmaydi (sahifa ekranda yashirin) — beriladi */
  width?: number;
  height?: number;
}

/** Bitta diagramma (sof SVG/HTML). Matn rangi doim matn tokenida — rang faqat belgida. */
export default function SheetChartView({ chart, words, width, height = 240 }: Props) {
  const fmt = (v: number) => fmtNumber(v, words, { unit: chart.unit, compact: chart.compact });
  // Birlik diagramma tagida bir marta yozilgan — har qatorda takrorlanmaydi
  const short = (v: number) => fmtNumber(v, words, { unit: chart.unit === "%" ? "%" : "", compact: chart.compact });
  return (
    <div className={styles.root}>
      {chart.series.length > 1 && (
        <ul className={styles.legend}>
          {chart.series.map((s, i) => (
            <li key={s.name}>
              <span className={styles.dot} style={{ background: COLORS[i] }} aria-hidden />
              {s.name}
            </li>
          ))}
        </ul>
      )}
      {chart.type === "hbar" ? (
        <HBars chart={chart} fmt={fmt} short={short} height={width ? height : undefined} />
      ) : chart.type === "donut" ? (
        <Donut chart={chart} fmt={short} print={width !== undefined} />
      ) : (
        <Plot chart={chart} fmt={fmt} short={short} width={width} height={height} />
      )}
    </div>
  );
}

type Fmt = (v: number) => string;

// ---------------------------------------------------------------------------
// Halqa
// ---------------------------------------------------------------------------
function Donut({ chart, fmt, print }: { chart: SheetChart; fmt: Fmt; print: boolean }) {
  const last = chart.labels.length - 1;
  const slices = chart.labels.map((label, i) => ({
    label,
    value: Math.max(0, chart.series[0].values[i] ?? 0),
    color: chart.rest && i === last ? "var(--chart-rest)" : COLORS[i % COLORS.length],
  }));
  return (
    <div className={print ? styles.donutPrint : styles.donut}>
      <DonutChart
        slices={slices}
        mounted
        ariaLabel={chart.title}
        formatValue={(s, pct) => `${fmt(s.value)} · ${pct.toFixed(pct < 10 ? 1 : 0).replace(".", ",")}%`}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Gorizontal ustunlar — nomlar uzun bo'lganda (filiallar)
// ---------------------------------------------------------------------------
function HBars({ chart, fmt, short, height }: { chart: SheetChart; fmt: Fmt; short: Fmt; height?: number }) {
  const all = chart.series.flatMap((s) => s.values).filter((v): v is number => v !== null);
  const lo = Math.min(0, ...all);
  const hi = Math.max(0, ...all);
  const span = hi - lo || 1;
  const zero = (-lo / span) * 100;
  // Chop etishda balandlik cheklangan. Har ustunga kamida 11px: sig'masa, butun
  // sahifa kichrayadi (SheetReportPrint), yozuvlar ustma-ust tushmaydi
  const m = chart.series.length;
  const rowH = height ? Math.max(11 * m, Math.min(20 * m, height / chart.labels.length)) : undefined;
  const font = rowH ? Math.max(8, Math.min(10, (rowH / m) * 0.62)) : undefined;
  return (
    <div className={styles.hbars} role="img" aria-label={chart.title} style={{ fontSize: font, gap: rowH ? 0 : undefined }}>
      {chart.labels.map((label, i) => (
        <div key={label + i} className={styles.hrow} style={rowH ? { height: rowH, minHeight: 0 } : undefined}>
          <span className={styles.hname} title={label}>{label}</span>
          <span className={styles.htracks}>
            {chart.series.map((s, j) => {
              const v = s.values[i];
              const w = v === null ? 0 : (Math.abs(v) / span) * 100;
              return (
                <span key={s.name} className={styles.htrack} title={v === null ? label : `${label} — ${s.name}: ${fmt(v)}`}>
                  <span className={styles.hplot}>
                    <span
                      className={styles.hbar}
                      style={{
                        left: `${v !== null && v < 0 ? zero - w : zero}%`,
                        width: `${w}%`,
                        background: COLORS[j],
                        borderRadius: v !== null && v < 0 ? "4px 0 0 4px" : undefined,
                        height: chart.series.length > 1 || rowH ? "70%" : undefined,
                      }}
                    />
                  </span>
                  <span className={styles.hval}>{v === null ? "—" : short(v)}</span>
                </span>
              );
            })}
          </span>
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Ustun va chiziq
// ---------------------------------------------------------------------------
const PAD = { top: 18, right: 12, bottom: 24 };

function Plot({ chart, fmt, short, width, height }: { chart: SheetChart; fmt: Fmt; short: Fmt; width?: number; height: number }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [measured, setMeasured] = useState(width ?? 0);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    if (width !== undefined) return;
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setMeasured(Math.floor(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, [width]);

  const W = width ?? measured;
  const n = chart.labels.length;
  const values = chart.series.flatMap((s) => s.values).filter((v): v is number => v !== null);
  const ticks = niceTicks(Math.min(...values), Math.max(...values), height < 150 ? 3 : 4);
  const small = height < 190;
  const fs = small ? 9 : 11.5;
  const left = Math.max(...ticks.map((v) => short(v).length)) * (fs * 0.58) + 10;
  const plotW = Math.max(10, W - left - PAD.right);
  const plotH = Math.max(10, height - PAD.top - PAD.bottom);
  const lo = ticks[0];
  const hi = ticks[ticks.length - 1];
  const y = (v: number) => PAD.top + plotH * (1 - (v - lo) / (hi - lo));
  const slot = plotW / n;
  const isLine = chart.type === "line";
  // Chiziq nuqtalari ham o'z katagining o'rtasida turadi — yorliq bilan bir chiziqda
  const cx = (i: number) => left + slot * (i + 0.5);
  const step = isLine || n > 6 ? labelStep(chart.labels, slot, fs * 0.56) : 1;
  const maxChars = Math.max(3, Math.floor((slot * step - 4) / (fs * 0.56)));

  // Ustunlar: guruh ichida 2px oraliq, eng ko'pi 44px
  const m = chart.series.length;
  const barW = Math.max(2, Math.min(44, (slot * 0.72 - 2 * (m - 1)) / m));
  const groupW = barW * m + 2 * (m - 1);
  const showValues = !isLine && m === 1 && slot > short(Math.max(...values.map(Math.abs))).length * fs * 0.55;
  const hoverX = hover === null ? 0 : cx(hover);

  return (
    <div ref={boxRef} className={styles.plot} style={{ height }} onMouseLeave={() => setHover(null)}>
      {W > 0 && (
        <svg width={W} height={height} role="img" aria-label={chart.title}>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={left} x2={W - PAD.right} y1={y(v)} y2={y(v)} className={v === 0 ? styles.base : styles.grid} />
              <text x={left - 6} y={y(v)} dy="0.32em" textAnchor="end" fontSize={fs} className={styles.axis}>{short(v)}</text>
            </g>
          ))}
          {chart.labels.map((label, i) =>
            i % step === 0 ? (
              <text key={label + i} x={cx(i)} y={height - 7} textAnchor="middle" fontSize={fs} className={styles.axis}>
                {clip(label, maxChars)}
                <title>{label}</title>
              </text>
            ) : null
          )}
          {hover !== null && (
            <rect x={left + slot * hover} y={PAD.top} width={slot} height={plotH} className={styles.band} />
          )}
          {isLine
            ? chart.series.map((s, j) => (
                <g key={s.name}>
                  {segments(s.values).map((seg) => (
                    <path
                      key={seg[0]}
                      d={seg.map((i, k) => `${k ? "L" : "M"}${cx(i)},${y(s.values[i] as number)}`).join("")}
                      fill="none"
                      stroke={COLORS[j]}
                      strokeWidth={2}
                      strokeLinejoin="round"
                      strokeLinecap="round"
                    />
                  ))}
                  {s.values.map((v, i) =>
                    v !== null && (n <= 24 || i === hover) ? (
                      <circle key={i} cx={cx(i)} cy={y(v)} r={i === hover ? 5 : small ? 2.5 : 4} fill={COLORS[j]} className={styles.ring} />
                    ) : null
                  )}
                </g>
              ))
            : chart.labels.map((label, i) =>
                chart.series.map((s, j) => {
                  const v = s.values[i];
                  if (v === null) return null;
                  const x0 = cx(i) - groupW / 2 + j * (barW + 2);
                  return (
                    <g key={label + i + s.name}>
                      <path d={barPath(x0, y(0), barW, y(v))} fill={COLORS[j]} />
                      {showValues && (
                        <text x={x0 + barW / 2} y={v < 0 ? y(v) + fs + 2 : y(v) - 5} textAnchor="middle" fontSize={fs} className={styles.value}>
                          {short(v)}
                        </text>
                      )}
                    </g>
                  );
                })
              )}
          {/* Sezgir maydon belgidan katta: butun katak */}
          {width === undefined &&
            chart.labels.map((label, i) => (
              <rect key={label + i} x={left + slot * i} y={0} width={slot} height={height} fill="transparent" onMouseEnter={() => setHover(i)} onClick={() => setHover(i)} />
            ))}
        </svg>
      )}
      {hover !== null && (
        <div
          className={styles.tip}
          style={hoverX > W / 2 ? { right: W - hoverX + 12 } : { left: hoverX + 12 }}
        >
          <b>{chart.labels[hover]}</b>
          {chart.series.map((s, j) => (
            <div key={s.name} className={styles.tipRow}>
              <span className={styles.dot} style={{ background: COLORS[j] }} aria-hidden />
              {m > 1 && <span>{s.name}</span>}
              <span className={styles.tipVal}>{s.values[hover] === null ? "—" : fmt(s.values[hover] as number)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Bo'sh (null) nuqtalarda chiziq uziladi — yo'q qiymat o'ylab topilmaydi. */
function segments(values: (number | null)[]): number[][] {
  const out: number[][] = [];
  let cur: number[] = [];
  values.forEach((v, i) => {
    if (v !== null) cur.push(i);
    else if (cur.length) {
      out.push(cur);
      cur = [];
    }
  });
  if (cur.length) out.push(cur);
  return out;
}

/** Ustun: uchi 4px yumaloq, nol chizig'i tomoni tekis. */
function barPath(x: number, y0: number, w: number, y1: number): string {
  const h = Math.abs(y1 - y0);
  const r = Math.min(4, w / 2, h);
  const d = y1 <= y0 ? 1 : -1; // manfiy ustun pastga qaraydi
  return `M${x},${y0}V${y1 + d * r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 + d * r}V${y0}Z`;
}
