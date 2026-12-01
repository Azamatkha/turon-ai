import { describe, expect, it } from "vitest";
import type { EdoDepartment } from "../services/edoStructureService";
import { buildEdoTree, filterEdoItems } from "./edoTree";

const item = (edo_id: string, parent_id: string | null, name: string): EdoDepartment => ({
  edo_id, parent_id, name, level: 0, path: name, is_active: true, synced_at: "2026-12-01T00:00:00Z",
});

const items = [
  item("1", null, "Bosh bank"),
  item("2", "1", "IT departamenti"),
  item("3", "2", "SI boshqarmasi"),
  item("4", null, "Buxoro BXM"),
];

describe("edoTree", () => {
  it("daraxt quradi va tartibni saqlaydi", () => {
    const roots = buildEdoTree(items);
    expect(roots.map((r) => r.name)).toEqual(["Bosh bank", "Buxoro BXM"]);
    expect(roots[0].children[0].children[0].name).toBe("SI boshqarmasi");
  });

  it("otasi yo'q tugun yo'qolmaydi", () => {
    expect(buildEdoTree([items[2]]).map((r) => r.edo_id)).toEqual(["3"]);
  });

  it("qidiruv ota tugunlarni ham qoldiradi", () => {
    expect(filterEdoItems(items, "si bosh").map((i) => i.edo_id)).toEqual(["1", "2", "3"]);
    expect(filterEdoItems(items, "  ")).toHaveLength(4);
    expect(filterEdoItems(items, "yo'q")).toHaveLength(0);
  });
});
