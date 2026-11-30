"use client";

// The Recharts part of the forecast panel, kept in its own module so the charting
// library loads only when the panel scrolls into view (see SpendForecastChart.tsx).
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export type ForecastPoint = { date: string; actual?: number; baseline: number; optimized: number };

type ForecastLineChartProps = {
  series: ForecastPoint[];
  today: string;
  seriesNames: Record<string, string>;
};

export default function ForecastLineChart({ series, today, seriesNames }: ForecastLineChartProps) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={series} margin={{ top: 16, right: 24, left: 0, bottom: 0 }}>
        <CartesianGrid stroke="currentColor" vertical={false} />
        <XAxis dataKey="date" stroke="currentColor" tickLine={false} axisLine tickMargin={8} />
        <YAxis
          stroke="currentColor"
          tickLine={false}
          axisLine={false}
          width={64}
          tickFormatter={(val: number) => `$${val.toLocaleString()}`}
        />
        <ReferenceLine x={today} stroke="currentColor" label={{ value: "Today", position: "insideTopRight" }} />
        <Tooltip
          cursor={{ stroke: "currentColor" }}
          content={({ active, payload, label }) => {
            if (!active || !payload || payload.length === 0) return null;
            return (
              <div className="panel flex min-w-56 flex-col gap-1 bg-paper-3 p-3 text-xs">
                <div className="measured text-muted">{label}</div>
                {payload.map((entry) => (
                  <div key={String(entry.dataKey)} className="flex items-center justify-between gap-4">
                    <span className="text-ink-2">{seriesNames[String(entry.dataKey)]}</span>
                    <span className="measured text-ink">${Number(entry.value).toLocaleString()}</span>
                  </div>
                ))}
              </div>
            );
          }}
        />
        <Line
          className="series-baseline"
          type="monotone"
          dataKey="baseline"
          name="BAU Baseline (Unoptimized)"
          stroke="currentColor"
          strokeWidth={2}
          strokeDasharray="4 4"
          dot={false}
          isAnimationActive={false}
        />
        <Line
          className="series-optimized"
          type="monotone"
          dataKey="optimized"
          name="Optimized Run-rate"
          stroke="currentColor"
          strokeWidth={2}
          dot={false}
          isAnimationActive={false}
        />
        <Line
          className="series-actual"
          type="monotone"
          dataKey="actual"
          name="Actual Spend"
          stroke="currentColor"
          strokeWidth={2}
          dot={{ r: 3 }}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
