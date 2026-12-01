import { ReactNode, Ref, useEffect, useRef, useState } from "react";
import { RiContactsBook2Line, RiCopperCoinLine, RiGlobalLine, RiHandCoinLine, RiMore2Fill } from "react-icons/ri";
import { MdCurrencyExchange, MdOutlineCreditCard, MdOutlineLocationOn, MdOutlineSavings } from "react-icons/md";
import HButton from "../common/HButton";
import Logo from "../common/Logo";
import type { Msg, ThemeTokens, ThinkStep, VoteFeedback } from "../../types/chat";
import DislikeFeedback from "./DislikeFeedback";
import ThoughtLine from "./ThoughtLine";
import type { ChatStaticStrings } from "../../types/i18n";
import { ACCENT, PRIMARY, PRIMARY_ON_DARK } from "./theme";
import MessageContent, { toPlainText } from "./MessageContent";
import { toNewAlphabet } from "../../utils/newAlphabet";
import TypingIndicator from "./TypingIndicator";
import styles from "./MessageArea.module.css";
import { docKind, parseDocMessage } from "../../services/documentService";

// Manba chiplari: bir hujjatning bir nechta bo'lagi kelishi mumkin — sarlavha
// bo'yicha takrorsiz, ko'pi bilan 4 tasi
const MAX_SOURCE_CHIPS = 4;
interface SourceChip {
  title: string;
  // Veb manba: havola (yangi tabda ochiladi) va domen nomi
  url?: string;
  domain?: string;
}
function uniqueSources(m: Msg): SourceChip[] {
  if (!m.sources?.length) return [];
  const seen = new Set<string>();
  const out: SourceChip[] = [];
  for (const x of m.sources) {
    const title = x.title.trim();
    const key = x.url || title;
    if (!title || seen.has(key)) continue;
    seen.add(key);
    let domain: string | undefined;
    if (x.kind === "web" && x.url) {
      try {
        domain = new URL(x.url).hostname.replace(/^www\./, "");
      } catch {
        domain = undefined;
      }
    }
    out.push(domain ? { title, url: x.url ?? undefined, domain } : { title });
  }
  return out.slice(0, MAX_SOURCE_CHIPS);
}

// Bo'sh holatdagi taklif chiplarining ikonkalari.
//
// TARTIB locales'dagi `sugg` massivi bilan BIR XIL bo'lishi shart — ikonka
// indeks bo'yicha olinadi. Yangi taklif qo'shilsa, bu yerga ham ikonka
// qo'shing (uchala tilda `sugg` bir xil tartibda).
//
// NEGA SHRIFT GLIFI EMAS: ilgari bu yerda "✦ ✎ ◷ ⊕ ⌂ ☎ ⇄" matn belgilari
// turardi. Ular interfeys shriftida yo'q, shuning uchun brauzer zaxiradan
// olardi — u yerda esa bu belgilarning faqat bitta, juda ingichka qalinligi
// bor va font-weight ularga ta'sir qilmasdi. Ustiga har OS'da boshqacha
// ko'rinardi (Windows'da ☎ qora "emoji" bo'lib chiqardi). react-icons
// komponentlari SVG — qalinligi bir xil, rangi currentColor, o'lchami CSS
// bilan boshqariladi.
const suggIcons = [
  RiHandCoinLine,          // Kredit turlari
  MdOutlineCreditCard,     // Bank kartalari
  MdOutlineSavings,        // Omonatlar
  RiGlobalLine,            // Xalqaro o'tkazmalar
  MdOutlineLocationOn,     // Filiallar
  RiContactsBook2Line,     // Xodimlar raqamlari
  MdCurrencyExchange,      // Valyuta kursi (RatesModal bilan bir xil ikonka)
];

// ISO vaqtni "14:05" ko'rinishida ko'rsatadi
function fmtTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
}

// Hover hint uchun to'liq sana-vaqt: "13.07.2026 9:41:32"
function fmtFullTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const day = String(d.getDate()).padStart(2, "0");
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit", hour12: false });
  return `${day}.${month}.${d.getFullYear()} ${time}`;
}

