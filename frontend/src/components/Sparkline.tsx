import { sparklinePoints } from "@/lib/history";
import type { PricePoint } from "@/lib/types";

const W = 84;
const H = 24;
const MAX_POINTS = 120;

export default function Sparkline({ ticker, points }: { ticker: string; points: PricePoint[] | undefined }) {
  const values = (points ?? []).slice(-MAX_POINTS).map((p) => p.value);
  const up = values.length < 2 || values[values.length - 1] >= values[0];
  const color = up ? "#22c55e" : "#ef4444";
  return (
    <svg
      data-testid={`sparkline-${ticker}`}
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      className="block overflow-visible"
      aria-hidden="true"
    >
      {values.length > 1 && (
        <polyline
          points={sparklinePoints(values, W, H, 2)}
          fill="none"
          stroke={color}
          strokeWidth={1.25}
          strokeLinejoin="round"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
      )}
    </svg>
  );
}
