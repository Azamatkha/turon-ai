import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { MdChevronRight, MdDialpad, MdFolder } from "react-icons/md";
import {
  fetchDirectoryStaff,
  fetchDirectoryStructure,
  type DirectoryEntry,
  type DirectoryUnit,
} from "../../services/directoryService";
import { ACCENT, PRIMARY_ON_DARK } from "./theme";
import type { ThemeTokens } from "../../types/chat";
import type { ChatStaticStrings } from "../../types/i18n";
import { useModalA11y } from "../../hooks/useModalA11y";
import styles from "./DirectoryModal.module.css";

interface DirectoryModalProps {
  tk: ThemeTokens;
  isDark: boolean;
  s: ChatStaticStrings;
  onClose: () => void;
}

// Backend ham shu chegarani tekshiradi (usecases/directory.py -> MIN_SEARCH_LEN)
const MIN_SEARCH_LEN = 2;

/**
 * Ichki raqamlar ma'lumotnomasi: tarkibiy tuzilma bo'ylab bo'limma-bo'lim
 * kiriladi -> xodimlar -> tanlangan xodimning lavozimi, bo'limi va IP raqami.
 * Qidiruv ochiq bo'lim (va quyi bo'limlari) ichida, boshida — butun bankda.
 * Telefon va boshqa shaxsiy ma'lumotlar ATAYLAB ko'rsatilmaydi (backend ham
 * qaytarmaydi).
 */
