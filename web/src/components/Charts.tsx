import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";

export function usePalette() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || "dark");
  useEffect(() => {
    const obs = new MutationObserver(() => setTheme(document.documentElement.dataset.theme || "dark"));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);
  const dark = theme !== "light";
  return {
    dark,
    text: dark ? "#8fa1b6" : "#5b6b7f",
    textStrong: dark ? "#e6edf3" : "#14212f",
    grid: dark ? "rgba(148,163,184,0.12)" : "rgba(30,50,70,0.10)",
    axis: dark ? "rgba(148,163,184,0.25)" : "rgba(30,50,70,0.22)",
    panel: dark ? "#111821" : "#ffffff",
    teal: "#2dd4bf",
    blue: "#60a5fa",
    amber: "#fbbf24",
    rose: "#fb7185",
    violet: "#a78bfa",
    green: "#4ade80",
    faint: dark ? "rgba(148,163,184,0.35)" : "rgba(30,50,70,0.35)",
  };
}

export function Chart({ option, height = 260, className = "" }: { option: any; height?: number | string; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(ref.current);
    return () => { ro.disconnect(); chart.dispose(); chartRef.current = null; };
  }, []);
  useEffect(() => {
    chartRef.current?.setOption(option, true);
  }, [option]);
  useEffect(() => {
    const obs = new MutationObserver(() => chartRef.current?.resize());
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);
  return <div ref={ref} className={className} style={{ width: "100%", height }} />;
}

export function Spark({ values, color = "var(--accent)", height = 28 }: { values: number[]; color?: string; height?: number }) {
  if (!values.length) return <div style={{ height }} />;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => `${(i / Math.max(1, values.length - 1)) * 100},${100 - ((v - min) / span) * 88 - 6}`).join(" ");
  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" style={{ width: "100%", height }} aria-hidden="true">
      <polyline points={pts} fill="none" stroke={color} strokeWidth="2.2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function Gauge({ value, max = 100, label, sub, color = "#2dd4bf" }:
  { value: number | null; max?: number; label: string; sub?: string; color?: string }) {
  const pct = value === null ? 0 : Math.max(0, Math.min(100, (value / max) * 100));
  const r = 42;
  const c = 2 * Math.PI * r;
  return (
    <div className="gauge">
      <svg viewBox="0 0 110 110" className="gauge-svg">
        <circle cx="55" cy="55" r={r} fill="none" stroke="var(--border)" strokeWidth="8" />
        <circle cx="55" cy="55" r={r} fill="none" stroke={color} strokeWidth="8" strokeLinecap="round"
          strokeDasharray={`${(pct / 100) * c} ${c}`} transform="rotate(-90 55 55)" />
      </svg>
      <div className="gauge-center">
        <strong>{value === null ? "—" : Math.round(value)}</strong>
        <span>{label}</span>
      </div>
      {sub && <div className="gauge-sub">{sub}</div>}
    </div>
  );
}
