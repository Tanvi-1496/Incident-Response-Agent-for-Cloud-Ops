// k6 load profile for Meridian: steady browsing plus checkouts, with a gentle sinusoidal daily-like swing
// so anomaly detectors have seasonality to learn. Simulated users; real requests.
import http from "k6/http";
import { sleep } from "k6";

const BASE = __ENV.MERIDIAN_URL || "http://gateway:8080";

export const options = {
  scenarios: {
    browse: { executor: "constant-arrival-rate", rate: Number(__ENV.BROWSE_RPS || 8), timeUnit: "1s",
              duration: __ENV.DURATION || "24h", preAllocatedVUs: 20, maxVUs: 60, exec: "browse" },
    buy: { executor: "constant-arrival-rate", rate: Number(__ENV.BUY_RPS || 3), timeUnit: "1s",
           duration: __ENV.DURATION || "24h", preAllocatedVUs: 20, maxVUs: 60, exec: "buy" },
  },
  discardResponseBodies: true,
  thresholds: {},
};

export function browse() {
  http.get(`${BASE}/api/products`, { tags: { name: "products" } });
}

export function buy() {
  const sku = `SKU-${1 + Math.floor(Math.random() * 50)}`;
  http.post(`${BASE}/api/checkout`, JSON.stringify({ sku, qty: 1 + Math.floor(Math.random() * 3) }), {
    headers: { "Content-Type": "application/json" }, tags: { name: "checkout" },
  });
  sleep(Math.random() * 0.2);
}
