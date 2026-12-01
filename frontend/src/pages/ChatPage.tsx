import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useLang } from "../hooks/useLang";
import { useChatHistory } from "../hooks/useChatHistory";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { useTheme } from "../contexts/ThemeContext";
import { chatDict, chatStaticDict } from "../locales";
import { fetchMe, goToLogin, logout, PORTAL_LOGIN_URL, type Me } from "../services/authService";
import { getThemeTokens, getSideTokens } from "../components/chat/theme";
import Sidebar, { SW, COLL } from "../components/chat/Sidebar";
import SidebarToggle from "../components/chat/SidebarToggle";
import ProfileModal from "../components/chat/ProfileModal";
import SupportModal from "../components/chat/SupportModal";
import ContactsPromptModal from "../components/chat/ContactsPromptModal";
import ChatHeader from "../components/chat/ChatHeader";
import MessageArea from "../components/chat/MessageArea";
import Composer from "../components/chat/Composer";
import MiniApps from "../components/chat/MiniApps";
import GridPattern from "../components/GridPattern";
import OrbitRings from "../components/OrbitRings";
import CosmicSingularity from "../components/CosmicSingularity";
import Logo from "../components/common/Logo";
import { validateDoc } from "../services/documentService";
import styles from "./ChatPage.module.css";