interface MessageAreaProps {
  scrollRef: Ref<HTMLDivElement>;
  isEmpty: boolean;
  hasMessages: boolean;
  greeting: string;
  // Bo'sh holatda salomlashuv ostidagi yordamchi kartalari (tor ekranda)
  tools?: ReactNode;
  // O'ngda yordamchilar paneli bor — salomlashuv uning ostiga kirmasin
  hasDock?: boolean;
  suggestions: readonly string[];
  onSuggestionClick: (label: string) => void;
  rawMsgs: Msg[];
  thinking: boolean;
  generating: boolean;
  // Backend yuborgan bosqichlar (javobning birinchi so'zigacha)
  liveSteps: ThinkStep[];
  onRegenerate: () => void;
  onEditResend: (id: string, text: string) => void;
  tk: ThemeTokens;
  isDark: boolean;
  s: ChatStaticStrings;
  onVote?: (id: string, vote: "up" | "down" | null, feedback?: VoteFeedback) => void;
  // Interfeys yangi alifboda ("uz_new") — bot javoblari ko'rsatishda o'giriladi
  newAlphabet?: boolean;
}

type Vote = "up" | "down";

export default function MessageArea({
  scrollRef, isEmpty, hasMessages, greeting, tools, hasDock = false, suggestions, onSuggestionClick, rawMsgs, thinking, generating, liveSteps, onRegenerate, onEditResend, tk, isDark, s, onVote, newAlphabet = false,
}: MessageAreaProps) {
  const accent = isDark ? PRIMARY_ON_DARK : ACCENT;
  // Backend javobni amaldagi lotinda yozadi (kesh, tekshiruv, jurnal shu
  // holatda qoladi) — yangi alifbo faqat ko'rsatish va nusxalashda. Butun
  // matn har safar qayta o'giriladi, oqimda "s" | "h" bo'linsa ham xato bo'lmaydi.
  const botText = (text: string) => (newAlphabet ? toNewAlphabet(text) : text);
  // Kod/jadval nusxalash tugmalari interfeys tilida
  const contentLabels = { copy: s.copy, copied: s.copied, copyTable: s.copyTable };
  const [copiedId, setCopiedId] = useState<string | null>(null);
  // Tahrirlanayotgan foydalanuvchi xabari (id) va uning matni
  const [editId, setEditId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  // Qaysi xabar ustidagi "..." menyu ochiq (hover'da chiqadigan menyu)
  const [menuId, setMenuId] = useState<string | null>(null);
  const menuWrapRef = useRef<HTMLDivElement | null>(null);

  // Menyu ochiq bo'lsa — tashqariga bosilganda yopamiz
  useEffect(() => {
    if (!menuId) return;
    const onDown = (e: MouseEvent) => {
      if (!menuWrapRef.current?.contains(e.target as Node)) setMenuId(null);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [menuId]);

  // Yuklanish (javob kutish) davomida o'tgan vaqtni soniyalab ko'rsatamiz —
  // uzoq kutishda foydalanuvchi jarayon ketayotganini bilib turadi.
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!(thinking || generating)) {
      setElapsed(0);
      return;
    }
    const start = Date.now();
    const id = setInterval(() => setElapsed((Date.now() - start) / 1000), 100);
    return () => clearInterval(id);
  }, [thinking, generating]);

  const startEdit = (m: Msg) => { setEditId(m.id); setEditText(m.text); };
  const cancelEdit = () => { setEditId(null); setEditText(""); };
  const saveEdit = (id: string) => {
    const t = editText.trim();
    if (t) onEditResend(id, t);
    cancelEdit();
  };

  const copyMsg = (m: Msg) => {
    navigator.clipboard?.writeText(toPlainText(m.role === "user" ? m.text : botText(m.text))).then(() => {
      setCopiedId(m.id);
      setTimeout(() => setCopiedId((id) => (id === m.id ? null : id)), 1400);
    });
  };

  // Dislike sababi paneli qaysi xabarda ochiq va "rahmat" yozuvi qaysida
  const [feedbackId, setFeedbackId] = useState<string | null>(null);
  const [thanksId, setThanksId] = useState<string | null>(null);

  // Bosilgan bahoni qayta bossa — bekor qiladi (toggle). Dislike darhol
  // saqlanadi, so'ng sabab so'raladi (majburiy emas).
  const vote = (id: string, v: Vote, current: Vote | null | undefined) => {
    const next = current === v ? null : v;
    onVote?.(id, next);
    setThanksId(null);
    setFeedbackId(next === "down" ? id : null);
  };
  const submitFeedback = (id: string, feedback: VoteFeedback) => {
    onVote?.(id, "down", feedback);
    setFeedbackId(null);
    setThanksId(id);
    setTimeout(() => setThanksId((x) => (x === id ? null : x)), 2500);
  };

  return (
    // role="log" + aria-live="polite" — bot javobi kelganda ekran o'quvchisi
    // uni O'QIYDI. Ilgari bu yo'q edi: ko'zi ojiz foydalanuvchi savol
    // yuborardi va javob kelgan-kelmaganini umuman bilmasdi.
    // "polite" (assertive emas) — foydalanuvchi gapirayotgan bo'lsa,
    // uni bo'lmasdan navbat kutadi.
    <div
      ref={scrollRef}
      className={styles.scrollArea}
      role="log"
      aria-live="polite"
      aria-relevant="additions text"
      aria-label={s.messagesRegion}
    >
      {isEmpty && (
        <div className={hasDock ? `${styles.emptyState} ${styles.withDock}` : styles.emptyState}>
          <div className={styles.greeting} style={{ color: tk.strong, whiteSpace: "pre-line" }}>{greeting}</div>
          {tools}
          <div className={styles.suggestions}>
            {suggestions.map((label, idx) => {
              // Taklif soni ikonka sonidan oshib ketsa ham chip chizilaveradi
              // (ikonkasiz) — ro'yxat mos kelmagani uchun sahifa qulamasin.
              const Icon = suggIcons[idx];
              return (
                <HButton
                  key={label}
                  onClick={() => onSuggestionClick(label)}
                  className={styles.suggestionChip}
                  baseStyle={{ border: "1px solid " + tk.cardBorder, color: tk.strong, boxShadow: tk.chipShadow }}
                  // Hover'da chegara BREND ko'kiga o'tadi (ilgari kulrang
                  // #CBD5E1 edi — shisha fonda qora ramkadek ko'rinardi)
                  hoverStyle={{ borderColor: isDark ? "rgba(90,120,224,.55)" : "rgba(64,89,190,.45)", transform: "translateY(-2px)", boxShadow: isDark ? "0 6px 18px rgba(0,0,0,.3)" : "0 4px 14px rgba(25, 48, 112,.1)" }}
                >
                  {Icon && <Icon className={styles.suggestionIcon} aria-hidden />}
                  {label}
                </HButton>
              );
            })}
          </div>
        </div>
      )}

      {hasMessages && (
        <div className={styles.thread}>
          {rawMsgs.map((m, idx) => {
            const isUser = m.role === "user";
            if (isUser) {
              // Har bir foydalanuvchi xabari ustida (hover) "..." menyu chiqadi —
              // undan Tahrirlash yoki Qayta yuborish tanlanadi. "Qayta yuborish"
              // shu xabarni (o'sha matn bilan) qaytadan yuboradi — sahifa
              // yangilangach javob tushib qolgan bo'lsa ham qo'l keladi.
              const isEditing = editId === m.id;
              return (
                <div key={m.id} className={`${styles.messageRow} ${styles.messageRowUser}`}>
                  <div className={styles.bubbleColUser}>
                    {isEditing ? (
                      <div className={styles.editBox} style={{ background: tk.card, borderColor: tk.cardBorder }}>
                        <textarea
                          className={styles.editArea}
                          value={editText}
                          onChange={(e) => setEditText(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveEdit(m.id); }
                            if (e.key === "Escape") cancelEdit();
                          }}
                          autoFocus
                          rows={Math.min(6, editText.split("\n").length)}
                          style={{ color: tk.strong }}
                        />
                        <div className={styles.editActions}>
                          <button onClick={cancelEdit} className={styles.editBtnGhost} style={{ color: tk.muted }}>{s.cancelEdit}</button>
                          <button onClick={() => saveEdit(m.id)} className={styles.editBtnPrimary} disabled={!editText.trim()}>{s.saveEdit}</button>
                        </div>
                      </div>
                    ) : (
                      (() => {
                        // Hujjatli xabar ("📎 fayl.xlsx" + yangi qatorda savol) — fayl kartochkasi + savol
                        const doc = parseDocMessage(m.text);
                        if (!doc) return <div className={styles.bubbleUser} style={{ background: tk.bubbleUser }}>{m.text}</div>;
                        const kind = docKind(doc.name);
                        return (
                          <div className={`${styles.bubbleUser} ${styles.bubbleDoc}`} style={{ background: tk.bubbleUser }}>
                            <div className={styles.docCard}>
                              <span className={styles.docIcon} style={{ background: kind.color }} aria-hidden="true">
                                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5" /></svg>
                              </span>
                              <span className={styles.docMeta}>
                                <span className={styles.docName} title={doc.name}>{doc.name}</span>
                                <span className={styles.docType}>{kind.label} · {s.docLabel}</span>
                              </span>
                            </div>
                            {doc.question && <div className={styles.docQuestion}>{doc.question}</div>}
                          </div>
                        );
                      })()
                    )}
                    {!isEditing && (
                      <div className={styles.userMeta}>
                        {/* Bot xabaridagi kabi — ustiga olib borilsa to'liq
                            sana va soat (sekundigacha) ko'rsatiladi. */}
                        {m.time && (
                          <span
                            className={`${styles.msgTimeUser} tip-end`}
                            data-tip={fmtFullTime(m.time)}
                            style={{ color: tk.muted }}
                          >
                            {fmtTime(m.time)}
                          </span>
                        )}
                        {!generating && !thinking && (
                          <div className={styles.msgMenuWrap} ref={menuId === m.id ? menuWrapRef : undefined}>
                            <button
                              onClick={() => setMenuId((cur) => (cur === m.id ? null : m.id))}
                              className={`${styles.msgMenuBtn} ${menuId === m.id ? styles.msgMenuBtnActive : ""}`}
                              aria-label={s.moreOptions}
                              aria-haspopup="menu"
                              aria-expanded={menuId === m.id}
                            >
                              <RiMore2Fill size={15} />
                            </button>
                            {menuId === m.id && (
                              <div role="menu" className={styles.msgMenu} style={{ background: tk.card, border: "1px solid " + tk.cardBorder, color: tk.strong }}>
                                <button role="menuitem" className={styles.msgMenuItem} onClick={() => { setMenuId(null); startEdit(m); }}>
                                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round"><path d="M12 20h9" /><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" /></svg>
                                  <span>{s.editMessage}</span>
                                </button>
                                <button role="menuitem" className={styles.msgMenuItem} onClick={() => { setMenuId(null); onEditResend(m.id, m.text); }}>
                                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round"><polyline points="23 4 23 10 17 10" /><polyline points="1 20 1 14 7 14" /><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" /></svg>
                                  <span>{s.resend}</span>
                                </button>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              );
            }

            const isLast = idx === rawMsgs.length - 1;
            const isStreaming = generating && isLast;
            // Amal tugmalari javob tugagach ko'rinadi; token hisoblagichi esa yozilish
            // paytida ham ko'rinadi (real vaqtda 1,2,3... sanab boradi).
            const showActions = !!m.text && !isStreaming;
            // To'xtatilgan xabarda token soni ma'nosiz (0 yoki taxminiy)
            // Streaming paytida token yuklanish indikatorida ko'rsatiladi — bu yerda
            // faqat javob tugagach (yakuniy aniq son) ko'rsatamiz (takror bo'lmasin).
            // Javob tugagach hisoblagich DOIM ko'rinadi (0 bo'lsa ham) — ilgari
            // "> 0" sharti tayyor javoblarda uni yashirib, "goh bor, goh yo'q" edi.
            const hasTokens = !!m.debug && !!m.text && !isStreaming && !m.interrupted;
            const showFooter = showActions || hasTokens;
            const v = m.vote;

            return (
              <div key={m.id} className={`${styles.messageRow} ${styles.messageRowBot}`}>
                <div className={styles.botAvatar}><Logo size={17} /></div>
                <div className={styles.botCol}>
                  {m.thought && (
                    <ThoughtLine
                      working={false}
                      seconds={m.thought.seconds}
                      steps={m.thought.steps}
                      s={s}
                      color={tk.muted}
                      accent={accent}
                    />
                  )}
                  {!!m.text && (
                    <div className={`${styles.bubble} ${styles.bubbleBot}`} style={{ background: tk.bubble, color: tk.strong, border: "1px solid " + tk.cardBorder, boxShadow: isDark ? "none" : "0 1px 2px rgba(25, 48, 112,.04)" }}>
                      <MessageContent text={botText(m.text)} labels={contentLabels} />
                    </div>
                  )}
                  {/* Javob qaysi hujjatlarga tayangani — yozib bo'lingach ko'rinadi */}
                  {!isStreaming && !!m.text && uniqueSources(m).length > 0 && (
                    <div className={styles.sources} style={{ color: tk.muted }}>
                      <span className={styles.sourcesLabel}>{s.sourcesLabel}:</span>
                      {uniqueSources(m).map((src, i) =>
                        src.url ? (
                          <a
                            key={src.url}
                            href={src.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className={`${styles.sourceChip} ${styles.sourceLink}`}
                            style={{ border: "1px solid " + tk.cardBorder, color: tk.strong, background: tk.card }}
                            title={`${src.title} — ${src.url}`}
                          >
                            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10" /><line x1="2" y1="12" x2="22" y2="12" /><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" /></svg>
                            <span className={styles.sourceTitle}>[{i + 1}] {src.domain}</span>
                          </a>
                        ) : (
                          <span
                            key={src.title}
                            className={styles.sourceChip}
                            style={{ border: "1px solid " + tk.cardBorder, color: tk.strong, background: tk.card }}
                            title={src.title}
                          >
                            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /></svg>
                            <span className={styles.sourceTitle}>{src.title}</span>
                          </span>
                        ),
                      )}
                    </div>
                  )}
                  {m.interrupted && (
                    <div className={styles.interrupted} style={{ color: tk.muted }}>
                      <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
                      <span>{s.interrupted}</span>
                      {/* Matnsiz to'xtatilgan javobda amal tugmalari yo'q — qayta yaratish shu yerda */}
                      {!m.text && isLast && !generating && (
                        <button onClick={onRegenerate} className={styles.actBtn} data-tip={s.regenerate} aria-label={s.regenerate}>
                          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><polyline points="23 4 23 10 17 10" /><polyline points="1 20 1 14 7 14" /><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" /></svg>
                        </button>
                      )}
                    </div>
                  )}

                  {showFooter && (
                    <div className={styles.footerRow} style={{ color: tk.muted }}>
                    {showActions && (
                    <div className={styles.actions}>
                      <button onClick={() => copyMsg(m)} className={styles.actBtn} data-tip={copiedId === m.id ? s.copied : s.copy} aria-label={copiedId === m.id ? s.copied : s.copy}>
                        {copiedId === m.id ? (
                          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#059669" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><polyline points="20 6 9 17 4 12" /></svg>
                        ) : (
                          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" /></svg>
                        )}
                      </button>

                      <button onClick={() => vote(m.id, "up", v)} className={`${styles.actBtn} ${v === "up" ? styles.actBtnUp : ""}`} data-tip={s.goodResponse} aria-label={s.goodResponse} aria-pressed={v === "up"}>
                        <svg width="15" height="15" viewBox="0 0 24 24" fill={v === "up" ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M7 10v12" /><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z" /></svg>
                      </button>

                      <button onClick={() => vote(m.id, "down", v)} className={`${styles.actBtn} ${v === "down" ? styles.actBtnDown : ""}`} data-tip={s.badResponse} aria-label={s.badResponse} aria-pressed={v === "down"}>
                        <svg width="15" height="15" viewBox="0 0 24 24" fill={v === "down" ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M17 14V2" /><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z" /></svg>
                      </button>

                      {isLast && (
                        <button onClick={onRegenerate} className={styles.actBtn} data-tip={s.regenerate} aria-label={s.regenerate}>
                          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><polyline points="23 4 23 10 17 10" /><polyline points="1 20 1 14 7 14" /><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" /></svg>
                        </button>
                      )}
                    </div>
                    )}
                    {/* Real-time token hisoblagichi — javob yozilishi bilan son o'zgaradi
                        (streaming paytida ham). finishReason === "length" bo'lsa — qizil. */}
                    {m.debug && !!m.text && (m.debug.completionTokens > 0 || !isStreaming) && (
                      <span
                        className={styles.tokenMeter}
                        style={{ color: m.debug.finishReason === "length" ? "#DC2626" : tk.muted }}
                      >
                        <RiCopperCoinLine
                          size={13}
                          style={{ color: m.debug.finishReason === "length" ? "#DC2626" : (isDark ? PRIMARY_ON_DARK : ACCENT) }}
                        />
                        {/* Keshdan berilgan javob — model chaqirilmagan (backend finish_reason="cached") */}
                        {m.debug.finishReason === "cached" ? s.answerFromCache : `${m.debug.completionTokens} token`}
                      </span>
                    )}
                    {!isStreaming && m.time && (
                      <span className={`${styles.msgTimeBot} tip-end`} data-tip={fmtFullTime(m.time)}>
                        {fmtTime(m.time)}
                      </span>
                    )}
                    </div>
                  )}
                  {/* "Keyingi savol" takliflari — faqat oxirgi javobda, yozish tugagach */}
                  {isLast && !generating && !thinking && !!m.suggestions?.length && (
                    <div className={styles.followups} aria-label={s.followupLabel}>
                      <span className={styles.followupLabel} style={{ color: tk.muted }}>{s.followupLabel}</span>
                      {m.suggestions.map((q) => (
                        <button
                          key={q}
                          type="button"
                          className={styles.followupChip}
                          style={{ border: "1px solid " + tk.cardBorder, color: tk.strong, background: tk.card }}
                          onClick={() => onSuggestionClick(q)}
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  )}
                  {feedbackId === m.id && v === "down" && (
                    <DislikeFeedback
                      s={s}
                      tk={tk}
                      accent={accent}
                      onSubmit={(reason, comment) => submitFeedback(m.id, { reason, comment })}
                      onClose={() => setFeedbackId(null)}
                    />
                  )}
                  {thanksId === m.id && (
                    <div className={styles.feedbackThanks} style={{ color: tk.muted }} role="status">
                      {s.dislikeThanks}
                    </div>
                  )}
                </div>
              </div>
            );
          })}

          {/* Birinchi so'zgacha — "O'ylayapman… 2.2s" va backend bosqichlari */}
          {thinking && (
            <div className={styles.typingRow}>
              <div className={styles.botAvatar}><Logo size={17} /></div>
              <div className={styles.botCol}>
                <ThoughtLine working seconds={elapsed} steps={liveSteps} s={s} color={tk.muted} accent={accent} />
              </div>
            </div>
          )}
          {/* Javob yozilayotganda — matn ostida "yozyapti" nuqtalari */}
          {generating && !thinking && (
            <div className={styles.typingRow}>
              <div className={styles.botAvatar}><Logo size={17} /></div>
              <div className={styles.typingBubble} style={{ background: tk.card, border: "1px solid " + tk.cardBorder }}>
                <TypingIndicator color={isDark ? "#8195E6" : "#4059BE"} />
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
