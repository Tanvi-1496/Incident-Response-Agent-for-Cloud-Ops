import { describe, expect, it } from "vitest";
import { dependantsOf, layerServices } from "./TopologyPage";

const svc = (...n: string[]) => n.map((service) => ({ service, open_incidents: [] }));
const live = {
  services: svc("catalog", "gateway", "inventory", "orders", "payments", "psp-sim"),
  edges: [
    { caller: "gateway", callee: "catalog", calls: 5524 },
    { caller: "gateway", callee: "orders", calls: 2076 },
    { caller: "orders", callee: "inventory", calls: 2075 },
    { caller: "orders", callee: "payments", calls: 2043 },
    { caller: "payments", callee: "psp-sim", calls: 2043 },
  ],
};

describe("topology", () => {
  it("layers callers left of callees by longest call path", () => {
    const l = layerServices(live);
    expect(Object.fromEntries(l)).toEqual({ gateway: 0, catalog: 1, orders: 1, inventory: 2, payments: 2, "psp-sim": 3 });
  });

  it("terminates on cycles", () => {
    const l = layerServices({ services: svc("a", "b"), edges: [{ caller: "a", callee: "b", calls: 1 }, { caller: "b", callee: "a", calls: 1 }] });
    expect(Math.max(...l.values())).toBeLessThan(2);
  });

  it("blast radius is every transitive caller", () => {
    expect([...dependantsOf(live, "inventory")].sort()).toEqual(["gateway", "orders"]);
    expect([...dependantsOf(live, "gateway")]).toEqual([]);
  });
});
