// Haqiqiy admin xizmati — backendga ulangan (/v1/users).

import { apiFetch, readApiError } from "./authService";

export type BackendRole = "admin" | "moderator" | "user";

export interface ApiUser {
  id: string;
  username: string;
  full_name: string;
  department: string | null;
  role: BackendRole;
  is_active: boolean;
  // Oxirgi 5 daqiqada faol bo'lganmi
  is_online: boolean;
  // Face-ID verifikatsiyasidan o'tganmi
  is_verified: boolean;
  // Verifikatsiya ma'lumotlari (tasdiqlanmagan/eski userlarda null)
  position?: string | null;
  phone_number?: string | null;
  ip_number?: string | null;
  // Admin qo'ygan kalit so'zlar (xodim nimaga mas'ul)
  keywords?: string[];
  pnfl?: string | null;
  patronym?: string | null;
  doc_seria?: string | null;
  doc_number?: string | null;
  birth_date?: string | null;
}

// Admin tomonidan tahrirlash — barcha maydonlar ixtiyoriy (faqat yuborilgani o'zgaradi).
// Verifikatsiya maydonlarida bo'sh satr = tozalash.
export interface AdminUserUpdate {
  username?: string;
  full_name?: string;
  department?: string;
  password?: string;
  is_verified?: boolean;
  pnfl?: string;
  patronym?: string;
  doc_seria?: string;
  doc_number?: string;
  birth_date?: string;
  position?: string;
  // Kontaktlar: bo'sh satr — o'chirish
  phone_number?: string;
  ip_number?: string;
  // Kalit so'zlar: [] — hammasini o'chirish
  keywords?: string[];
}

const readError = readApiError;

/** Foydalanuvchining tarkibiy tuzilmadagi o'rni (ism-familiya bo'yicha). */
export interface UserPlace {
  user_id: string;
  department: string;
  unit: string | null;
  position: string | null;
}

export async function getUserPlaces(): Promise<UserPlace[]> {
  const res = await apiFetch("/v1/users/structure");
  if (!res.ok) throw new Error(await readError(res, "Tarkibiy tuzilmani olishda xatolik"));
  return res.json();
}

export async function listUsers(search = ""): Promise<ApiUser[]> {
  const params = new URLSearchParams();
  if (search.trim()) params.set("search", search.trim());
  const qs = params.toString();
  const res = await apiFetch(`/v1/users${qs ? `?${qs}` : ""}`);
  if (!res.ok) throw new Error(await readError(res, "Foydalanuvchilarni olishda xatolik"));
  return res.json();
}

export async function createUser(input: {
  username: string;
  full_name: string;
  department?: string;
  password: string;
  role: BackendRole;
}): Promise<ApiUser> {
  const res = await apiFetch("/v1/users", {
    method: "POST",
    body: JSON.stringify({
      full_name: input.full_name,
      username: input.username,
      department: input.department ?? null,
      password: input.password,
      role: input.role,
    }),
  });
  if (!res.ok) throw new Error(await readError(res, "Bu login allaqachon band"));
  return res.json();
}

