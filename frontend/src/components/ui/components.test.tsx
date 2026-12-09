import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Button, IconButton } from "./Button";
import { SeverityBadge } from "./Badge";
import { StatusGlyph } from "./StatusGlyph";
import { LifecycleTrack } from "./LifecycleTrack";
import { ModeBanner } from "./ModeBanner";
import { Stat } from "./Stat";
import { EmptyState, ErrorState } from "./States";
import { DataTable } from "./DataTable";
import { axeViolations } from "@/test/axe";

describe("Button", () => {
  it("calls onClick and is accessible", async () => {
    const onClick = vi.fn();
    const { container } = render(<Button onClick={onClick}>Approve</Button>);
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(onClick).toHaveBeenCalledOnce();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("is disabled and busy while loading", () => {
    render(<Button loading>Save</Button>);
    const b = screen.getByRole("button", { name: /save/i });
    expect(b).toBeDisabled();
    expect(b).toHaveAttribute("aria-busy", "true");
  });

  it("defaults to type=button so it never submits forms by accident", () => {
    render(<Button>Go</Button>);
    expect(screen.getByRole("button")).toHaveAttribute("type", "button");
  });

  it("IconButton requires and exposes an accessible name", () => {
    render(<IconButton label="Close panel">x</IconButton>);
    expect(screen.getByRole("button", { name: "Close panel" })).toBeInTheDocument();
  });
});

describe("Status communication", () => {
  it("StatusGlyph conveys state without relying on colour", () => {
    render(<StatusGlyph status="critical" />);
    expect(screen.getByRole("img", { name: "Critical" })).toHaveTextContent("◆");
  });

  it("SeverityBadge shows text, not only colour", () => {
    render(<SeverityBadge severity="sev2" />);
    expect(screen.getByText("SEV2")).toBeInTheDocument();
  });

  it("LifecycleTrack marks the current step", () => {
    render(<LifecycleTrack status="investigating" />);
    expect(screen.getByText("Investigating (current)")).toBeInTheDocument();
    expect(screen.getByText("Triaged (done)")).toBeInTheDocument();
  });

  it("LifecycleTrack flags off-track states", () => {
    render(<LifecycleTrack status="escalated" />);
    expect(screen.getByText(/Escalated/)).toBeInTheDocument();
  });

  it("ModeBanner is hidden for live data and labelled otherwise", () => {
    const { container, rerender } = render(<ModeBanner mode="live" />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ModeBanner mode="demo" />);
    expect(screen.getByText(/simulated workload/i)).toBeInTheDocument();
  });
});

describe("Data presentation", () => {
  it("Stat always shows its sample size", () => {
    render(<Stat label="MTTR" value="12:00" sampleSize={4} />);
    expect(screen.getByText("n=4")).toBeInTheDocument();
  });

  it("EmptyState explains why it is empty", () => {
    render(<EmptyState title="No incidents" description="Incidents appear when alerts fire." />);
    expect(screen.getByText("Incidents appear when alerts fire.")).toBeInTheDocument();
  });

  it("ErrorState shows the correlation id and retries", async () => {
    const retry = vi.fn();
    render(<ErrorState error={Object.assign(new Error("boom"), { correlationId: "abc123" })} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("abc123");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalled();
  });

  it("DataTable renders rows, supports keyboard activation and shows an empty state", async () => {
    const onRow = vi.fn();
    const cols = [{ key: "k", header: "Key", cell: (r: { k: string }) => r.k }];
    const { rerender, container } = render(
      <DataTable caption="Incidents" columns={cols} rows={[{ k: "INC-1" }]} rowKey={(r) => r.k} onRowClick={onRow} empty={{ title: "None", description: "Nothing yet" }} />,
    );
    screen.getByText("INC-1").closest("tr")!.focus();
    await userEvent.keyboard("{Enter}");
    expect(onRow).toHaveBeenCalledWith({ k: "INC-1" });
    expect(await axeViolations(container)).toEqual([]);
    rerender(<DataTable caption="Incidents" columns={cols} rows={[]} rowKey={(r) => r.k} empty={{ title: "None", description: "Nothing yet" }} />);
    expect(screen.getByText("Nothing yet")).toBeInTheDocument();
  });
});
