import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useTheme } from "../contexts/ThemeContext";
import { useLang } from "../hooks/useLang";
import { adminDict } from "../locales";
import type { AdminRole, AdminStatus, AdminUser, AdminView } from "../types/admin";
import {
  listUsers, createUser, changeRole, deleteUser, updateUser, getUserPlaces, type ApiUser, type UserPlace, type BackendRole, type AdminUserUpdate,
} from "../services/adminService";
import { scrapeUrl, uploadText } from "../services/knowledgeService";
import { listReports } from "../services/reportService";
import { DEFAULT_DEPARTMENT } from "../services/departments";
import Sidebar from "../components/admin/Sidebar";
import PageHeader from "../components/admin/PageHeader";
import DashboardView from "../components/admin/DashboardView";
import KnowledgeListView from "../components/admin/KnowledgeListView";
import PdfUploadView from "../components/admin/PdfUploadView";
import ApiDocsView from "../components/admin/ApiDocsView";
import GuidesAdminView from "../components/admin/GuidesAdminView";
import EdoStructureView from "../components/admin/EdoStructureView";
import ReportsView from "../components/admin/ReportsView";
import FaceIdLogsView from "../components/admin/FaceIdLogsView";
import TelegramBotView from "../components/admin/TelegramBotView";
import DislikedAnswersView from "../components/admin/DislikedAnswersView";
import QuestionsView from "../components/admin/QuestionsView";
import AuditLogsView from "../components/admin/AuditLogsView";
import BackupsView from "../components/admin/BackupsView";
import SystemView from "../components/admin/SystemView";
import SafetyView from "../components/admin/SafetyView";
import WebAnswersView from "../components/admin/WebAnswersView";
import EvalView from "../components/admin/EvalView";
import { listDislikedAnswers } from "../services/feedbackService";
import UsersTable from "../components/admin/UsersTable";
import AddUserModal from "../components/admin/AddUserModal";
import ScrapeModal, { type ScrapeProgress } from "../components/admin/ScrapeModal";
import FilterSelect from "../components/admin/FilterSelect";
import { HEAD_OFFICE, NO_BRANCH, userBranch } from "../utils/branch";
import SidebarToggle from "../components/chat/SidebarToggle";
import GridPattern from "../components/GridPattern";
import OrbitRings from "../components/OrbitRings";
import CosmicSingularity from "../components/CosmicSingularity";
import Logo from "../components/common/Logo";
import styles from "./AdminPage.module.css";

// Faqat ikki rol: Admin va Xodim (oddiy foydalanuvchi).
const toAdminRole = (r: BackendRole): AdminRole => (r === "admin" ? "Admin" : "Xodim");
const toBackendRole = (r: AdminRole): BackendRole => (r === "Admin" ? "admin" : "user");

// Ochiq sahifa <-> manzildagi bo'lak (/admin/users, /admin/knowledge ...)
const VIEW_TO_PATH: Record<AdminView, string> = {
  dashboard: "dashboard",
  users: "users",
  reports: "reports",
  disliked: "disliked-answers",
  questions: "questions",
  audit: "audit",
  backups: "backups",
  system: "system",
  safety: "safety",
  webAnswers: "web-answers",
  eval: "quality",
  faceIdLogs: "face-id-logs",
  telegramBot: "telegram-bot",
  knowledgeList: "knowledge",
  pdfUpload: "documents",
  guides: "edo-guides",
  edoStructure: "edo-structure",
  apiDocs: "api-docs",
};
const PATH_TO_VIEW: Record<string, AdminView> = {
  dashboard: "dashboard",
  users: "users",
  reports: "reports",
  "disliked-answers": "disliked",
  questions: "questions",
  audit: "audit",
  backups: "backups",
  system: "system",
  safety: "safety",
  "web-answers": "webAnswers",
  quality: "eval",
  "face-id-logs": "faceIdLogs",
  "telegram-bot": "telegramBot",
  knowledge: "knowledgeList",
  documents: "pdfUpload",
  "edo-guides": "guides",
  "edo-structure": "edoStructure",
  "api-docs": "apiDocs",
};

