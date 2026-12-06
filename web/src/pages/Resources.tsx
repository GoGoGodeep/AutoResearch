import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fmt, post } from "../api";
import type { ResourceSample } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, Empty, ErrorBox, Metric, Pill, Spinner, useToast } from "../components/ui";
import { Chart, Gauge, usePalette } from "../components/Charts";

export function ResourcesPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const palette = usePalette();
  const [smoke, setSmoke] = useState<any>(null);
  const live = useQuery({ queryKey: ["resources"], queryFn: () => api<any>("/api/resources"), refetchInterval: 5000 });
  const series = useQuery({ queryKey: ["resource-series"], queryFn: () => api<any>("/api/resources/series?minutes=120"), refetchInterval: 15000 });
  const info = useQuery({ queryKey: ["system-info"], queryFn: () => api<any>("/api/system/info") });
  const gpuSmoke = useMutation({
    mutationFn: () => post<any>("/api/gpu/smoke"),
    onSuccess: (res) => { setSmoke(res.result); toast.push(res.result.status === "pass" ? "CUDA kernel PASS" : "CUDA kernel failed", res.result.status === "pass" ? "ok" : "bad"); },
    onError: (e) => toast.push(e instanceof Error ? e.message : "GPU test failed", "bad"),
  });
  const oom = useMutation({
    mutationFn: () => post<any>("/api/gpu/oom-probe"),
    onSuccess: (res) => { setSmoke(res.result); toast.push(res.result.status === "pass" ? "OOM handling PASS" : "OOM probe failed", res.result.status === "pass" ? "ok" : "bad"); },
    onError: (e) => toast.push(e instanceof Error ? e.message : "OOM probe failed", "bad"),
  });

  const rows: ResourceSample[] = series.data?.series || [];
  const sample = live.data?.sample;
  const cpuOption = useMemo(() => ({
    backgroundColor: "transparent",
    grid: { left: 38, right: 14, top: 20, bottom: 26 },
    tooltip: { trigger: "axis", backgroundColor: palette.panel, borderColor: palette.grid, textStyle: { color: palette.textStrong, fontSize: 11 } },
    legend: { right: 0, top: 0, textStyle: { color: palette.text, fontSize: 10 }, itemWidth: 10, itemHeight: 2 },
    xAxis: { type: "category", data: rows.map((r) => fmt.time(r.ts).slice(-5)), axisLabel: { color: palette.text, fontSize: 8, hideOverlap: true }, axisLine: { lineStyle: { color: palette.axis } }, axisTick: { show: false } },
    yAxis: { type: "value", max: 100, splitLine: { lineStyle: { color: palette.grid } }, axisLabel: { color: palette.text, fontSize: 9 } },
    series: [
      { name: "CPU 占用率", type: "line", data: rows.map((r) => r.cpu_pct), symbol: "none", lineStyle: { color: palette.blue, width: 1.4 }, areaStyle: { color: palette.blue, opacity: 0.05 } },
      { name: "内存占用率", type: "line", data: rows.map((r) => r.ram_pct), symbol: "none", lineStyle: { color: palette.violet, width: 1.4 } },
    ],
  }), [rows, palette]);
  const gpuOption = useMemo(() => ({
    backgroundColor: "transparent",
    grid: { left: 42, right: 14, top: 20, bottom: 26 },
    tooltip: { trigger: "axis", backgroundColor: palette.panel, borderColor: palette.grid, textStyle: { color: palette.textStrong, fontSize: 11 } },
    legend: { right: 0, top: 0, textStyle: { color: palette.text, fontSize: 10 }, itemWidth: 10, itemHeight: 2 },
    xAxis: { type: "category", data: rows.map((r) => fmt.time(r.ts).slice(-5)), axisLabel: { color: palette.text, fontSize: 8, hideOverlap: true }, axisLine: { lineStyle: { color: palette.axis } }, axisTick: { show: false } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: palette.grid } }, axisLabel: { color: palette.text, fontSize: 9 } },
    series: [
      { name: "GPU 利用率", type: "line", data: rows.map((r) => r.gpu_util), symbol: "none", lineStyle: { color: palette.teal, width: 1.5 }, areaStyle: { color: palette.teal, opacity: 0.06 } },
      { name: "显存 MiB", type: "line", data: rows.map((r) => r.gpu_mem_used_mb), symbol: "none", lineStyle: { color: palette.amber, width: 1.2 } },
    ],
  }), [rows, palette]);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">主机遥测</div>
          <h1>资源监控</h1>
          <p className="lede">NVML / nvidia-smi + psutil。缺失的遥测显示为不可用，绝不填零冒充。</p>
        </div>
        <div className="row gap">
          <Pill tone={sample?.available?.gpu ? "ok" : "bad"} dot>{sample?.available?.gpu ? "GPU 遥测在线" : "GPU 遥测不可用"}</Pill>
          <Button icon="activity" onClick={() => qc.invalidateQueries()}>刷新</Button>
        </div>
      </div>

      <div className="metric-grid">
        <Metric label="CPU" value={fmt.pct(sample?.cpu_pct, 0)} sub={`${info.data?.cpu_count || "—"} 个逻辑核心`} icon="cpu" />
        <Metric label="内存" value={fmt.pct(sample?.ram_pct, 0)} sub={`${fmt.num(sample?.ram_used_mb)} / ${fmt.num(info.data?.ram_total_mb)} MiB`} icon="layers" />
        <Metric label="GPU" value={sample?.gpu_util != null ? `${sample.gpu_util}%` : "—"} sub={sample?.gpu_temp_c != null ? `${sample.gpu_temp_c}°C · ${Math.round(sample.gpu_power_w || 0)}W` : "不可用"} icon="gpu" />
        <Metric label="显存" value={sample?.gpu_mem_used_mb != null ? `${Math.round(sample.gpu_mem_used_mb)} MiB` : "—"} sub={sample?.gpu_mem_total_mb ? `of ${Math.round(sample.gpu_mem_total_mb)} MiB` : "不可用"} icon="database" />
        <Metric label="磁盘可用" value={`${fmt.num(sample?.disk_free_gb)} GB`} sub="数据卷" icon="database" />
        <Metric label="沙箱" value="process" sub="仅数据候选" icon="shield" />
      </div>

      <div className="grid two">
        <Card title="CPU / 内存" subtitle="研究 Worker 每 10 秒采样">
          {rows.length ? <Chart option={cpuOption} height={260} /> : <Empty title="暂无采样" hint="启动 Worker 后会采集资源遥测。" icon="activity" />}
        </Card>
        <Card title="GPU 利用率 / 显存" subtitle={sample?.available?.gpu ? "NVIDIA GeForce RTX 5060 Ti" : "遥测不可用"}>
          {rows.some((r) => r.gpu_util != null) ? <Chart option={gpuOption} height={260} /> : <Empty title="暂无 GPU 采样" hint={sample?.available?.gpu_error || "启动 Worker 后会采集遥测。"} icon="gpu" />}
        </Card>
      </div>

      <div className="grid three">
        <Card title="GPU 快照" subtitle="只读遥测">
          <div className="gauge-row">
            <Gauge value={sample?.gpu_mem_used_mb ?? null} max={sample?.gpu_mem_total_mb || 1} label="显存" sub={sample?.gpu_mem_total_mb ? `共 ${Math.round(sample.gpu_mem_total_mb)} MiB` : "不可用"} />
          </div>
          <div className="kv-list">
            <div className="kv"><span>利用率</span><strong>{sample?.gpu_util != null ? `${sample.gpu_util}%` : "unavailable"}</strong></div>
            <div className="kv"><span>温度</span><strong>{sample?.gpu_temp_c != null ? `${sample.gpu_temp_c} °C` : "unavailable"}</strong></div>
            <div className="kv"><span>功耗</span><strong>{sample?.gpu_power_w != null ? `${sample.gpu_power_w} W` : "unavailable"}</strong></div>
            <div className="kv"><span>来源</span><strong className="small">{sample?.source || "—"}</strong></div>
          </div>
        </Card>
        <Card title="CUDA 冒烟测试" subtitle="通过驱动 API 执行真实 PTX 向量加法内核">
          <p className="small muted">在隔离子进程中于 RTX 5060 Ti 上执行真实内核。不需要 CUDA Toolkit 或 PyTorch。</p>
          <div className="row gap mt12">
            <Button variant="primary" icon="zap" loading={gpuSmoke.isPending} onClick={() => gpuSmoke.mutate()}>运行内核测试</Button>
            <Button variant="danger" icon="alert" loading={oom.isPending} onClick={() => { if (confirm("运行受监督的 OOM 探测？它会在子进程中申请超过显存的显存，然后释放。")) oom.mutate(); }}>OOM 探测</Button>
          </div>
          {smoke && (
            <div className={`notice ${smoke.status === "pass" ? "" : "bad"} mt16`}>
              <Icon name={smoke.status === "pass" ? "check" : "alert"} size={16} />
              <div>
                <div><strong>{smoke.status?.toUpperCase()}</strong> · {smoke.device || smoke.error || ""}</div>
                {smoke.kernel && <div className="mono small">{smoke.kernel} · n={smoke.n} · {smoke.duration_ms} ms</div>}
                {smoke.result && <div className="mono small">result={smoke.result}</div>}
              </div>
            </div>
          )}
        </Card>
        <Card title="主机" subtitle="实测环境，而非假设">
          <div className="kv-list">
            <div className="kv"><span>系统</span><strong className="small">Windows 11 · 10.0.26200</strong></div>
            <div className="kv"><span>Python</span><strong className="mono small">{info.data?.python || "—"}</strong></div>
            <div className="kv"><span>Node</span><strong className="mono small">{info.data?.node || "—"}</strong></div>
            <div className="kv"><span>Git</span><strong className="mono small">{info.data?.git || "未找到"}</strong></div>
            <div className="kv"><span>Docker / WSL</span><strong className="small">{info.data ? `${info.data.docker ? "是" : "否"} / ${info.data.wsl ? "是" : "否"}` : "—"}</strong></div>
            <div className="kv"><span>Worker</span><Pill tone={info.data?.worker_online ? "ok" : "warn"}>{info.data?.worker_online ? "在线" : "离线"}</Pill></div>
          </div>
          <div className="notice mt16"><Icon name="alert" size={15} /><div>GPU 实验全局串行；准入默认预留 {info.data?.gpu ? "1 GiB" : "—"}。当前 Demo 没有 GPU 任务。</div></div>
        </Card>
      </div>
    </div>
  );
}



