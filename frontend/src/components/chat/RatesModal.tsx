import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { MdCurrencyExchange } from "react-icons/md";
import type { ThemeTokens } from "../../types/chat";
import type { ChatStaticStrings } from "../../types/i18n";
import { fetchRates, type RateRow, type RatesResult } from "../../services/ratesService";
import { ACCENT, PRIMARY_ON_DARK } from "./theme";
import { useModalA11y } from "../../hooks/useModalA11y";
import styles from "./RatesModal.module.css";

interface RatesModalProps {
  tk: ThemeTokens;
  isDark: boolean;
  s: ChatStaticStrings;
  onClose: () => void;
}

// O'sish/tushish ranglari — mavzudan qat'i nazar bir xil ma'noda o'qiladi.
const UP = "#16A34A";
const DOWN = "#DC2626";

// Valyuta kodi -> davlat kodi (flag-icons uchun). "USD" qisqartmasini hamma
// ham bilavermaydi, bayroq esa darrov tanildi — LangSwitcher'dagi kabi.
// DIQQAT: bu yerga yangi valyuta qo'shsangiz, `styles/flags.css` ga ham
// mos bayroqni qo'shing — aks holda bayroq o'rni bo'sh chiqadi.
const FLAG_COUNTRY: Record<string, string> = {
  USD: "us", EUR: "eu", GBP: "gb", JPY: "jp", CHF: "ch",
  RUB: "ru", KZT: "kz", CNY: "cn", TRY: "tr", KRW: "kr",
  AED: "ae", SAR: "sa", UZS: "uz",
};

const FLAG_SIZE = 26;

/** Dumaloq bayroq. Kod ro'yxatda bo'lmasa hech narsa ko'rsatilmaydi —
 *  noto'g'ri bayroqdan ko'ra bo'sh joy yaxshi.
 *
 *  O'lcham CSS'da emas, INLINE beriladi (LangSwitcher'dagi kabi): flag-icons
 *  paketining global `.fi` klassi ham en/bo'yni belgilaydi va CSS modulidagi
 *  qoidani bosib ketardi — bayroq doira o'rniga ensiz oval bo'lib chiqardi. */
function Flag({ code }: { code: string }) {
  const country = FLAG_COUNTRY[code.toUpperCase()];
  const box = { width: FLAG_SIZE, height: FLAG_SIZE };
  if (!country) return <span style={{ ...box, flex: "0 0 auto" }} />;
  return <span className={`fi fi-${country} fis ${styles.flag}`} style={box} />;
}

// 11850 -> "11 850", 11934.61 -> "11 934,61"
function money(n: number): string {
  const whole = Math.trunc(Math.abs(n));
  const frac = Math.round((Math.abs(n) - whole) * 100);
  const grouped = whole.toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const text = frac ? `${grouped},${frac.toString().padStart(2, "0")}` : grouped;
  return n < 0 ? `-${text}` : text;
}

/** Qiymat + uning o'zgarishi. Qiymat bo'lmasa chiziqcha ko'rsatiladi —
 *  ilova va bankomat jadvallarida ba'zi valyutalar bo'yicha sotish kursi
 *  umuman e'lon qilinmaydi. */
function Cell({ value, delta, muted }: { value: number | null; delta: number | null; muted: string }) {
  if (value === null) {
    return <span style={{ color: muted }}>—</span>;
  }
  return (
    <span className={styles.cellValue}>
      {money(value)}
      {delta ? (
        <span className={styles.delta} style={{ color: delta > 0 ? UP : DOWN }}>
          {delta > 0 ? "▲" : "▼"} {money(Math.abs(delta))}
        </span>
      ) : null}
    </span>
  );
}

