import { describe, expect, it } from "vitest";
import type { EdoDepartment, EdoEmployee } from "../services/edoStructureService";
import { buildEdoTree, filterEdo } from "./edoTree";

const item = (edo_id: string, parent_id: string | null, name: string): EdoDepartment => ({
  edo_id, parent_id, name, level: 0, path: name, is_active: true, synced_at: "2026-12-01T00:00:00Z",
});

const items = [
  item("1", null, "Bosh bank"),
  item("2", "1", "IT departamenti"),
  item("3", "2", "SI boshqarmasi"),
  item("4", null, "Buxoro BXM"),
];

const person = (edo_id: string, department_id: string, full_name: string, position = ""): EdoEmployee => ({
  edo_id, department_id, full_name, position, is_active: true,
});

const people = [
  person("10", "2", "Aliyev Vali G‘ani o‘g‘li", "Departament direktori"),
  person("11", "2", "Karimova Nodira"),
  person("12", "4", "Tosheva Lola"),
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

  it("xodimlarni bo'limiga tartibi bilan joylaydi", () => {
    const it = buildEdoTree(items, people)[0].children[0];
    expect(it.employees.map((e) => e.edo_id)).toEqual(["10", "11"]);
  });

  it("qidiruv ota tugunlarni ham qoldiradi", () => {
    expect(filterEdo(items, people, "si bosh").items.map((i) => i.edo_id)).toEqual(["1", "2", "3"]);
    expect(filterEdo(items, people, "  ").items).toHaveLength(4);
    expect(filterEdo(items, people, "yo'q").items).toHaveLength(0);
  });

  it("xodim ismi va lavozimi bo'yicha topadi, apostrof turi muhim emas", () => {
    for (const q of ["g'ani o'g'li", "DIREKTORI"]) {
      const res = filterEdo(items, people, q);
      expect(res.items.map((i) => i.edo_id)).toEqual(["1", "2"]);
      expect(res.employees.map((e) => e.edo_id)).toEqual(["10"]);
    }
    // Bo'lim nomi mos kelsa — barcha xodimlari
    expect(filterEdo(items, people, "it dep").employees).toHaveLength(2);
  });
});
