import type { EdoDepartment, EdoEmployee } from "../services/edoStructureService";

export interface EdoTreeNode extends EdoDepartment {
  children: EdoTreeNode[];
  employees: EdoEmployee[];
}

// Tekis ro'yxatdan daraxt. Otasi ro'yxatda yo'q tugun (masalan nofaollari
// yashirilganda) ildizga chiqadi — ko'rinmay yo'qolib qolmasin.
export function buildEdoTree(items: EdoDepartment[], employees: EdoEmployee[] = []): EdoTreeNode[] {
  const byId = new Map<string, EdoTreeNode>(
    items.map((i) => [i.edo_id, { ...i, children: [], employees: [] }]),
  );
  for (const e of employees) byId.get(e.department_id)?.employees.push(e);
  const roots: EdoTreeNode[] = [];
  for (const node of byId.values()) {
    const parent = node.parent_id ? byId.get(node.parent_id) : undefined;
    if (parent && parent !== node) parent.children.push(node);
    else roots.push(node);
  }
  return roots;
}

// Katta-kichik harf va apostrof turi (‘ ’ ʻ ʼ `) farq qilmasin
const norm = (s: string) => s.toLowerCase().replace(/[‘’ʻʼ`´]/g, "'");

// Qidiruv: nomi mos bo'limlar (barcha xodimlari bilan), ismi yoki lavozimi mos
// xodimlar, va ularning barcha ota tugunlari
export function filterEdo(
  items: EdoDepartment[],
  employees: EdoEmployee[],
  query: string,
): { items: EdoDepartment[]; employees: EdoEmployee[] } {
  const q = norm(query.trim());
  if (!q) return { items, employees };
  const byId = new Map(items.map((i) => [i.edo_id, i]));
  const named = new Set(items.filter((i) => norm(i.name).includes(q)).map((i) => i.edo_id));
  const people = employees.filter(
    (e) => named.has(e.department_id) || norm(`${e.full_name} ${e.position}`).includes(q),
  );
  const keep = new Set<string>();
  for (const id of [...named, ...people.map((e) => e.department_id)]) {
    let cur = byId.get(id);
    while (cur && !keep.has(cur.edo_id)) {
      keep.add(cur.edo_id);
      cur = cur.parent_id ? byId.get(cur.parent_id) : undefined;
    }
  }
  return { items: items.filter((i) => keep.has(i.edo_id)), employees: people };
}
