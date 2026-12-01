// Ichki IP raqam qidiruvi — tarkibiy tuzilma bo'ylab (/v1/users/directory/*).
// Mobil ilova eski /v1/users/directory va /directory/departments dan foydalanadi.

import { apiFetch } from "./authService";

export interface DirectoryUnit {
  id: string;
  parent_id: string | null;
  name: string;
}

export interface DirectoryEntry {
  id: string;
  full_name: string;
  position: string | null;
  department: string | null;
  ip_number: string | null;
}

/** Tarkibiy tuzilma: xodimi bor bo'limlar (tekis ro'yxat). */
export async function fetchDirectoryStructure(): Promise<DirectoryUnit[]> {
  const res = await apiFetch("/v1/users/directory/structure");
  if (!res.ok) throw new Error(`directory structure: ${res.status}`);
  return (await res.json()) as DirectoryUnit[];
}

/** Bo'lim xodimlari yoki qidiruv (bo'lim berilsa — quyi bo'limlari ichida). */
export async function fetchDirectoryStaff(params: { unit?: string; q?: string }): Promise<DirectoryEntry[]> {
  const qs = new URLSearchParams();
  if (params.unit) qs.set("unit", params.unit);
  if (params.q) qs.set("q", params.q);
  const res = await apiFetch(`/v1/users/directory/staff?${qs.toString()}`);
  if (!res.ok) throw new Error(`directory staff: ${res.status}`);
  return (await res.json()) as DirectoryEntry[];
}
