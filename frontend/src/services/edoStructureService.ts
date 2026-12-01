// EDO tashkiliy tuzilmasi — /v1/admin/edo-structure (faqat o'qish + sinx)

import { apiFetch, readApiError } from "./authService";

export interface EdoDepartment {
  edo_id: string;
  parent_id: string | null;
  name: string;
  level: number;
  path: string;
  is_active: boolean;
  synced_at: string;
}

export interface EdoEmployee {
  edo_id: string;
  department_id: string;
  full_name: string;
  position: string;
  is_active: boolean;
}

export interface EdoSyncResult {
  started_at: string;
  finished_at: string;
  ok: boolean;
  error: string | null;
  found: number;
  created: number;
  updated: number;
  unchanged: number;
  deactivated: number;
  employees_found: number;
  employees_created: number;
  employees_updated: number;
  employees_deactivated: number;
}

export interface EdoStructure {
  configured: boolean;
  running: boolean;
  last_synced_at: string | null;
  last: EdoSyncResult | null;
  items: EdoDepartment[];
  employees: EdoEmployee[];
}

export async function getEdoStructure(): Promise<EdoStructure> {
  const res = await apiFetch("/v1/admin/edo-structure");
  if (!res.ok) throw new Error(await readApiError(res, "Tuzilmani olishda xatolik"));
  return res.json();
}

// Sinxni navbatga qo'yadi — Celery bajaradi, natija getEdoStructure'da ko'rinadi
export async function startEdoSync(): Promise<void> {
  const res = await apiFetch("/v1/admin/edo-structure/sync", { method: "POST" });
  if (!res.ok) throw new Error(await readApiError(res, "Sinxni boshlab bo'lmadi"));
}