export default function DirectoryModal({ tk, isDark, s, onClose }: DirectoryModalProps) {
  const [units, setUnits] = useState<DirectoryUnit[] | null>(null);
  const [unitId, setUnitId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<DirectoryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [selected, setSelected] = useState<DirectoryEntry | null>(null);

  const accent = isDark ? PRIMARY_ON_DARK : ACCENT;
  const cardBg = "var(--tu-glass-bg-soft)";

  const byId = useMemo(() => new Map((units ?? []).map((u) => [u.id, u])), [units]);
  const unit = unitId ? byId.get(unitId) : undefined;
  const parentId = unit?.parent_id && byId.has(unit.parent_id) ? unit.parent_id : null;
  // Otasi ro'yxatda yo'q bo'lim ildizda ko'rinadi
  const children = useMemo(
    () => (units ?? []).filter((u) => (u.parent_id && byId.has(u.parent_id) ? u.parent_id : null) === unitId),
    [units, byId, unitId],
  );
  const openUnit = (id: string | null) => {
    setUnitId(id);
    setQuery("");
    setItems([]);
  };

  // Esc: kartochka -> bo'lim -> yuqori bo'lim -> oyna yopiladi
  const modalRef = useModalA11y<HTMLDivElement>(() => {
    if (selected) setSelected(null);
    else if (unit) openUnit(parentId);
    else onClose();
  });

  useEffect(() => {
    fetchDirectoryStructure()
      .then(setUnits)
      .catch(() => {
        // Tuzilma kelmasa ham ism bo'yicha qidiruv ishlasin
        setUnits([]);
        setFailed(true);
      });
  }, []);

  const q = query.trim();
  const searching = q.length >= MIN_SEARCH_LEN;
  const canSearch = Boolean(unitId) || searching;

  // Bo'lim yoki qidiruv o'zgarsa — ro'yxat qayta yuklanadi (yozish paytida
  // har harfda so'rov ketmasin — 300ms kutiladi)
  useEffect(() => {
    if (!canSearch) {
      setItems([]);
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    const id = setTimeout(() => {
      fetchDirectoryStaff({ unit: unitId ?? undefined, q: searching ? q : undefined })
        .then((res) => {
          if (!alive) return;
          setItems(res);
          setFailed(false);
        })
        .catch(() => alive && setFailed(true))
        .finally(() => alive && setLoading(false));
    }, searching ? 300 : 0);
    return () => {
      alive = false;
      clearTimeout(id);
    };
  }, [unitId, q, searching, canSearch]);

  const fieldStyle = { background: cardBg, color: tk.input, borderColor: tk.cardBorder };

  return createPortal(
    <div className={styles.overlay} onClick={onClose}>
      <div
        ref={modalRef}
        className={styles.modal}
        style={{ background: tk.card, border: `1px solid ${tk.cardBorder}` }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={s.dirTitle}
      >
        <div className={styles.head}>
          <div className={styles.headTitle} style={{ color: tk.strong }}>
            <MdDialpad size={21} color={accent} />
            {s.dirTitle}
          </div>
          <button className={styles.closeBtn} style={{ color: tk.muted }} onClick={onClose} aria-label={s.close}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><line x1="6" y1="6" x2="18" y2="18" /><line x1="18" y1="6" x2="6" y2="18" /></svg>
          </button>
        </div>

        {selected ? (
          <div className={styles.body}>
            <button type="button" className={styles.backBtn} style={{ color: accent }} onClick={() => setSelected(null)}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m15 18-6-6 6-6" /></svg>
              {s.dirBack}
            </button>
            <div className={styles.card} style={{ background: cardBg, borderColor: tk.cardBorder }}>
              <div className={styles.avatar}>{selected.full_name.charAt(0).toUpperCase()}</div>
              <div className={styles.cardName} style={{ color: tk.strong }}>{selected.full_name}</div>
              <dl className={styles.facts}>
                <div className={styles.fact}>
                  <dt style={{ color: tk.muted }}>{s.dirPosition}</dt>
                  <dd style={{ color: tk.strong }}>{selected.position || "—"}</dd>
                </div>
                <div className={styles.fact}>
                  <dt style={{ color: tk.muted }}>{s.dirDepartment}</dt>
                  <dd style={{ color: tk.strong }}>{selected.department || "—"}</dd>
                </div>
              </dl>
              <div className={styles.ipBox} style={{ borderColor: tk.cardBorder }}>
                <span className={styles.ipLabel} style={{ color: tk.muted }}>{s.dirIp}</span>
                {selected.ip_number ? (
                  <span className={styles.ipValue} style={{ color: accent }}>{selected.ip_number}</span>
                ) : (
                  <span className={styles.ipNone} style={{ color: tk.disc }}>{s.dirNoIp}</span>
                )}
              </div>
            </div>
          </div>
        ) : (
          <div className={styles.body}>
            <input
              className={styles.input}
              value={query}
              maxLength={60}
              placeholder={s.dirSearchPh}
              onChange={(e) => setQuery(e.target.value)}
              style={fieldStyle}
              aria-label={s.dirSearchPh}
            />

            {unit && (
              <button type="button" className={styles.unitHead} style={{ color: accent }} onClick={() => openUnit(parentId)} aria-label={s.dirUp}>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m15 18-6-6 6-6" /></svg>
                <span className={styles.unitName} title={unit.name}>{unit.name}</span>
              </button>
            )}

            <div className={styles.list} aria-busy={loading}>
              {failed ? (
                <div className={styles.state} style={{ color: "#DC2626" }}>{s.dirError}</div>
              ) : units === null ? (
                <div className={styles.state} style={{ color: tk.muted }}>{s.dirLoading}</div>
              ) : (
                <>
                {!searching && children.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    className={styles.row}
                    style={{ borderColor: tk.cardBorder }}
                    onClick={() => openUnit(c.id)}
                  >
                    <MdFolder className={styles.unitIcon} size={22} color={accent} aria-hidden="true" />
                    <span className={`${styles.rowBody} ${styles.unitName}`} style={{ color: tk.strong }} title={c.name}>{c.name}</span>
                    <MdChevronRight className={styles.unitIcon} size={20} color={tk.muted} aria-hidden="true" />
                  </button>
                ))}
                {items.map((u) => (
                  <button
                    key={u.id}
                    type="button"
                    className={styles.row}
                    style={{ borderColor: tk.cardBorder }}
                    onClick={() => setSelected(u)}
                  >
                    <span className={styles.rowAvatar}>{u.full_name.charAt(0).toUpperCase()}</span>
                    <span className={styles.rowBody}>
                      <span className={styles.rowName} style={{ color: tk.strong }}>{u.full_name}</span>
                      <span className={styles.rowSub} style={{ color: tk.muted }}>
                        {/* Qidiruvda natijalar turli bo'limdan — bo'lim ham ko'rinsin */}
                        {[u.position, searching ? u.department : null].filter(Boolean).join(" · ") || "—"}
                      </span>
                    </span>
                    {u.ip_number && (
                      <span className={styles.rowIp} style={{ color: accent }}>{u.ip_number}</span>
                    )}
                  </button>
                ))}
                {items.length === 0 && (searching || children.length === 0) && (
                  <div className={styles.state} style={{ color: tk.muted }}>
                    {loading && canSearch ? s.dirLoading : canSearch ? s.dirEmpty : s.dirHint}
                  </div>
                )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>,
    document.body
  );
}
