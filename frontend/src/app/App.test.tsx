import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

vi.mock("../shared/api/client", () => ({
  getHealth: vi.fn(),
}));

import { getHealth } from "../shared/api/client";

const mockedGetHealth = vi.mocked(getHealth);

function renderApp() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("application shell", () => {
  beforeEach(() => {
    mockedGetHealth.mockResolvedValue({ status: "ok" });
  });

  it("renders the placeholder homepage and backend status", async () => {
    renderApp();

    expect(
      screen.getByRole("heading", { name: "Welcome to StayHub" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Backend status: ok")).toBeInTheDocument();
  });
});
