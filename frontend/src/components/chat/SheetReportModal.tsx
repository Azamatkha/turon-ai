import { useEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { MdCheck, MdInsights } from "react-icons/md";
import { SHEET_ACCEPT, SheetReportError, fetchSheetReport, validateSheet } from "../../services/sheetReportService";
import { useModalA11y } from "../../hooks/useModalA11y";
import { ACCENT, PRIMARY_ON_DARK } from "./theme";
import SheetReportView from "./SheetReportView";
import SheetReportPrint from "./SheetReportPrint";
import type { SheetReport, SheetStep } from "../../types/sheetReport";
import type { ThemeTokens } from "../../types/chat";
import type { ChatStaticStrings } from "../../types/i18n";
import type { Lang } from "../../types/lang";
import styles from "./SheetReportModal.module.css";

interface Props {
  tk: ThemeTokens;
  isDark: boolean;
  lang: Lang;
  s: ChatStaticStrings;
  onClose: () => void;
}

const STEPS: SheetStep[] = ["sheet_read", "sheet_plan", "sheet_write"];

/**
 * Excel hisobot: fayl tashlanadi (hech narsa so'ralmaydi) — tizim jadvalni
 * o'zi tushunib, bitta diagrammali sahifa beradi. Natija faqat shu oynada:
 * yopilsa, yo'qoladi.
 */
export default function SheetReportModal({ tk, isDark, lang, s, onClose }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [step, setStep] = useState<SheetStep>("sheet_read");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [report, setReport] = useState<SheetReport | null>(null);
  const [printing, setPrinting] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const accent = isDark ? PRIMARY_ON_DARK : ACCENT;
  const words = { mln: s.srMln, mlrd: s.srMlrd, trln: s.srTrln };

  // Oyna yopilsa, so'rov ham to'xtaydi
  useEffect(() => () => abortRef.current?.abort(), []);

  // Hisobot tayyor yoki tayyorlanayotgan bo'lsa, tasodifiy bosish yopmasin
  const closeSoft = () => {
    if (!busy && !report) onClose();
  };
  const modalRef = useModalA11y<HTMLDivElement>(() => {
    if (!busy) onClose();
  });

  const run = async (f: File, table?: number) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setFile(f);
    setErr("");
    setReport(null);
    setStep("sheet_read");
    setBusy(true);
    try {
      const r = await fetchSheetReport(f, { lang, table, signal: ctrl.signal, onStep: setStep });
      if (!ctrl.signal.aborted) setReport(r);
    } catch (e) {
      if (ctrl.signal.aborted) return;
      if (e instanceof SheetReportError && e.status === 413) setErr(s.fileTooLarge);
      else setErr((e instanceof SheetReportError && e.status === 400 && e.message) || s.srError);
    } finally {
      if (abortRef.current === ctrl) setBusy(false);
    }
  };

  const pick = (f: File | undefined) => {
    if (!f || busy) return;
    const bad = validateSheet(f);
    if (bad) setErr(bad === "tooLarge" ? s.fileTooLarge : s.srBadType);
    else void run(f);
  };

  const reset = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setBusy(false);
    setReport(null);
    setFile(null);
    setErr("");
  };

  const vars = {
    background: tk.card,
    border: `1px solid ${tk.cardBorder}`,
    "--sr-text": tk.strong,
    "--sr-muted": tk.muted,
    "--sr-border": tk.cardBorder,
    "--sr-surface": isDark ? "#151D3F" : "#FFFFFF",
  } as CSSProperties;

  const stepText: Record<SheetStep, string> = {
    sheet_read: s.srStepRead,
    sheet_plan: s.srStepPlan,
    sheet_write: s.srStepWrite,
  };
  const at = STEPS.indexOf(step);

  return createPortal(
    <div className={styles.overlay} onClick={closeSoft}>
      <div
        ref={modalRef}
        className={`${styles.modal} ${report ? styles.large : ""}`}
        style={vars}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={s.srTitle}
      >
        <div className={styles.head}>
          <div className={styles.headTitle}>
            <MdInsights size={22} color={accent} />
            {s.srTitle}
            {file && <span className={styles.fileName} title={file.name}>{file.name}</span>}
          </div>
          <div className={styles.headActions}>
            {report && (
              <>
                <button type="button" className={styles.secondary} onClick={reset}>{s.convNew}</button>
                <button type="button" className={styles.primary} style={{ background: ACCENT }} onClick={() => setPrinting(true)} disabled={printing}>
                  {s.srPrint}
                </button>
              </>
            )}
            <button type="button" className={styles.closeBtn} onClick={onClose} aria-label={s.close}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><line x1="6" y1="6" x2="18" y2="18" /><line x1="18" y1="6" x2="6" y2="18" /></svg>
            </button>
          </div>
        </div>

        {report ? (
          <SheetReportView report={report} words={words} s={s} onPickTable={(i) => file && void run(file, i)} />
        ) : busy ? (
          <div className={styles.busy} role="status" aria-live="polite">
            <ol className={styles.steps}>
              {STEPS.map((st, i) => (
                <li key={st} className={i === at ? styles.active : i < at ? styles.passed : undefined}>
                  <span className={styles.mark} style={{ borderColor: accent, color: accent }}>
                    {i < at && <MdCheck size={15} />}
                  </span>
                  {stepText[st]}
                </li>
              ))}
            </ol>
            <button type="button" className={styles.secondary} onClick={reset}>{s.srCancel}</button>
          </div>
        ) : (
          <>
            <div
              className={styles.drop}
              style={{ borderColor: dragOver ? accent : tk.cardBorder }}
              onClick={() => inputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                pick(e.dataTransfer.files[0]);
              }}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  inputRef.current?.click();
                }
              }}
            >
              <span className={styles.dropTitle}>{s.convDrop}</span>
              <span className={styles.hint}>{s.srHint}</span>
            </div>
            <div className={styles.privacy}>{s.srPrivacy}</div>
            {err && <div className={styles.error} role="alert">{err}</div>}
          </>
        )}

        <input
          ref={inputRef}
          type="file"
          accept={SHEET_ACCEPT}
          className={styles.hidden}
          onChange={(e) => {
            pick(e.target.files?.[0]);
            // Bir xil faylni qayta tanlash ham ishlasin
            e.target.value = "";
          }}
        />
      </div>
      {printing && report && <SheetReportPrint report={report} words={words} s={s} onDone={() => setPrinting(false)} />}
    </div>,
    document.body
  );
}
