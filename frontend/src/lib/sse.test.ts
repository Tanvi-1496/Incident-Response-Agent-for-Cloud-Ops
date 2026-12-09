import { describe, expect, it } from "vitest";
import { parseFrame } from "./sse";

describe("parseFrame", () => {
  it("parses id, event type and JSON data", () => {
    expect(parseFrame('id: 42\nevent: incident.updated\ndata: {"key":"INC-1"}')).toEqual({
      id: "42",
      type: "incident.updated",
      data: { key: "INC-1" },
    });
  });

  it("ignores keep-alive comments", () => {
    expect(parseFrame(": keep-alive")).toBeNull();
  });

  it("joins multi-line data", () => {
    expect(parseFrame('data: {"a":\ndata: 1}')?.data).toEqual({ a: 1 });
  });

  it("returns null for malformed JSON instead of throwing", () => {
    expect(parseFrame("data: {nope")).toBeNull();
  });
});
