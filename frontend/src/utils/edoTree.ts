import type { EdoDepartment } from "../services/edoStructureService";

export interface EdoTreeNode extends EdoDepartment {
  children: EdoTreeNode[];
}

// Tekis ro'yxatdan daraxt. Otasi ro'yxatda yo'q tugun (masalan nofaollari
// yashirilganda) ildizga chiqadi — ko'rinmay yo'qolib qolmasin.
export function buildEdoTree(items: EdoDepartment[]): EdoTreeNode[] {
  const byId = new Map<string, EdoTreeNode>(items.map((i) => [i.edo_id, { ...i, children: [] }]));
  const roots: EdoTreeNode[] = [];
  for (const node of byId.values()) {
    const parent = node.parent_id ? byId.get(node.parent_id) : undefined;
    if (parent && parent !== node) parent.children.push(node);
    else roots.push(node);
  }
  return roots;
}

// Qidiruv: nomi mos tugunlar va ularning barcha ota tugunlari
export function filterEdoItems(items: EdoDepartment[], query: string): EdoDepartment[] {
  const q = query.trim().toLowerCase();
  if (!q) return items;
  const byId = new Map(items.map((i) => [i.edo_id, i]));
  const keep = new Set<string>();
  for (const item of items) {
    if (!item.name.toLowerCase().includes(q)) continue;
    let cur: EdoDepartment | undefined = item;
    while (cur && !keep.has(cur.edo_id)) {
      keep.add(cur.edo_id);
      cur = cur.parent_id ? byId.get(cur.parent_id) : undefined;
    }
  }
  return items.filter((i) => keep.has(i.edo_id));
}
