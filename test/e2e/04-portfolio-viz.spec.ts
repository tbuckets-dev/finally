import { expect, test } from '@playwright/test';
import { apiPortfolio, ensureHolding, openApp, parseColor, readHeatmapCell, tid } from './helpers';

const HELD = ['NVDA', 'AMZN'];

/**
 * PLAN §10: linear scale from −5% (full red) through 0% (neutral gray) to +5%
 * (full green), clamped beyond ±5%. Endpoints as implemented by the frontend:
 * red rgb(239,68,68), gray rgb(75,85,99), green rgb(34,197,94).
 */
const RED = { r: 239, g: 68, b: 68 };
const GRAY = { r: 75, g: 85, b: 99 };
const GREEN = { r: 34, g: 197, b: 94 };

function expectedColor(pnl: number) {
  const t = Math.min(Math.abs(pnl), 5) / 5;
  const end = pnl >= 0 ? GREEN : RED;
  const mix = (a: number, b: number) => a + (b - a) * t;
  return { r: mix(GRAY.r, end.r), g: mix(GRAY.g, end.g), b: mix(GRAY.b, end.b) };
}

function checkScale(pnl: number, css: string, label: string) {
  const c = parseColor(css);
  expect(c, `${label}: parseable fill colour (got "${css}")`).not.toBeNull();
  const e = expectedColor(pnl);
  const msg = `${label}: pnl ${pnl}% expected ~rgb(${e.r.toFixed(0)}, ${e.g.toFixed(0)}, ${e.b.toFixed(0)}), got ${css}`;
  expect(Math.abs(c!.r - e.r), msg).toBeLessThanOrEqual(3);
  expect(Math.abs(c!.g - e.g), msg).toBeLessThanOrEqual(3);
  expect(Math.abs(c!.b - e.b), msg).toBeLessThanOrEqual(3);
}

test.describe('portfolio visualisation', () => {
  test.beforeEach(async ({ request }) => {
    for (const t of HELD) await ensureHolding(request, t, 1);
  });

  test('heatmap shows one cell per position, coloured by the P&L scale', async ({ page, request }) => {
    await openApp(page);
    await expect(tid(page, 'heatmap')).toBeVisible();

    const portfolio = await apiPortfolio(request);
    expect(portfolio.positions.length).toBeGreaterThanOrEqual(HELD.length);
    await expect(page.locator('[data-testid^="heatmap-cell-"]')).toHaveCount(portfolio.positions.length);

    for (const { ticker } of portfolio.positions) {
      const cell = tid(page, `heatmap-cell-${ticker}`);
      await expect(cell).toBeVisible();
      await expect(cell).toHaveAttribute('data-pnl-percent', /^-?\d+(\.\d+)?(e-?\d+)?$/);

      const { pnl, color } = await readHeatmapCell(cell);
      expect(Number.isFinite(pnl), `${ticker} data-pnl-percent`).toBe(true);
      // The cell's P&L should match the backend within live-price drift.
      const apiPnl = portfolio.positions.find((p) => p.ticker === ticker)!.unrealized_pnl_percent;
      expect(Math.abs(pnl - apiPnl), `${ticker} pnl ${pnl} vs api ${apiPnl}`).toBeLessThan(5);
      checkScale(pnl, color, ticker);
    }
  });

  test('heatmap colours are consistent across ticks (sampled over time)', async ({ page }) => {
    await openApp(page);
    const cell = tid(page, `heatmap-cell-${HELD[0]}`);
    await expect(cell).toBeVisible();
    // Sample a few times so a non-zero P&L (if the price drifts) is also checked.
    for (let i = 0; i < 5; i++) {
      const { pnl, color } = await readHeatmapCell(cell);
      checkScale(pnl, color, `${HELD[0]} sample ${i}`);
      await page.waitForTimeout(1000);
    }
  });

  test('P&L chart has data points', async ({ page }) => {
    await openApp(page);
    const chart = tid(page, 'pnl-chart');
    await expect(chart).toBeVisible();
    // Startup snapshot + at least one post-trade snapshot exist by now.
    await expect
      .poll(async () => Number(await chart.getAttribute('data-points')))
      .toBeGreaterThanOrEqual(2);
  });

  test('positions table lists every position', async ({ page, request }) => {
    await openApp(page);
    await expect(tid(page, 'positions-table')).toBeVisible();
    const portfolio = await apiPortfolio(request);
    for (const { ticker } of portfolio.positions) {
      await expect(tid(page, `position-row-${ticker}`)).toBeVisible();
    }
  });
});
