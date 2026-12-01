import { useState } from "react";
import { MdOutlineAdminPanelSettings } from "react-icons/md";
import { LuBadgeHelp } from "react-icons/lu";
import LangSwitcher from "../LangSwitcher";
import ThemeToggle from "./ThemeToggle";
import NotificationsBell from "./NotificationsBell";
import ReportModal from "./ReportModal";
import HButton from "../common/HButton";
import ChatExportMenu from "./ChatExportMenu";
import StarBorder from "../common/StarBorder";
import { ACCENT } from "./theme";
import type { Lang } from "../../types/lang";
import type { Msg, ThemeTokens } from "../../types/chat";
import type { ChatStaticStrings } from "../../types/i18n";
import styles from "./ChatHeader.module.css";

interface ChatHeaderProps {
  title: string;
  lang: Lang;
  setLang: (l: Lang) => void;
  isDark: boolean;
  onToggleTheme: () => void;
  tk: ThemeTokens;
  isAdmin?: boolean;
  onAdmin?: () => void;
  editableTitle?: boolean;
  onRenameTitle?: (next: string) => void;
  // Yuklab olish (Word / PDF) — saqlangan suhbat va xabarlar bo'lsa
  exportSessionId?: string;
  exportMessages?: Msg[];
  s: ChatStaticStrings;
}

export default function ChatHeader({
  title, lang, setLang, isDark, onToggleTheme, tk, isAdmin, onAdmin, editableTitle, onRenameTitle,
  exportSessionId, exportMessages, s,
}: ChatHeaderProps) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(title);
  const [reportOpen, setReportOpen] = useState(false);

  // Navbar tugmalari chetidagi aylanuvchi nur: dark'da oq, light'da brend ko'k
  const star = (node: React.ReactNode, radius = 10) => (
    <StarBorder color={isDark ? "#ffffff" : ACCENT} theme={isDark ? "dark" : "light"} radius={radius}>
      {node}
    </StarBorder>
  );

  const startEdit = () => {
    if (!editableTitle || !onRenameTitle) return;
    setValue(title);
    setEditing(true);
  };
  const commit = () => {
    const next = value.trim();
    if (next && next !== title) onRenameTitle?.(next);
    setEditing(false);
  };

  return (
    <header className={styles.header} style={{ borderBottom: "none", background: "transparent" }}>
      <div className={styles.left}>
        {editing ? (
          <input
            autoFocus
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Enter") commit();
              if (e.key === "Escape") setEditing(false);
            }}
            className={`${styles.title} ${styles.titleInput}`}
            style={{ color: tk.strong }}
          />
        ) : (
          <>
            <div
              className={styles.title}
              style={{ color: tk.strong, cursor: editableTitle ? "text" : "default" }}
              onDoubleClick={startEdit}
              data-tip={editableTitle ? "Nomini o‘zgartirish uchun ikki marta bosing" : undefined}
            >
              {title}
            </div>
            {editableTitle && (
              <button onClick={startEdit} data-tip="Suhbat nomini tahrirlash" aria-label="Suhbat nomini tahrirlash" className={styles.renameBtn} style={{ color: tk.muted }}>
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" /><path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4Z" /></svg>
              </button>
            )}
            {exportSessionId && !!exportMessages?.length && (
              <ChatExportMenu
                sessionId={exportSessionId}
                title={title}
                messages={exportMessages}
                lang={lang}
                tk={tk}
                s={s}
              />
            )}
          </>
        )}
      </div>

      <div className={styles.right}>
        {/* Portalga ("Platformalar") qaytish tugmasi endi sidebar pastida
            (Sidebar.tsx) — header'da takrorlanmaydi */}
        {isAdmin && star(
          <HButton
            onClick={() => onAdmin?.()}
            data-tip={s.adminPanel}
            aria-label={s.adminPanel}
            className={`${styles.adminBtn} tu-shiny tu-shiny-always`}
            baseStyle={{ border: "1px solid var(--tu-glass-border)", color: isDark ? "#E2E8F0" : "#193070", backdropFilter: "var(--tu-glass-blur)", WebkitBackdropFilter: "var(--tu-glass-blur)" }}
            /* Fon hover'i CSS'da (.adminBtn:hover) — bu yerda `background`
             berilsa, u qisqartma xossa bo'lgani uchun gradientni o'chirardi */
          hoverStyle={{ transform: "translateY(-1px)" }}
          >
            <MdOutlineAdminPanelSettings size={20} />
          </HButton>
        )}
        {/* Qo'shimcha yordamchilar (kurs, kalkulyator, ...) — MiniApps.tsx da */}
        {star(<HButton
          onClick={() => setReportOpen(true)}
          data-tip={s.report}
          aria-label={s.report}
          aria-haspopup="dialog"
          className={`${styles.adminBtn} tu-shiny`}
          baseStyle={{ border: "1px solid var(--tu-glass-border)", color: isDark ? "#E2E8F0" : "#193070", backdropFilter: "var(--tu-glass-blur)", WebkitBackdropFilter: "var(--tu-glass-blur)" }}
          hoverStyle={{ transform: "translateY(-1px)" }}
        >
          <LuBadgeHelp size={19} />
        </HButton>)}
        {star(<NotificationsBell tk={tk} isDark={isDark} s={s} />)}
        {star(<LangSwitcher lang={lang} onChange={setLang} theme={isDark ? "dark" : "light"} align="right" tip={s.selectLanguage} />, 11)}
        {star(<ThemeToggle isDark={isDark} onToggle={onToggleTheme} tk={tk} label={isDark ? s.dayMode : s.nightMode} />, 15)}
      </div>

      {reportOpen && (
        <ReportModal tk={tk} isDark={isDark} s={s} onClose={() => setReportOpen(false)} />
      )}

    </header>
  );
}
