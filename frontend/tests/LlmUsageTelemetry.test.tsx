import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AiModulesPanel } from "../src/components/AiModulesPanel";
import type { ExecutionModulesSnapshot } from "../src/types/protocol";

describe("AiModulesPanel LLM usage telemetry & gateway quota probe", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("displays token usage breakdown and probes gateway quota without burning tokens", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/ai/usage/probe")) {
        return new Response(
          JSON.stringify({
            checked_at_ms: 1798370000000,
            reachable: true,
            key_valid: true,
            quota_exhausted: false,
            supports_remote_quota: false,
            available_models: ["grok-4.7", "grok-4.7-build-fast"],
            remote_quota: null,
            rate_limits: null,
            latency_ms: 112,
            message_ru:
              "Ключ активен (доступно моделей: 2). Коннектор не раскрывает внешний остаток квоты до HTTP 429.",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/ai/usage/reset")) {
        return new Response(
          JSON.stringify({
            total_calls: 0,
            success_calls: 0,
            failed_calls: 0,
            quota_exhausted_calls: 0,
            input_tokens: 0,
            output_tokens: 0,
            total_tokens: 0,
            cached_tokens: 0,
            reasoning_tokens: 0,
            today_date_utc: "2026-12-27",
            today_calls: 0,
            today_input_tokens: 0,
            today_output_tokens: 0,
            today_total_tokens: 0,
            today_quota_exhausted_calls: 0,
            daily_call_budget: 0,
            daily_token_budget: 0,
            daily_call_utilization_pct: null,
            daily_token_utilization_pct: null,
            avg_latency_ms: null,
            by_operation: {},
            by_model: {},
            rate_limits: null,
            last_quota_probe: null,
            recent_calls: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response("{}", { status: 404 });
    });

    const sampleModules: ExecutionModulesSnapshot = {
      ai_configured: true,
      ai_base_url: "https://apiai.cods.live/v1",
      ai_model: "grok-4.7",
      ai_protocol: "responses",
      ai_effort: "",
      masked_api_key: "agk_01...ca1241",
      graph_fsm_enabled: true,
      ai_branching_enabled: true,
      ai_healing_enabled: true,
      ai_vision_enabled: false,
      auto_sequential_fallback: true,
      effective_ai_branching: true,
      effective_ai_healing: true,
      circuit_open: false,
      degraded_reason: null,
      consecutive_failures: 0,
      auto_fallback_count: 0,
      total_ai_calls: 4,
      last_latency_ms: 410,
      effective_mode_label_ru: "Гибридный (Графовый FSM + AI-супервизор)",
      llm_usage: {
        total_calls: 4,
        success_calls: 4,
        failed_calls: 0,
        quota_exhausted_calls: 0,
        input_tokens: 8200,
        output_tokens: 640,
        total_tokens: 8840,
        cached_tokens: 1200,
        reasoning_tokens: 390,
        today_date_utc: "2026-12-27",
        today_calls: 4,
        today_input_tokens: 8200,
        today_output_tokens: 640,
        today_total_tokens: 8840,
        today_quota_exhausted_calls: 0,
        daily_call_budget: 100,
        daily_token_budget: 0,
        daily_call_utilization_pct: 4.0,
        daily_token_utilization_pct: null,
        avg_latency_ms: 410,
        by_operation: {
          ai_healing: {
            calls: 2,
            success_calls: 2,
            failed_calls: 0,
            quota_exhausted_calls: 0,
            input_tokens: 5000,
            output_tokens: 340,
            total_tokens: 5340,
            cached_tokens: 800,
            reasoning_tokens: 210,
            last_latency_ms: 450,
          },
        },
        by_model: {},
        rate_limits: null,
        last_quota_probe: null,
      },
    };

    render(<AiModulesPanel modules={sampleModules} onUpdate={() => {}} />);

    expect(screen.getByTestId("llm-usage-telemetry-card")).toBeTruthy();
    expect(screen.getByText(/AI-саморемонт шагов/)).toBeTruthy();

    fireEvent.click(screen.getByTestId("probe-ai-quota-btn"));

    await waitFor(() => {
      expect(screen.getByTestId("llm-quota-probe-banner").textContent).toContain(
        "доступно моделей: 2"
      );
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId("reset-ai-usage-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("llm-total-tokens").textContent).toBe("0 / 0");
    });
  });
});
