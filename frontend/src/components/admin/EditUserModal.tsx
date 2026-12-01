import { useState } from "react";
import HButton from "../common/HButton";
import { DEFAULT_DEPARTMENT } from "../../services/departments";
import type { AdminUserUpdate } from "../../services/adminService";
import type { AdminUser } from "../../types/admin";
import type { AdminStrings } from "../../types/i18n";
import {
  IP_NUMBER_MAX_DIGITS,
  UZ_PHONE_PREFIX,
  groupLocalDigits,
  isValidIpNumber,
  isValidLocalPhone,
  phoneLocalDigits,
  toApiPhone,
} from "../../utils/phone";
import { useModalA11y } from "../../hooks/useModalA11y";
import styles from "./AddUserModal.module.css";

interface Props {
  user: AdminUser;
  onClose: () => void;
  onSubmit: (input: AdminUserUpdate) => Promise<void>;
  t: AdminStrings;
}

// Foydalanuvchini tahrirlash: ism, login, departament, (ixtiyoriy) yangi parol
// va verifikatsiya ma'lumotlari — xodim Face-ID'dan o'tolmasa admin ularni
// qo'lda to'ldirib, userni tasdiqlaydi.
export default function EditUserModal({ user, onClose, onSubmit, t: admin }: Props) {
  const modalRef = useModalA11y<HTMLDivElement>(onClose);
  const [name, setName] = useState(user.name);
  const [username, setUsername] = useState(user.handle.replace(/^@/, ""));
  // Bo'lim/filial — ERKIN MATN: xodimlar bazasi (EDO) goh departament
  // ("Axborot texnologiyalari departamenti"), goh filial ("Navoiy BXM")
  // qaytaradi, ya'ni tayyor ro'yxatga sig'maydi.
  const [dept, setDept] = useState(user.dept === "—" || !user.dept ? "" : user.dept);
  const [pass, setPass] = useState("");
  const [verified, setVerified] = useState(user.verified);
  const [pnfl, setPnfl] = useState(user.pnfl ?? "");
  const [patronym, setPatronym] = useState(user.patronym ?? "");
  const [docSeria, setDocSeria] = useState(user.docSeria ?? "");
  const [docNumber, setDocNumber] = useState(user.docNumber ?? "");
  const [birthDate, setBirthDate] = useState(user.birthDate ?? "");
  const [position, setPosition] = useState(user.position ?? "");
  // Kontaktlar: telefon maydonida faqat +998 dan keyingi 9 ta raqam turadi
  const [phone, setPhone] = useState(phoneLocalDigits(user.phone));
  const [ipNumber, setIpNumber] = useState(user.ipNumber ?? "");
  // Kalit so'zlar — vergul bilan: "edo, ip telefoniya"
  const [keywords, setKeywords] = useState((user.keywords ?? []).join(", "));
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  const submit = async () => {
    if (!name.trim() || !username.trim()) {
      setErr(admin.nameLoginRequired);
      return;
    }
    if (pass && pass.length < 4) {
      setErr(admin.passTooShort);
      return;
    }
    if (pnfl.trim() && !/^\d{14}$/.test(pnfl.trim())) {
      setErr(admin.pnflInvalid);
      return;
    }
    if (!isValidLocalPhone(phone)) {
      setErr(admin.phoneInvalid);
      return;
    }
    if (!isValidIpNumber(ipNumber)) {
      setErr(admin.ipNumberInvalid);
      return;
    }
    setSaving(true);
    setErr("");
    try {
      // Faqat O'ZGARGAN maydonlar yuboriladi. Ilgari hammasi qayta
      // yuborilardi va tegilmagan eski qiymat (masalan SSO'dan kelgan login)
      // backend tekshiruvidan o'tmasa, lavozimni o'zgartirish ham rad etilardi.
      const toPayload = (v: {
        name: string; username: string; dept: string; verified: boolean; pnfl: string;
        patronym: string; docSeria: string; docNumber: string; birthDate: string;
        position: string; phone: string; ipNumber: string; keywords: string;
      }): AdminUserUpdate => ({
        full_name: v.name.trim(),
        username: v.username.trim(),
        department: v.dept.trim() || DEFAULT_DEPARTMENT,
        is_verified: v.verified,
        pnfl: v.pnfl.trim(),
        patronym: v.patronym.trim(),
        doc_seria: v.docSeria.trim().toUpperCase(),
        doc_number: v.docNumber.trim(),
        birth_date: v.birthDate || undefined,
        position: v.position.trim(),
        // Bo'sh bo'lsa backend raqamni o'chiradi
        phone_number: toApiPhone(v.phone),
        ip_number: v.ipNumber.trim(),
        // Bo'sh ro'yxat — hammasini o'chirish
        keywords: v.keywords.split(",").map((k) => k.trim()).filter(Boolean),
      });
      const next = toPayload({ name, username, dept, verified, pnfl, patronym, docSeria, docNumber, birthDate, position, phone, ipNumber, keywords });
      const before = toPayload({
        name: user.name, username: user.handle.replace(/^@/, ""),
        dept: user.dept === "—" || !user.dept ? "" : user.dept, verified: user.verified,
        pnfl: user.pnfl ?? "", patronym: user.patronym ?? "", docSeria: user.docSeria ?? "",
        docNumber: user.docNumber ?? "", birthDate: user.birthDate ?? "", position: user.position ?? "",
        phone: phoneLocalDigits(user.phone), ipNumber: user.ipNumber ?? "", keywords: (user.keywords ?? []).join(", "),
      });
      const changed: AdminUserUpdate = {};
      for (const key of Object.keys(next) as (keyof AdminUserUpdate)[]) {
        if (JSON.stringify(next[key]) !== JSON.stringify(before[key])) {
          (changed as Record<string, unknown>)[key] = next[key];
        }
      }
      if (pass) changed.password = pass;
      if (Object.keys(changed).length > 0) await onSubmit(changed);
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : admin.saveFailed);
      setSaving(false);
    }
  };

  return (
    <div onClick={onClose} className={styles.overlay}>
      <div
        ref={modalRef}
        role="dialog"
        aria-modal="true"
        aria-label={admin.editUserModalTitle}
        onClick={(e) => e.stopPropagation()}
        className={styles.modal}
        style={{ maxWidth: 760, maxHeight: "calc(100vh - 48px)", overflowY: "auto" }}
      >
        <div className={styles.head}>
          <div className={styles.title}>{admin.editUserModalTitle}</div>
          <HButton onClick={onClose} aria-label={admin.close} className={styles.closeBtn} baseStyle={{}} hoverStyle={{ background: "var(--adm-border)", color: "var(--adm-text-strong)" }}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><line x1="6" y1="6" x2="18" y2="18" /><line x1="18" y1="6" x2="6" y2="18" /></svg>
          </HButton>
        </div>
        <div className={styles.sub}>{admin.editUserModalSub}</div>

        {err && (
          <div style={{ margin: "0 0 14px", padding: "10px 13px", borderRadius: 10, background: "var(--adm-danger-bg)", border: "1px solid var(--adm-danger-border)", color: "var(--adm-danger)", fontSize: 14 }}>{err}</div>
        )}

        <div className={styles.fields}>
          <div className={styles.gridTwo}>
            <div>
              <label className={styles.fieldLabel}>{admin.fullName}</label>
              <input value={name} onChange={(e) => setName(e.target.value)} className={styles.input} placeholder={admin.fullNamePh} />
            </div>
            <div>
              <label className={styles.fieldLabel}>{admin.username}</label>
              <div className={styles.usernameField}>
                <span className={styles.usernamePrefix}>@</span>
                <input value={username} onChange={(e) => setUsername(e.target.value.replace(/[^a-zA-Z0-9._-]/g, ""))} placeholder={admin.usernamePh} autoCapitalize="none" className={styles.usernameInput} />
              </div>
            </div>
          </div>
          <div className={styles.gridTwo}>
            <div>
              <label className={styles.fieldLabel}>{admin.newPassword}</label>
              <input value={pass} onChange={(e) => setPass(e.target.value)} type="password" className={styles.input} placeholder={admin.newPasswordPh} autoComplete="new-password" />
            </div>
            <div>
              <label className={styles.fieldLabel}>{admin.dept}</label>
              <input value={dept} onChange={(e) => setDept(e.target.value)} disabled={user.fromStructure} className={styles.input} placeholder={admin.deptPh} />
              {user.fromStructure && <div style={{ marginTop: 6, fontSize: 13, color: "var(--adm-text-muted)" }}>{admin.fromStructureHint}</div>}
            </div>
          </div>

          {/* Verifikatsiya ma'lumotlari — mobil Face-ID o'rniga admin qo'lda kiritadi */}
          <div style={{ marginTop: 6, paddingTop: 16, borderTop: "1px solid var(--adm-border)", fontSize: 15, fontWeight: 700, color: "var(--adm-text-strong)" }}>
            {admin.verificationSection}
          </div>
          <div className={styles.gridTwo}>
            <div>
              <label className={styles.fieldLabel}>{admin.pnflLabel}</label>
              <input value={pnfl} onChange={(e) => setPnfl(e.target.value.replace(/\D/g, "").slice(0, 14))} inputMode="numeric" className={styles.input} placeholder="12345678901234" />
            </div>
            <div>
              <label className={styles.fieldLabel}>{admin.birthDateLabel}</label>
              <input value={birthDate} onChange={(e) => setBirthDate(e.target.value)} type="date" className={styles.input} />
            </div>
          </div>
          <div className={styles.gridTwo}>
            <div>
              <label className={styles.fieldLabel}>{admin.docSeriaLabel}</label>
              <input value={docSeria} onChange={(e) => setDocSeria(e.target.value.toUpperCase().slice(0, 10))} className={styles.input} placeholder="AA" />
            </div>
            <div>
              <label className={styles.fieldLabel}>{admin.docNumberLabel}</label>
              <input value={docNumber} onChange={(e) => setDocNumber(e.target.value.slice(0, 20))} className={styles.input} placeholder="1234567" />
            </div>
          </div>
          <div className={styles.gridTwo}>
            <div>
              <label className={styles.fieldLabel}>{admin.patronymLabel}</label>
              <input value={patronym} onChange={(e) => setPatronym(e.target.value)} className={styles.input} />
            </div>
            <div>
              <label className={styles.fieldLabel}>{admin.positionLabel}</label>
              <input value={position} onChange={(e) => setPosition(e.target.value)} disabled={user.fromStructure} className={styles.input} />
              {user.fromStructure && <div style={{ marginTop: 6, fontSize: 13, color: "var(--adm-text-muted)" }}>{admin.fromStructureHint}</div>}
            </div>
          </div>
          <div className={styles.gridTwo}>
            <div>
              <label className={styles.fieldLabel}>{admin.phoneLabel}</label>
              <div className={styles.usernameField}>
                <span className={styles.usernamePrefix}>{UZ_PHONE_PREFIX}</span>
                <input value={groupLocalDigits(phone)} onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").slice(0, 9))} placeholder="99 123 45 67" inputMode="numeric" className={styles.usernameInput} />
              </div>
            </div>
            <div>
              <label className={styles.fieldLabel}>{admin.ipNumberLabel}</label>
              <input value={ipNumber} onChange={(e) => setIpNumber(e.target.value.replace(/\D/g, "").slice(0, IP_NUMBER_MAX_DIGITS))} placeholder="1036" inputMode="numeric" className={styles.input} />
            </div>
          </div>
          {/* Xodim nimaga mas'ul — chat-bot "EDO ga kim qaraydi?" savolida shu xodimni topadi */}
          <div>
            <label className={styles.fieldLabel}>{admin.keywordsLabel}</label>
            <input value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder={admin.keywordsPh} className={styles.input} />
            <div style={{ marginTop: 6, fontSize: 13, color: "var(--adm-text-muted)" }}>{admin.keywordsHint}</div>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 14.5, fontWeight: 600, color: "var(--adm-text-strong)", cursor: "pointer" }}>
            <input type="checkbox" checked={verified} onChange={(e) => setVerified(e.target.checked)} style={{ width: 18, height: 18, accentColor: "#4059BE" }} />
            {admin.verifiedLabel}
          </label>
        </div>

        <HButton onClick={submit} className={`${styles.submitBtn} tu-shiny`} baseStyle={{}} hoverStyle={{ transform: "translateY(-2px)", boxShadow: "0 10px 24px rgba(25, 48, 112,.28)" }}>
          {saving ? <span className={styles.spinner} /> : <span>{admin.save}</span>}
        </HButton>
      </div>
    </div>
  );
}