// `place` — tarkibiy tuzilmadagi o'rni; topilmagan userda o'zining qiymatlari qoladi
const mapUser = (u: ApiUser, place?: UserPlace): AdminUser => ({
  id: u.id,
  name: u.full_name,
  handle: "@" + u.username,
  dept: place?.department || u.department || "—",
  unit: place?.unit ?? "",
  fromStructure: !!place,
  role: toAdminRole(u.role),
  status: u.is_online ? "Online" : "Offline",
  verified: u.is_verified ?? true,
  pnfl: u.pnfl ?? "",
  patronym: u.patronym ?? "",
  docSeria: u.doc_seria ?? "",
  docNumber: u.doc_number ?? "",
  birthDate: u.birth_date ?? "",
  position: place?.position || u.position || "",
  phone: u.phone_number ?? "",
  ipNumber: u.ip_number ?? "",
  keywords: u.keywords ?? [],
});

type UserFilter = "" | AdminStatus | "verified" | "unverified";

function matchesFilter(u: AdminUser, f: UserFilter): boolean {
  if (!f) return true;
  if (f === "verified") return u.verified;
  if (f === "unverified") return !u.verified;
  return u.status === f;
}

export default function AdminPage() {
  const { theme, toggleTheme } = useTheme();
  const isDark = theme === "dark";
  const { lang, setLang, t } = useLang(adminDict);
  // Manzildagi bo'lak <-> ochiq sahifa. Shu tufayli refresh qilinganda yoki
  // to'g'ridan-to'g'ri link ochilganda o'sha sahifa qoladi (dashboardga qaytmaydi).
  const { view: viewParam } = useParams();
  const navigate = useNavigate();
  const [view, setView] = useState<AdminView>(
    () => PATH_TO_VIEW[viewParam ?? ""] ?? "dashboard"
  );

  // URL -> holat (orqaga/oldinga tugmalari, to'g'ridan-to'g'ri link)
  useEffect(() => {
    const v = PATH_TO_VIEW[viewParam ?? ""];
    if (v && v !== view) setView(v);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewParam]);

  // Holat -> URL (sahifa almashsa manzil ham mos bo'ladi)
  useEffect(() => {
    const path = VIEW_TO_PATH[view];
    if (viewParam !== path) navigate(`/admin/${path}`, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view]);
  const [mounted, setMounted] = useState(false);
  const [search, setSearch] = useState("");
  const [dept, setDept] = useState("");
  // Filial — departament/lavozim matnidan ajratiladi (utils/branch.ts)
  const [branch, setBranch] = useState("");
  // Holat filtri: "" — hammasi, aks holda faqat Online yoki Offline
  // Holat filtri: onlayn/oflayn yoki tasdiqlangan/tasdiqlanmagan
  const [statusFilter, setStatusFilter] = useState<UserFilter>("");
  const [apiUsers, setApiUsers] = useState<ApiUser[]>([]);
  // Qidiruvsiz oxirgi ro'yxat — bo'lim filtri qidiruv paytida qisqarmasin
  const [everyone, setEveryone] = useState<ApiUser[]>([]);
  const [places, setPlaces] = useState<Map<string, UserPlace>>(new Map());
  const users = useMemo(() => apiUsers.map((u) => mapUser(u, places.get(u.id))), [apiUsers, places]);
  const allDepts = useMemo(
    () =>
      [...new Set(everyone.map((u) => mapUser(u, places.get(u.id)).dept))]
        .filter((d) => d !== "—")
        .sort((a, b) => a.localeCompare(b)),
    [everyone, places],
  );
  const [navCollapsed, setNavCollapsed] = useState(false);
  // Sidebar'dagi "yangi murojaatlar" belgisi
  const [newReportsCount, setNewReportsCount] = useState(0);
  // Ko'rib chiqilmagan yoqmagan javoblar soni (yon paneldagi belgi)
  const [dislikedCount, setDislikedCount] = useState(0);
  // Ro'yxat yuklash/rol o'zgartirish/o'chirish kabi amallar uchun umumiy xato banneri
  const [pageError, setPageError] = useState("");

  const [addOpen, setAddOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [addErr, setAddErr] = useState("");
  const [fName, setFName] = useState("");
  const [fUser, setFUser] = useState("");
  const [fDept, setFDept] = useState("");
  const [fPass, setFPass] = useState("");
  const [fRole, setFRole] = useState<AdminRole>("Xodim");

  const [scrapeOpen, setScrapeOpen] = useState(false);
  const [scraping, setScraping] = useState(false);
  const [scrapeUrlValue, setScrapeUrlValue] = useState("");
  const [scrapeErr, setScrapeErr] = useState<string | null>(null);
  const [scrapeProgress, setScrapeProgress] = useState<ScrapeProgress | null>(null);
  // Qo'lda matn qo'shish rejimi maydonlari (havola modalining ikkinchi tabi)
  const [manTitle, setManTitle] = useState("");
  const [manText, setManText] = useState("");
  const [knowledgeReloadKey, setKnowledgeReloadKey] = useState(0);

  // Foydalanuvchilarni serverdan yuklash (qidiruv o'zgarsa qayta)
  const load = async () => {
    try {
      const data = await listUsers(search);
      setApiUsers(data);
      if (!search.trim()) setEveryone(data);
      setPageError("");
    } catch (e) {
      setApiUsers([]);
      setPageError(e instanceof Error ? e.message : t.usersLoadError);
    }
  };

  useEffect(() => {
    const id = setTimeout(load, 250); // debounce
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  // Departament va lavozim tarkibiy tuzilmadan. Kelmasa — userning o'z qiymatlari
  const refreshPlaces = async () => {
    try {
      setPlaces(new Map((await getUserPlaces()).map((p) => [p.user_id, p])));
    } catch {
      /* huquqi yo'q yoki tuzilma hali sinxlanmagan */
    }
  };

  useEffect(() => {
    refreshPlaces();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Yangi murojaatlar soni — sahifa ochilishida bir marta (belgini ko'rsatish uchun)
  useEffect(() => {
    listReports({ size: 1 })
      .then((d) => setNewReportsCount(d.new_count))
      .catch(() => {
        /* huquqi yo'q yoki tarmoq xatosi — belgi ko'rinmaydi */
      });
    listDislikedAnswers({ size: 1 })
      .then((d) => setDislikedCount(d.total))
      .catch(() => {
        /* huquqi yo'q yoki tarmoq xatosi — belgi ko'rinmaydi */
      });
  }, []);

  useEffect(() => {
    setMounted(false);
    const r = requestAnimationFrame(() => setMounted(true));
    return () => cancelAnimationFrame(r);
  }, [view]);

  const onDashboard = view === "dashboard";
  const onUsers = view === "users";
  const onReports = view === "reports";
  const onFaceIdLogs = view === "faceIdLogs";
  const onTelegramBot = view === "telegramBot";
  const onDisliked = view === "disliked";
  const onQuestions = view === "questions";
  const onAudit = view === "audit";
  const onBackups = view === "backups";
  const onSystem = view === "system";
  const onSafety = view === "safety";
  const onWebAnswers = view === "webAnswers";
  const onEval = view === "eval";
  const onKnowledgeList = view === "knowledgeList";
  const onPdfUpload = view === "pdfUpload";
  const onApiDocs = view === "apiDocs";
  const onGuides = view === "guides";
  const onEdoStructure = view === "edoStructure";

  const openAdd = () => {
    // Bo'lim MAJBURIY — bo'sh qoldirib bo'lmaydi. Modal ochilishida darrov
    // "Boshqa" tanlangan bo'ladi, admin uni almashtiradi. Aks holda bo'limsiz
    // xodimlar qo'shilib, statistika va bo'lim bo'yicha qidiruv buzilardi.
    setFName(""); setFUser(""); setFDept(DEFAULT_DEPARTMENT); setFPass(""); setFRole("Xodim");
    setAdding(false); setAddErr(""); setAddOpen(true);
  };

  const submitAdd = async () => {
    if (!fName.trim() || !fUser.trim() || !fPass.trim()) return;
    setAdding(true);
    setAddErr("");
    try {
      await createUser({
        username: fUser.trim(),
        full_name: fName.trim(),
        // Kafolat: qandaydir yo'l bilan bo'sh qolsa ham "Boshqa" yuboriladi.
        department: fDept.trim() || DEFAULT_DEPARTMENT,
        password: fPass,
        role: toBackendRole(fRole),
      });
      setAddOpen(false);
      await load();
      await refreshPlaces(); // yangi xodim tuzilmada bo'lishi mumkin
    } catch (e) {
      // masalan username band bo'lsa — modal ochiq qoladi va xato ko'rsatiladi
      setAddErr(e instanceof Error ? e.message : t.saveFailed);
    } finally {
      setAdding(false);
    }
  };

  const onChangeRoleUser = async (id: string, role: AdminRole) => {
    try {
      await changeRole(id, toBackendRole(role));
      await load();
    } catch (e) {
      setPageError(e instanceof Error ? e.message : t.saveFailed);
    }
  };

  // Mobil ilovasiz xodimni qo'lda tasdiqlash (yoki tasdiqni bekor qilish)
  const onToggleVerifiedUser = async (id: string, verified: boolean) => {
    try {
      await updateUser(id, { is_verified: verified });
      await load();
    } catch (e) {
      setPageError(e instanceof Error ? e.message : t.saveFailed);
    }
  };

  const onDeleteUser = async (id: string) => {
    try {
      await deleteUser(id);
      await load();
    } catch (e) {
      setPageError(e instanceof Error ? e.message : t.saveFailed);
    }
  };

  const onUpdateUser = async (id: string, input: AdminUserUpdate) => {
    await updateUser(id, input);
    await load();
    await refreshPlaces(); // ismi o'zgargan bo'lsa — tuzilmadagi o'rni ham
  };

  const handle = "@" + fUser.trim();
  const userTaken = !!fUser.trim() && users.some((u) => u.handle === handle);

  const openScrape = () => {
    setScrapeUrlValue(""); setManTitle(""); setManText("");
    setScrapeErr(null); setScraping(false); setScrapeProgress(null); setScrapeOpen(true);
  };

  // Qo'lda kiritilgan sarlavha+matnni to'g'ridan-to'g'ri bazaga yozadi
  const submitManualText = async () => {
    const title = manTitle.trim();
    const text = manText.trim();
    if (!title || !text) {
      setScrapeErr(t.knowledgeTextRequired);
      return;
    }
    setScraping(true);
    setScrapeErr(null);
    try {
      await uploadText(title, text);
      setScrapeOpen(false);
      setKnowledgeReloadKey((k) => k + 1);
    } catch (e) {
      setScrapeErr(e instanceof Error ? e.message : t.knowledgeScrapeError);
    } finally {
      setScraping(false);
    }
  };

  const submitScrape = async () => {
    // Har qatorda bitta havola — bo'sh qatorlar va dublikatlar tashlab yuboriladi
    const urls = Array.from(
      new Set(scrapeUrlValue.split("\n").map((u) => u.trim()).filter(Boolean))
    );
    if (urls.length === 0) {
      setScrapeErr(t.knowledgeUrlRequired);
      return;
    }
    setScraping(true);
    setScrapeErr(null);

    if (urls.length === 1) {
      // Bitta havola — oddiy oqim, alohida bulk API shart emas
      try {
        await scrapeUrl(urls[0]);
        setScrapeOpen(false);
        setKnowledgeReloadKey((k) => k + 1);
      } catch (e) {
        setScrapeErr(e instanceof Error ? e.message : t.knowledgeScrapeError);
      } finally {
        setScraping(false);
      }
      return;
    }

    // Ko'p havola — ketma-ket (for loop), har birida progress yangilanadi.
    // Jarayon davomida oyna yopilmaydi (ScrapeModal buni o'zi bloklaydi).
    let ok = 0;
    let fail = 0;
    setScrapeProgress({ done: 0, total: urls.length });
    for (const u of urls) {
      try {
        await scrapeUrl(u);
        ok += 1;
      } catch {
        fail += 1;
      }
      setScrapeProgress({ done: ok + fail, total: urls.length });
    }
    setScraping(false);
    setScrapeProgress(null);
    setKnowledgeReloadKey((k) => k + 1);
    if (fail > 0) {
      setScrapeErr(t.knowledgeBulkSummary(ok, fail)); // xato bo'lsa oyna ochiq qoladi, natija ko'rinadi
    } else {
      setScrapeOpen(false);
    }
  };

  // Bo'lim va holat filtridan o'tgan userlar; filial ro'yxatidagi sonlar ham shulardan —
  // masalan "Tasdiqlangan" tanlansa, har filialdan nechtasi o'tgani ko'rinadi.
  const statusUsers = users.filter((u) => (!dept || u.dept === dept) && matchesFilter(u, statusFilter));
  const branchCounts = new Map<string, number>();
  for (const u of statusUsers) {
    const b = userBranch(u.dept, u.position);
    branchCounts.set(b, (branchCounts.get(b) ?? 0) + 1);
  }
  const branchLabel = (b: string) =>
    b === HEAD_OFFICE ? t.branchHeadOffice : b === NO_BRANCH ? t.branchNone : b;
  const branchOptions = [
    { value: "", label: `${t.branchAll} (${statusUsers.length})` },
    ...[...branchCounts.entries()]
      .sort(([a], [b]) => {
        // Bosh ofis tepada, "ko'rsatilmagan" oxirida, filiallar alifbo bo'yicha
        const rank = (x: string) => (x === HEAD_OFFICE ? 0 : x === NO_BRANCH ? 2 : 1);
        return rank(a) - rank(b) || a.localeCompare(b);
      })
      .map(([b, n]) => ({ value: b, label: `${branchLabel(b)} (${n})` })),
  ];

  return (
    <div className={styles.page}>
      {/* Fon — statik CSS gradienti (AdminPage.module.css).
          Ilgari bu yerda DotField canvas'i ishlardi: har bir kursor
          harakatida nuqtalar qayta chizilardi va jadval/grafiklar bilan
          qo'shilib sahifani og'irlashtirardi. */}
      <div className={styles.bgLayer} aria-hidden="true" />

      <Sidebar
        view={view}
        setView={setView}
        usersCount={users.length}
        newReportsCount={newReportsCount}
        dislikedCount={dislikedCount}
        collapsed={navCollapsed}
        t={t}
      />

      {/* `left` sidebar kengligi bilan bir xil bo'lishi shart — panel chat
          sidebar'i bilan bir xil o'lchamga (282/72) o'tkazilgan */}
      <SidebarToggle
        open={!navCollapsed}
        onToggle={() => setNavCollapsed((v) => !v)}
        left={navCollapsed ? 72 : 282}
      />

      <main className={styles.main}>
        {/* Fon qatlamlari BITTA o'ramda — mazmun (`.main > :not(.bgStack)`)
            har doim ustida qoladi. Batafsil izoh ChatPage.tsx da. */}
        <div className={styles.bgStack} aria-hidden="true">
          <GridPattern className={styles.gridBg} />
          <CosmicSingularity className={styles.spaceBg} isDark={isDark} />
          <OrbitRings />
          <div className={styles.bgLogo}><Logo size={260} /></div>
        </div>

        <PageHeader
          view={view} search={search} setSearch={setSearch} onAddUser={openAdd}
          isDark={isDark} onToggleTheme={toggleTheme}
          lang={lang} setLang={setLang} t={t}
        />

        <div className={styles.content}>
          {onUsers && pageError && (
            <div style={{ marginBottom: 14, padding: "10px 13px", borderRadius: 10, background: "var(--adm-danger-bg)", border: "1px solid var(--adm-danger-border)", color: "var(--adm-danger)", fontSize: 14, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
              <span>{pageError}</span>
              <button onClick={() => setPageError("")} aria-label={t.knowledgeCancel} style={{ border: "none", background: "transparent", color: "inherit", cursor: "pointer", fontSize: 17, lineHeight: 1 }}>×</button>
            </div>
          )}
          {onDashboard && <DashboardView mounted={mounted} t={t} />}
          {onKnowledgeList && <KnowledgeListView key={knowledgeReloadKey} mounted={mounted} t={t} onAddClick={openScrape} />}
          {onPdfUpload && (
            <PdfUploadView mounted={mounted} t={t} onUploaded={() => setKnowledgeReloadKey((k) => k + 1)} />
          )}
          {onReports && (
            <ReportsView mounted={mounted} t={t} onCountsChange={setNewReportsCount} />
          )}
          {onSafety && <SafetyView mounted={mounted} t={t} />}
          {onWebAnswers && <WebAnswersView mounted={mounted} t={t} />}
          {onEval && <EvalView mounted={mounted} t={t} />}
          {onSystem && <SystemView mounted={mounted} t={t} />}
          {onBackups && <BackupsView mounted={mounted} t={t} />}
          {onAudit && <AuditLogsView mounted={mounted} t={t} />}
          {onQuestions && <QuestionsView mounted={mounted} t={t} />}
          {onDisliked && <DislikedAnswersView mounted={mounted} t={t} onCountChange={setDislikedCount} />}
          {onFaceIdLogs && <FaceIdLogsView mounted={mounted} t={t} />}
          {onTelegramBot && <TelegramBotView mounted={mounted} t={t} />}
          {onGuides && <GuidesAdminView mounted={mounted} t={t} />}
          {onEdoStructure && <EdoStructureView mounted={mounted} t={t} />}
          {onApiDocs && <ApiDocsView />}
          {onUsers && (
            <>
              <div style={{ marginBottom: 14, display: "flex", flexWrap: "wrap", gap: 10 }}>
                <FilterSelect
                  value={dept}
                  onChange={setDept}
                  options={[
                    { value: "", label: t.allDepts },
                    ...allDepts.map((d) => ({ value: d, label: d })),
                  ]}
                />
                <FilterSelect
                  value={branch}
                  onChange={setBranch}
                  options={branchOptions}
                />
                <FilterSelect
                  value={statusFilter}
                  onChange={(v) => setStatusFilter(v as UserFilter)}
                  options={[
                    { value: "", label: t.allStatuses },
                    { value: "Online", label: t.statusLabel.Online },
                    { value: "Offline", label: t.statusLabel.Offline },
                    { value: "verified", label: t.verifiedFilter },
                    { value: "unverified", label: t.unverifiedBadge },
                  ]}
                />
              </div>
              {/* key: qidiruv, bo'lim yoki holat o'zgarsa jadval 1-sahifadan boshlanadi */}
              <UsersTable
                key={`${search}|${dept}|${branch}|${statusFilter}`}
                users={statusUsers.filter((u) => !branch || userBranch(u.dept, u.position) === branch)} search={search} onChangeRole={onChangeRoleUser} onToggleVerified={onToggleVerifiedUser} onDelete={onDeleteUser} onUpdate={onUpdateUser} t={t} lang={lang} />
            </>
          )}
        </div>

        {addOpen && (
          <AddUserModal
            fName={fName} setFName={setFName}
            fUser={fUser} setFUser={setFUser}
            fDept={fDept} setFDept={setFDept}
            fPass={fPass} setFPass={setFPass}
            fRole={fRole} setFRole={setFRole}
            adding={adding} userTaken={userTaken} error={addErr}
            onClose={() => setAddOpen(false)} onSubmit={submitAdd}
            t={t}
            lang={lang}
          />
        )}

        {scrapeOpen && (
          <ScrapeModal
            url={scrapeUrlValue} setUrl={setScrapeUrlValue}
            manTitle={manTitle} setManTitle={setManTitle}
            manText={manText} setManText={setManText}
            loading={scraping} error={scrapeErr} progress={scrapeProgress}
            onClose={() => setScrapeOpen(false)}
            onSubmitUrl={submitScrape} onSubmitText={submitManualText}
            t={t}
          />
        )}
      </main>
    </div>
  );
}
