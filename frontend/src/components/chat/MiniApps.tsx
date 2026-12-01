import { useState, type ReactNode } from "react";
import { MdCurrencyExchange, MdDialpad, MdInsights, MdOndemandVideo, MdPictureAsPdf } from "react-icons/md";
import { FaCalculator } from "react-icons/fa6";
import CalculatorModal from "./CalculatorModal";
import ConverterModal from "./ConverterModal";
import DirectoryModal from "./DirectoryModal";
import GuidesModal from "./GuidesModal";
import RatesModal from "./RatesModal";
import SheetReportModal from "./SheetReportModal";
import { ACCENT, PRIMARY_ON_DARK } from "./theme";
import type { Lang } from "../../types/lang";
import type { ThemeTokens } from "../../types/chat";
import type { ChatStaticStrings } from "../../types/i18n";
import styles from "./MiniApps.module.css";

// Excel hisobot hozircha foydalanuvchiga ko'rsatilmaydi (kodi va endpointi
// joyida). Qaytarish uchun shu qiymatni true qilish yetarli.
const SHEET_REPORT_ENABLED: boolean = false;

type MiniAppId = "rates" | "calculator" | "converter" | "sheet" | "directory" | "guides";

interface MiniApp {
  id: MiniAppId;
  label: string;
  hint: string;
  icon: ReactNode;
}

// Yangi yordamchi qo'shish: shu ro'yxatga bitta yozuv + MiniAppModal'ga oynasi
function miniApps(s: ChatStaticStrings): MiniApp[] {
  return [
    { id: "rates", label: s.rates, hint: s.ratesHint, icon: <MdCurrencyExchange /> },
    { id: "calculator", label: s.calculator, hint: s.calculatorHint, icon: <FaCalculator /> },
    { id: "converter", label: s.convTitle, hint: s.convCardHint, icon: <MdPictureAsPdf /> },
    ...(SHEET_REPORT_ENABLED
      ? [{ id: "sheet" as const, label: s.srTitle, hint: "", icon: <MdInsights /> }]
      : []),
    { id: "directory", label: s.dirTitle, hint: s.dirCardHint, icon: <MdDialpad /> },
    { id: "guides", label: s.guidesTitle, hint: s.guidesHint, icon: <MdOndemandVideo /> },
  ];
}

interface MiniAppsProps {
  /** "cards" — bo'sh sahifa markazida, "strip" — suhbatda yozish joyi ustida */
  variant: "cards" | "strip";
  tk: ThemeTokens;
  isDark: boolean;
  lang: Lang;
  s: ChatStaticStrings;
}

/** Qo'shimcha yordamchilar: kartalar (yoki ixcham qator) va ularning oynalari. */
export default function MiniApps({ variant, tk, isDark, lang, s }: MiniAppsProps) {
  const [openId, setOpenId] = useState<MiniAppId | null>(null);
  const close = () => setOpenId(null);
  const modal = { tk, isDark, s, onClose: close };
  const cards = variant === "cards";

  return (
    <>
      <nav className={cards ? styles.cards : styles.strip} aria-label={s.miniApps}>
        {miniApps(s).map((app) => (
          <button
            key={app.id}
            type="button"
            className={cards ? styles.card : styles.pill}
            style={{ background: tk.card, borderColor: tk.cardBorder, color: tk.strong, boxShadow: tk.chipShadow }}
            aria-haspopup="dialog"
            onClick={() => setOpenId(app.id)}
          >
            <span className={styles.icon} style={{ color: isDark ? PRIMARY_ON_DARK : ACCENT }} aria-hidden="true">
              {app.icon}
            </span>
            <span className={styles.label}>{app.label}</span>
            {cards && app.hint && <span className={styles.hint} style={{ color: tk.muted }}>{app.hint}</span>}
          </button>
        ))}
      </nav>

      {openId === "rates" && <RatesModal {...modal} />}
      {openId === "calculator" && <CalculatorModal {...modal} />}
      {openId === "converter" && <ConverterModal {...modal} />}
      {openId === "sheet" && <SheetReportModal {...modal} lang={lang} />}
      {openId === "directory" && <DirectoryModal {...modal} />}
      {openId === "guides" && <GuidesModal {...modal} />}
    </>
  );
}