export default function ChatPage() {
  const navigate = useNavigate();
  const { sessionId } = useParams();
  const { lang, setLang, t: T } = useLang(chatDict);
  const S = chatStaticDict[lang]; // tanlangan tildagi statik matnlar
  const {
    chats, activeId, setActiveId, active, rawMsgs, isEmpty, hasMessages, canSend,
    draft, setDraft, attachment, setAttachment, thinking, generating, liveSteps, newChat, removeChat, togglePin, renameChat, send, stop, regenerate, editAndResend, voteMsg,
  } = useChatHistory(T.newChat);

  // Tor ekranda sidebar kontent USTIGA suriladigan panel (drawer) bo'ladi va
  // sukut bo'yicha YOPIQ turadi — aks holda telefonda birinchi ko'rinadigan
  // narsa chat emas, suhbatlar ro'yxati bo'lardi.
  const isNarrow = useMediaQuery("(max-width: 900px)");
  // Yordamchilar paneliga o'ngda joy bor (aks holda ular markazda kartalar bo'ladi)
  const hasDock = useMediaQuery("(min-width: 1200px)");
  // Keng panel: bo'sh sahifada tezroq sig'adi, suhbatda xabarlar (960px) yonida
  const dockFitsEmpty = useMediaQuery("(min-width: 1500px)");
  const dockFitsChat = useMediaQuery("(min-width: 1850px)");
  const [sidebarOpen, setSidebarOpen] = useState(() => !window.matchMedia("(max-width: 900px)").matches);
  const [search, setSearch] = useState("");
  // Hujjat tahlilchisi: fayl xatosi va drag&drop holati
  const [fileError, setFileError] = useState("");
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
  const { theme, toggleTheme } = useTheme();
  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [role, setRole] = useState("user");
  // IP raqami yo'q xodimga kirishda chiqadigan eslatma (ContactsPromptModal)
  const [promptMe, setPromptMe] = useState<Me | null>(null);
  // Menyudagi "Kontaktlar" oynasi — o'sha komponent, "edit" rejimida
  const [me, setMe] = useState<Me | null>(null);
  const [contactsOpen, setContactsOpen] = useState(false);

  // Haqiqiy foydalanuvchini backenddan olamiz (login token bilan)
  useEffect(() => {
    fetchMe()
      .then((me) => {
        setFullName(me.full_name);
        setUsername(me.username);
        setRole(me.role);
        setMe(me);
        // Brauzer seansida BIR MARTA: har sahifa yangilanishida chiqib
        // bezor qilmasin. Yangi kirishda (yangi seans) yana eslatadi.
        const key = `contacts-prompt-shown:${me.id}`;
        let shown = false;
        try {
          shown = sessionStorage.getItem(key) === "1";
          if (!me.ip_number) sessionStorage.setItem(key, "1");
        } catch {
          /* sessionStorage yopiq — har safar ko'rsatamiz, zarari yo'q */
        }
        if (!me.ip_number && !shown) setPromptMe(me);
      })
      .catch(() => goToLogin());
  }, []);
  const closeContactsPrompt = useCallback(() => setPromptMe(null), []);

  // URL → holat: manzildagi sessionId (to'g'ridan-to'g'ri link yoki refresh) faol suhbatga aylanadi
  useEffect(() => {
    if (sessionId && sessionId !== activeId) setActiveId(sessionId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  // Holat → URL: faol suhbat o'zgarsa manzil ham mos bo'ladi (/c/<uuid>), yangi chatda "/"
  useEffect(() => {
    if (activeId && activeId !== sessionId) navigate(`/c/${activeId}`);
    else if (!activeId && sessionId) navigate("/");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId]);

  const isDark = theme === "dark";
  const userName = fullName || "Foydalanuvchi";
  const userHandle = "@" + (username || "user");
  const initial = userName.charAt(0).toUpperCase();

  // Ekran torayganda drawer'ni yopamiz, kengayganda qaytaramiz — foydalanuvchi
  // oynani cho'zganda sidebar "osilib" qolmasligi uchun.
  useEffect(() => {
    setSidebarOpen(!isNarrow);
  }, [isNarrow]);

  // Drawer ochiq bo'lsa Esc uni yopadi (klaviatura bilan ishlaydiganlar uchun)
  useEffect(() => {
    if (!isNarrow || !sidebarOpen) return;
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSidebarOpen(false);
    };
    window.addEventListener("keydown", onEsc);
    return () => window.removeEventListener("keydown", onEsc);
  }, [isNarrow, sidebarOpen]);

  // Xabarlar o'zgarganda pastga skroll.
  //
  // ILGARI: `chats` HAR QANDAY o'zgarishida shartsiz pastga sakrardi —
  // foydalanuvchi eski xabarni o'qiyotgan bo'lsa ham tortib tushirardi.
  // ENDI: faqat foydalanuvchi allaqachon pastga yaqin turgan bo'lsa
  // (yoki bot javob yozayotgan bo'lsa) skroll qilamiz.
  const scrollRef = useRef<HTMLDivElement>(null);
  const NEAR_BOTTOM_PX = 120;

  const isNearBottom = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return true;
    return el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX;
  }, []);

  // Foydalanuvchi o'zi yuqoriga surganini eslab qolamiz — yangi token kelganda
  // uni majburan pastga tortmaslik uchun.
  const stickToBottom = useRef(true);
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const onScroll = () => {
      stickToBottom.current = isNearBottom();
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, [isNearBottom]);

  // Foydalanuvchi YANGI savol yuborsa (yoki tahrirlab qayta yuborsa) — u qayerda
  // turganidan qat'i nazar pastga tushamiz va javobni kuzatib boramiz. Ilgari
  // yuqoriga chiqib yozilgan savoldan keyin ekran joyida qolib, javob ko'rinmasdi.
  // Kalit id emas: yangi xabarning vaqtinchalik id'si saqlangach DB id'ga
  // almashadi va javob yozilayotganda foydalanuvchini qayta pastga tortardi.
  const userMsgs = rawMsgs.filter((m) => m.role === "user");
  const lastUserKey = userMsgs.length ? `${userMsgs.length}:${userMsgs[userMsgs.length - 1].text}` : "";
  const prevUserKey = useRef(lastUserKey);
  useEffect(() => {
    if (lastUserKey && lastUserKey !== prevUserKey.current) {
      stickToBottom.current = true;
    }
    prevUserKey.current = lastUserKey;
  }, [lastUserKey]);

  // Suhbat almashtirilganda — oxirgi xabarga
  useEffect(() => {
    stickToBottom.current = true;
  }, [activeId]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [chats, thinking, lastUserKey, activeId]);

  // Profil — faqat o'qish uchun oyna (ProfileModal); ma'lumotni faqat admin o'zgartiradi
  const [profileOpen, setProfileOpen] = useState(false);
  const openProfile = () => setProfileOpen(true);
  const closeProfile = useCallback(() => setProfileOpen(false), []);

  // Qo'llab-quvvatlash oynasi (telefon + Telegram bot) — profil menyusidan ochiladi
  const [supportOpen, setSupportOpen] = useState(false);

  const doLogout = async () => {
    await logout();
    // To'liq sahifa almashtiriladi — portalning login sahifasiga
    window.location.assign(PORTAL_LOGIN_URL);
  };

  const tk = getThemeTokens(isDark);
  const side = getSideTokens(isDark);

  // Fayl (📎 tugma yoki sudrab tashlash) — tur va hajm shu yerda tekshiriladi
  const acceptFile = (f: File) => {
    const err = validateDoc(f);
    if (err) {
      setFileError(err === "tooLarge" ? S.fileTooLarge : S.fileUnsupported);
      return;
    }
    setFileError("");
    setAttachment(f);
  };

  // Drag&drop: faqat fayl sudralganda (matn/havola emas). dragenter/leave
  // ichki elementlarda ham chaqiriladi — chuqurlik hisoblagichi bilan
  // qatlam miltillamaydi.
  const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer.types).includes("Files");
  const onDragEnter = (e: DragEvent) => {
    if (!hasFiles(e) || generating) return;
    e.preventDefault();
    dragDepth.current += 1;
    setDragging(true);
  };
  const onDragOver = (e: DragEvent) => {
    if (!hasFiles(e) || generating) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  };
  const onDragLeave = (e: DragEvent) => {
    if (!hasFiles(e)) return;
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragging(false);
  };
  const onDrop = (e: DragEvent) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth.current = 0;
    setDragging(false);
    if (generating) return;
    const f = e.dataTransfer.files?.[0];
    if (f) acceptFile(f);
  };

  // Qidiruv matni bo'yicha suhbatlarni filtrlaymiz (sarlavha bo'yicha, registrga sezgir emas),
  // so'ng yagona (guruhlarsiz) ro'yxatda pin qilinganlar tepada, qolgani oxirgi xabar vaqti
  // bo'yicha (eng yangisi birinchi) chiqadi.
  const q = search.trim().toLowerCase();
  const visibleChats = q ? chats.filter((c) => (c.title || T.newChat).toLowerCase().includes(q)) : chats;
  // Vaqtni xavfsiz songa aylantiramiz — noto'g'ri/bo'sh sana NaN bermasin
  // (NaN saralashni beqaror qiladi: suhbat goh tepaga, goh o'rtaga tushardi).
  const ts = (v: string): number => {
    const t = new Date(v).getTime();
    return Number.isNaN(t) ? 0 : t;
  };
  const sortedChats = [...visibleChats].sort((a, b) => {
    if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
    const byTime = ts(b.lastMessageAt) - ts(a.lastMessageAt);
    if (byTime !== 0) return byTime;
    // Vaqtlar teng (yoki noto'g'ri) bo'lsa — barqaror tartib, aks holda ro'yxat
    // tasodifiy joylashib qolardi
    return a.id < b.id ? 1 : -1;
  });

  // Login band-emasligi TEKSHIRUVI FAQAT BACKENDDA.
  //
  // Ilgari u `services/seedData` dagi TAKEN_USERNAMES — qo'lda yozilgan MOCK
  // ro'yxat bo'yicha ishlardi. Ya'ni haqiqiy bazada band bo'lgan login "bo'sh"
  // ko'rinishi, mock ro'yxatdagi bemalol login esa "band" ko'rinishi mumkin edi.
  //
  // Endi band login yuborilsa backend 409 + "Bu login allaqachon band" beradi
  // va u xato maydonida ko'rinadi. Har harf terilganda so'rov yuboradigan
  // jonli tekshiruv ataylab qo'shilmadi: u har bir foydalanuvchi uchun
  // o'nlab keraksiz so'rov degani, foydasi esa saqlashdagi bitta xabar.

  return (
    <div className={styles.page} style={{ background: tk.bg, color: tk.strong }}>
      {/* Klaviatura foydalanuvchisi uchun: Tab bosilganda birinchi bo'lib shu
          havola chiqadi va sidebar'dagi o'nlab suhbatni bosib o'tmasdan
          to'g'ridan-to'g'ri chatga o'tish imkonini beradi. */}
      <a href="#chat-main" className="skip-link">
        {S.skipToContent}
      </a>

      {/* Fon qatlami — statik CSS gradienti (ChatPage.module.css).
          Ilgari bu yerda to'liq ekranli WebGL raymarching shader
          (GradientWaves) va sichqonchaga javob beradigan canvas (DotField)
          ishlab turardi. Ikkalasi ham olib tashlandi: ofis kompyuterida ular
          doimiy GPU/CPU yuki edi, ko'rinadigan foydasi esa yo'q darajada. */}
      <div className={styles.bgLayer} aria-hidden="true" />

      {/* Tor ekranda drawer ortidagi qorayish — bosilganda panel yopiladi.
          <button>: klaviatura bilan ham yopish mumkin bo'lsin. */}
      {isNarrow && sidebarOpen && (
        <button
          type="button"
          className={styles.scrim}
          aria-label={S.closeSidebar}
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <Sidebar
        open={sidebarOpen}
        setOpen={setSidebarOpen}
        newChat={newChat}
        newChatLabel={T.newChat}
        chats={sortedChats}
        activeId={activeId}
        setActiveId={setActiveId}
        onRemoveChat={removeChat}
        onTogglePin={togglePin}
        removeChatLabel={S.removeChat}
        pinChatLabel={S.pinChat}
        unpinChatLabel={S.unpinChat}
        moreOptionsLabel={S.moreOptions}
        pinnedSectionLabel={S.pinnedSection}
        recentsSectionLabel={S.recentsSection}
        todayLabel={S.todayLabel}
        search={search}
        setSearch={setSearch}
        searchPlaceholder={S.searchPlaceholder}
        noResultsLabel={S.noResults}
        messagesSectionLabel={S.searchInMessages}
        side={side}
        userName={userName}
        userHandle={userHandle}
        initial={initial}
        openProfile={openProfile}
        onLogout={doLogout}
        profileLabel={S.profileMenu}
        openContacts={() => setContactsOpen(true)}
        contactsLabel={S.contactsTitle}
        openSupport={() => setSupportOpen(true)}
        supportLabel={S.support}
        logoutLabel={S.logOut}
        platformsLabel={S.platforms}
      />

      {profileOpen && <ProfileModal S={S} isDark={isDark} onClose={closeProfile} />}
      {supportOpen && <SupportModal S={S} isDark={isDark} onClose={() => setSupportOpen(false)} />}
      {promptMe && (
        <ContactsPromptModal
          S={S}
          isDark={isDark}
          me={promptMe}
          onClose={closeContactsPrompt}
          onSaved={(updated) => {
            setMe(updated);
            closeContactsPrompt();
          }}
        />
      )}
      {contactsOpen && me && (
        <ContactsPromptModal
          S={S}
          isDark={isDark}
          me={me}
          mode="edit"
          onClose={() => setContactsOpen(false)}
          onSaved={(updated) => {
            setMe(updated);
            setContactsOpen(false);
          }}
        />
      )}

      <SidebarToggle open={sidebarOpen} onToggle={() => setSidebarOpen(!sidebarOpen)} left={sidebarOpen ? SW : COLL} openLabel={S.collapseSidebar} closedLabel={S.openSidebar} />

      <main
        className={styles.main}
        id="chat-main"
        onDragEnter={onDragEnter}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
      >
        {dragging && (
          <div className={styles.dropOverlay} aria-hidden="true">
            <div className={styles.dropBox} style={{ background: tk.card, borderColor: "var(--tu-accent)", color: tk.strong }}>
              <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M12 16V4" /><path d="M7 9l5-5 5 5" /><path d="M20 16v3a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-3" /></svg>
              <div className={styles.dropTitle}>{S.dropHere}</div>
              <div className={styles.dropHint} style={{ color: tk.muted }}>{S.attachLimits}</div>
            </div>
          </div>
        )}
        {/* Fon: yoyilma -> to'r -> zarrachalar -> orbitalar -> xira logotip.
            Hammasi BITTA o'ram (`bgStack`) ichida: shundagina "position:
            absolute + z-index" faqat shu o'ramga tegib, sahifa mazmuni
            (`.main > :not(.bgStack)`) doim ustida qoladi. Ilgari qatlamlar
            to'g'ridan-to'g'ri `main` ichida edi — fon shaffof ekan bilinmadi,
            u qorayishi bilan xabar maydoni va kartochkalarni bekitib qo'ydi. */}
        <div className={styles.bgStack} aria-hidden="true">
          <GridPattern className={styles.gridBg} />
          <CosmicSingularity className={styles.spaceBg} />
          <OrbitRings />
          <div className={styles.bgLogo}><Logo size={260} /></div>
        </div>

        <ChatHeader
          title={active.title || T.newChat}
          lang={lang}
          setLang={setLang}
          isDark={isDark}
          onToggleTheme={toggleTheme}
          tk={tk}
          isAdmin={role === "admin"}
          onAdmin={() => navigate("/admin")}
          editableTitle={!!activeId && !!active.title}
          onRenameTitle={(next) => renameChat(activeId, next)}
          exportSessionId={activeId || undefined}
          exportMessages={rawMsgs}
          s={S}
        />

        <div className={hasDock && !isEmpty ? `${styles.body} ${styles.bodyDock}` : styles.body}>
        {hasDock && (
          <MiniApps variant="dock" wide={isEmpty ? dockFitsEmpty : dockFitsChat} tk={tk} isDark={isDark} lang={lang} s={S} />
        )}
        <MessageArea
          scrollRef={scrollRef}
          isEmpty={isEmpty}
          hasMessages={hasMessages}
          greeting={T.greeting(userName)}
          tools={!hasDock && <MiniApps variant="cards" tk={tk} isDark={isDark} lang={lang} s={S} />}
          hasDock={hasDock}
          suggestions={T.sugg}
          onSuggestionClick={(label) => send(label)}
          rawMsgs={rawMsgs}
          thinking={thinking}
          generating={generating}
          liveSteps={liveSteps}
          onRegenerate={regenerate}
          onEditResend={editAndResend}
          tk={tk}
          isDark={isDark}
          s={S}
          onVote={voteMsg}
          newAlphabet={lang === "uz_new"}
        />

        {!isEmpty && !hasDock && <MiniApps variant="strip" tk={tk} isDark={isDark} lang={lang} s={S} />}
        <Composer
          draft={draft}
          setDraft={setDraft}
          canSend={canSend}
          onSend={() => send()}
          generating={generating}
          onStop={stop}
          placeholder={T.placeholder}
          disclaimer={T.disclaimer}
          tk={tk}
          isDark={isDark}
          s={S}
          attachment={attachment}
          setAttachment={(f) => { setAttachment(f); if (!f) setFileError(""); }}
          onFile={acceptFile}
          fileError={fileError}
        />
        </div>
      </main>
    </div>
  );
}
