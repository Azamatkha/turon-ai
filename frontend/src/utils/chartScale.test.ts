import { describe, expect, it } from "vitest";
import { clip, fmtNumber, labelStep, niceTicks } from "./chartScale";

const W = { mln: "mln", mlrd: "mlrd", trln: "trln" };

describe("niceTicks", () => {
  it("nol doim ichida, chegaralar qamrab olinadi", () => {
    expect(niceTicks(0, 97)).toEqual([0, 25, 50, 75, 100]);
    const neg = niceTicks(-30, 70);
    expect(neg).toContain(0);
    expect(neg[0]).toBeLessThanOrEqual(-30);
    expect(neg[neg.length - 1]).toBeGreaterThanOrEqual(70);
  });
  it("bir xil va nol qiymatlarda yiqilmaydi", () => {
    expect(niceTicks(0, 0).length).toBeGreaterThan(1);
    expect(niceTicks(5, 5)[0]).toBe(0);
  });
});

describe("fmtNumber (backend fmt_number bilan bir xil)", () => {
  it.each([
    [1234567.8, {}, "1,23 mln"],
    [2.5e9, {}, "2,5 mlrd"],
    [1234.4, {}, "1 234"],
    [12.34, {}, "12,3"],
    [1.5, { unit: "%" }, "1,5%"],
    [1500000, { compact: false }, "1 500 000"],
    [100, {}, "100"],
    [-0.001, {}, "0"],
    [400, { unit: "mln so'm", compact: false }, "400 mln so'm"],
  ])("%s", (v, opts, text) => {
    expect(fmtNumber(v, W, opts)).toBe(text);
  });
});

describe("labelStep / clip", () => {
  it("tor joyda yorliqlarni siyraklashtiradi", () => {
    expect(labelStep(["01.2026", "02.2026"], 200)).toBe(1);
    expect(labelStep(Array(30).fill("01.2026"), 18)).toBeGreaterThan(2);
  });
  it("uzun nomni qisqartiradi", () => {
    expect(clip("Toshkent shahar", 8)).toBe("Toshken…");
    expect(clip("A", 8)).toBe("A");
  });
});