export default function RatesModal({ tk, isDark, s, onClose }: RatesModalProps) {
  const accent = isDark ? PRIMARY_ON_DARK : ACCENT;
  const cardBg = "var(--tu-glass-bg-soft)";

  const [data, setData] = useState<RatesResult | null>(null);
  const [error, setError] = useState(false);
  const [tab, setTab] = useState(0);

  useEffect(() => {
    let alive = true;
    fetchRates()
      .then((r) => alive && setData(r))
      .catch(() => alive && setError(true));
    return () => {
      alive = false;
    };
  }, []);

  // Esc, Tab-tuzoq va fokusni qaytarish — umumiy hook
  const modalRef = useModalA11y<HTMLDivElement>(onClose);

  const channels = data?.channels ?? [];
  const rows: RateRow[] = useMemo(
    () => channels[tab]?.rows ?? [],
    [channels, tab],
  );

  // Summa hisoblagichi — faqat shu oynada, olingan kurslardan (API o'zgarmaydi).
  // Ikkala yo'nalish birga ko'rsatiladi: "sotib olish" va "sotish" kurslarini
  // adashtirmaslik uchun har bir natija yonida qaysi kurs ishlatilgani yoziladi.
  const [amountText, setAmountText] = useState("");
  const [code, setCode] = useState("USD");
  const calcRow = rows.find((r) => r.code === code) ?? rows[0];
  const amount = Number(amountText.replace(/\s/g, "").replace(",", "."));
  const hasAmount = amountText.trim() !== "" && Number.isFinite(amount) && amount > 0;
  const calcLines = !calcRow || !hasAmount
    ? []
    : ([
        [s.ratesYouBuy, calcRow.sell],
        [s.ratesYouSell, calcRow.buy],
        [s.ratesByCb, calcRow.cb],
      ] as const).filter(
        (line): line is readonly [string, number] => line[1] !== null,
      );

  return createPortal(
    <div className={styles.overlay} onClick={onClose}>
      <div
        ref={modalRef}
        role="dialog"
        aria-modal="true"
        aria-label={s.ratesHeading}
        className={styles.modal}
        style={{ background: tk.card, border: `1px solid ${tk.cardBorder}` }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className={styles.scroll}>
          <div className={styles.head}>
            <div className={styles.headTitle} style={{ color: tk.strong }}>
              <MdCurrencyExchange size={19} color={accent} />
              {s.ratesHeading}
            </div>
            <button
              className={styles.closeBtn}
              style={{ color: tk.muted }}
              onClick={onClose}
              aria-label={s.close}
              onMouseEnter={(e) => (e.currentTarget.style.background = cardBg)}
              onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><line x1="6" y1="6" x2="18" y2="18" /><line x1="18" y1="6" x2="6" y2="18" /></svg>
            </button>
          </div>

          {error || (data && channels.length === 0) ? (
            <div className={styles.empty} style={{ color: tk.muted }}>
              {error ? s.ratesError : s.ratesEmpty}
            </div>
          ) : !data ? (
            <div className={styles.empty} style={{ color: tk.muted }}>
              {s.ratesLoading}
            </div>
          ) : (
            <>
              {data.stamp && (
                <div className={styles.stamp} style={{ color: tk.muted }}>
                  {data.stamp}
                </div>
              )}

              <div className={styles.tabs} style={{ background: cardBg }}>
                {channels.map((c, i) => (
                  <button
                    key={c.key}
                    className={styles.tab}
                    onClick={() => setTab(i)}
                    style={{
                      background: i === tab ? tk.card : "transparent",
                      color: i === tab ? accent : tk.muted,
                      boxShadow: i === tab ? "0 2px 8px rgba(15,23,42,.14)" : "none",
                    }}
                  >
                    {c.label}
                  </button>
                ))}
              </div>

              {rows.length > 0 && (
                <div className={styles.calc} style={{ background: cardBg }}>
                  <div className={styles.calcTitle} style={{ color: tk.strong }}>
                    {s.ratesCalcTitle}
                  </div>
                  <div className={styles.calcInputs}>
                    <input
                      className={styles.amountInput}
                      style={{ background: tk.card, color: tk.strong, border: `1px solid ${tk.cardBorder}` }}
                      inputMode="decimal"
                      placeholder={s.ratesAmount}
                      aria-label={s.ratesAmount}
                      value={amountText}
                      onChange={(e) => setAmountText(e.target.value.replace(/[^\d\s.,]/g, ""))}
                    />
                    <select
                      className={styles.codeSelect}
                      style={{ background: tk.card, color: tk.strong, border: `1px solid ${tk.cardBorder}` }}
                      aria-label={s.ratesCurrency}
                      value={calcRow?.code ?? ""}
                      onChange={(e) => setCode(e.target.value)}
                    >
                      {rows.map((r) => (
                        <option key={r.code} value={r.code}>{r.code}</option>
                      ))}
                    </select>
                  </div>
                  {calcLines.map(([label, rate]) => (
                    <div key={label} className={styles.calcLine}>
                      <span style={{ color: tk.muted }}>
                        {label} <span className={styles.calcRate}>({s.ratesRate} {money(rate)})</span>
                      </span>
                      <span className={styles.calcSum} style={{ color: tk.strong }}>
                        {money(Math.round(amount * rate * 100) / 100)} {s.ratesSom}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr style={{ color: tk.muted }}>
                      <th className={styles.thLeft}>{s.ratesCurrency}</th>
                      <th>{s.ratesBuy}</th>
                      <th>{s.ratesSell}</th>
                      <th>{s.ratesCb}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.code} style={{ borderTop: `1px solid ${tk.cardBorder}` }}>
                        <td className={styles.thLeft}>
                          <div className={styles.currency}>
                            <Flag code={r.code} />
                            <div>
                              <div className={styles.code} style={{ color: tk.strong }}>{r.code}</div>
                              <div className={styles.name} style={{ color: tk.muted }}>{r.name}</div>
                            </div>
                          </div>
                        </td>
                        <td style={{ color: tk.strong }}>
                          <Cell value={r.buy} delta={r.delta_buy} muted={tk.muted} />
                        </td>
                        <td style={{ color: tk.strong }}>
                          <Cell value={r.sell} delta={r.delta_sell} muted={tk.muted} />
                        </td>
                        <td style={{ color: tk.strong }}>
                          <Cell value={r.cb} delta={r.delta_cb} muted={tk.muted} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className={styles.note} style={{ color: tk.muted }}>
                {s.ratesDeltaNote}
              </div>
            </>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