export async function changeRole(id: string, role: BackendRole): Promise<ApiUser> {
  const res = await apiFetch(`/v1/users/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ role }),
  });
  if (!res.ok) throw new Error(await readError(res, "Rolni o'zgartirishda xatolik"));
  return res.json();
}

export async function updateUser(
  id: string,
  input: AdminUserUpdate
): Promise<ApiUser> {
  const res = await apiFetch(`/v1/users/${id}`, {
    method: "PATCH",
    body: JSON.stringify(input),
  });
  if (!res.ok) throw new Error(await readError(res, "Foydalanuvchini yangilashda xatolik"));
  return res.json();
}

export async function deleteUser(id: string): Promise<void> {
  const res = await apiFetch(`/v1/users/${id}`, { method: "DELETE" });
  if (!res.ok) throw new Error(await readError(res, "Foydalanuvchini o'chirishda xatolik"));
}

// ── Dashboard statistikasi ──
export interface DeptStat {
  name: string;
  count: number;
  pct: number;
}

export interface WeeklyPoint {
  label: string;
  count: number;
}

export interface RecentActivityItem {
  name: string;
  action: string;
  when: string;
}

export interface TopUserStat {
  name: string;
  username: string;
  department: string | null;
  count: number;
}

export interface DashboardStats {
  total_users: number;
  total_sessions: number;
  total_messages: number;
  total_departments: number;
  online: number;
  total_likes: number;
  total_dislikes: number;
  departments: DeptStat[];
  // Filtr uchun barcha foydalanuvchi bo'limlari (chatdan foydalanmaganlar ham)
  all_departments: string[];
  weekly: WeeklyPoint[];
  recent_activity: RecentActivityItem[];
  // So'nggi 30 kunda eng ko'p savol bergan 5 xodim
  top_users?: TopUserStat[];
}

export async function getStats(): Promise<DashboardStats> {
  const res = await apiFetch("/v1/admin/stats");
  if (!res.ok) throw new Error(await readError(res, "Statistikani olishda xatolik"));
  return res.json();
}

// ---- Savollar tahlili — /v1/admin/questions ----

export interface QuestionStatItem {
  question: string;
  count: number;
  users: number;
  last_asked: string;
}

export interface QuestionAnalytics {
  days: number;
  summary: {
    total: number;
    no_info: number;
    errors: number;
    avg_duration_ms: number;
    total_tokens: number;
  };
  top: QuestionStatItem[];
  unanswered: QuestionStatItem[];
}

export async function getQuestionAnalytics(days = 30, limit = 20): Promise<QuestionAnalytics> {
  const res = await apiFetch(`/v1/admin/questions?days=${days}&limit=${limit}`);
  if (!res.ok) throw new Error(await readError(res, "Savollar tahlilini olishda xatolik"));
  return res.json();
}

// ---- Savol + bot javobi jurnali — /v1/admin/questions/answers ----

// doubt — javob kod bilan tuzilgan va darhol chiqqan, AI fonda tahlil qilib
// savolga mos emas deb topgan (backend src/chat/answer_review.py)
export type AnswerVerdict = "ok" | "fixed" | "failed" | "unchecked" | "cached" | "doubt";

export interface AnswerLogItem {
  id: string;
  created_at: string;
  username?: string | null;
  question: string;
  answer: string;
  intent?: string | null;
  outcome: string;
  verdict?: AnswerVerdict | null;
  verdict_note?: string | null;
  // Javob qayta yozilgan bo'lsa — rad etilgan 1-variant tahlili
  first_draft_note?: string | null;
  duration_ms: number;
  // Javobni tekshirish uchun qo'shimcha ma'lumot
  full_name?: string | null;
  top_score?: number | null;
  sources_count?: number;
  // Tool-calling agenti chaqirgan asboblar (bo'sh — eski yo'l)
  tools?: string[];
  completion_tokens?: number;
  source_urls?: string[];
}

export interface AnswerLogPage {
  items: AnswerLogItem[];
  total: number;
  page: number;
  size: number;
  verdicts: Partial<Record<AnswerVerdict, number>>;
}

export interface AnswerLogQuery {
  days: number;
  // "rejected" — fixed + failed
  verdict?: "rejected" | AnswerVerdict;
  outcome?: string;
  search?: string;
  page?: number;
  size?: number;
}

export async function getAnswerLog(q: AnswerLogQuery): Promise<AnswerLogPage> {
  const params = new URLSearchParams({
    days: String(q.days),
    page: String(q.page ?? 1),
    size: String(q.size ?? 30),
  });
  if (q.verdict) params.set("verdict", q.verdict);
  if (q.outcome) params.set("outcome", q.outcome);
  if (q.search?.trim()) params.set("search", q.search.trim());
  const res = await apiFetch(`/v1/admin/questions/answers?${params.toString()}`);
  if (!res.ok) throw new Error(await readError(res, "Javoblar jurnalini olishda xatolik"));
  return res.json();
}

// Savol bergan xodimga admin xabari (matn va/yoki rasm) — bildirishnoma bo'lib boradi
export async function sendUserMessage(logId: string, text: string, image?: File | null): Promise<void> {
  const form = new FormData();
  form.append("text", text.trim());
  if (image) form.append("image", image);
  const res = await apiFetch(`/v1/admin/questions/${encodeURIComponent(logId)}/message`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) throw new Error(await readError(res, "Xabarni yuborishda xatolik"));
}

// ---- Audit jurnali — /v1/admin/audit-logs ----

export interface AuditLogItem {
  id: string;
  created_at: string;
  actor_id?: string | null;
  actor_username: string;
  // "user.update", "knowledge.delete" ... (backend src/audit/actions.py)
  action: string;
  target_type: string;
  target_id?: string | null;
  target_label?: string | null;
  details?: Record<string, unknown> | null;
  ip?: string | null;
}

export interface AuditLogPage {
  items: AuditLogItem[];
  total: number;
}

// newest — yangisidan, oldest — eskisidan, actor — bajaruvchi, action — amal
export type AuditSort = "newest" | "oldest" | "actor" | "action";

export async function listAuditLogs(
  opts: { targetType?: string; search?: string; sort?: AuditSort; page?: number; size?: number } = {}
): Promise<AuditLogPage> {
  const q = new URLSearchParams();
  if (opts.targetType) q.set("target_type", opts.targetType);
  if (opts.sort) q.set("sort", opts.sort);
  if (opts.search?.trim()) q.set("search", opts.search.trim());
  if (opts.page != null) q.set("page", String(opts.page));
  if (opts.size != null) q.set("size", String(opts.size));
  const qs = q.toString();
  const res = await apiFetch(`/v1/admin/audit-logs${qs ? `?${qs}` : ""}`);
  if (!res.ok) throw new Error(await readError(res, "Audit jurnalini olishda xatolik"));
  return res.json();
}

// ---- Zaxira nusxalar — /v1/admin/backups ----

export type BackupKind = "postgres" | "qdrant";

export interface BackupKindStatus {
  kind: BackupKind;
  last_result?: "ok" | "fail" | null;
  last_run_at?: string | null;
  latest_at?: string | null;
  count: number;
  total_size: number;
}

export interface BackupOverview {
  keep_days: number;
  available: boolean;
  statuses: BackupKindStatus[];
  files: { kind: BackupKind; name: string; size: number; created_at: string }[];
}

export async function getBackups(): Promise<BackupOverview> {
  const res = await apiFetch("/v1/admin/backups");
  if (!res.ok) throw new Error(await readError(res, "Zaxira nusxalarni olishda xatolik"));
  return res.json();
}

// Bilim bazasi snapshot'ini hoziroq navbatga qo'yadi (Celery bajaradi)
export async function runQdrantBackup(): Promise<void> {
  const res = await apiFetch("/v1/admin/backups/qdrant", { method: "POST" });
  if (!res.ok) throw new Error(await readError(res, "Zaxira nusxani boshlashda xatolik"));
}

// ---- Tizim holati — /v1/admin/system ----

export interface SystemComponent {
  // "postgres" | "redis" | "qdrant" | "ollama" | "rabbitmq" | "celery"
  name: string;
  ok: boolean;
  latency_ms: number;
  critical: boolean;
  detail: string;
}

export interface SystemStatus {
  status: "ok" | "degraded" | "down";
  checked_at: string;
  components: SystemComponent[];
  llm: {
    hours: number;
    questions: number;
    errors: number;
    no_info: number;
    tokens: number;
    p50_ms: number;
    p95_ms: number;
    max_ms: number;
    hourly: { hour: string; questions: number; errors: number; no_info: number; avg_ms: number }[];
    // Javob keshi — bugun
    cache_hits_today: number;
    cache_misses_today: number;
  };
}

export async function getSystemStatus(): Promise<SystemStatus> {
  const res = await apiFetch("/v1/admin/system");
  if (!res.ok) throw new Error(await readError(res, "Tizim holatini olishda xatolik"));
  return res.json();
}

// ---- Xavfli so'rovlar — /v1/admin/flagged-questions ----

export interface FlaggedQuestion {
  id: string;
  created_at: string;
  // "harmful" — noqonuniy/xavfli (yashirin ham), "profanity" — so'kinish
  kind: "harmful" | "profanity" | string;
  question: string;
  username?: string | null;
  user_name: string;
}

export async function listFlaggedQuestions(size = 100): Promise<{ items: FlaggedQuestion[]; total: number }> {
  const res = await apiFetch(`/v1/admin/flagged-questions?size=${size}`);
  if (!res.ok) throw new Error(await readError(res, "Ro'yxatni olishda xatolik"));
  return res.json();
}

// Bazada yo'q, ruxsat etilgan saytdan javob berilgan savollar
export interface WebAnswer {
  id: string;
  created_at: string;
  question: string;
  source_urls: string[];
  username?: string | null;
  user_name: string;
}

export async function listWebAnswers(size = 100): Promise<{ items: WebAnswer[]; total: number }> {
  const res = await apiFetch(`/v1/admin/web-answers?size=${size}`);
  if (!res.ok) throw new Error(await readError(res, "Ro'yxatni olishda xatolik"));
  return res.json();
}
