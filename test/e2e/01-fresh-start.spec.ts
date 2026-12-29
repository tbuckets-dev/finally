import { expect, test } from '@playwright/test';
import {
  ALLOW_DIRTY_DB,
  DEFAULT_TICKERS,
  PLACEHOLDER,
  apiWatchlist,
  headerCash,
  openApp,
  readMoney,
  tid,
  waitForPrice,
  watchlistRows,
} from './helpers';

// Runs first (file order). Expects a freshly seeded DB unless E2E_ALLOW_DIRTY_DB is set.

test.describe('fresh start', () => {
  test('shows the default watchlist, $10,000 cash and a connected stream', async ({ page, request }) => {
    await openApp(page);

    for (const t of DEFAULT_TICKERS) {
      await expect(tid(page, `watchlist-row-${t}`), `watchlist row ${t}`).toBeVisible();
    }

    if (!ALLOW_DIRTY_DB) {
      await expect(watchlistRows(page)).toHaveCount(10);
      await expect(tid(page, 'header-cash')).toHaveText('$10,000.00');
      // Total value equals cash when there are no positions.
      expect(await readMoney(tid(page, 'header-total-value'))).toBeCloseTo(10000, 2);
      await expect(page.locator('[data-testid^="position-row-"]')).toHaveCount(0);
    } else {
      expect(await headerCash(page)).toBeGreaterThanOrEqual(0);
    }

    await expect(tid(page, 'connection-status')).toHaveAttribute('data-status', 'connected');

    // The main chart defaults to the first watchlist ticker.
    const first = (await apiWatchlist(request))[0];
    await expect(tid(page, 'main-chart')).toHaveAttribute('data-ticker', first);
  });

  test('prices stream in and keep changing', async ({ page }) => {
    await openApp(page);

    // Every default ticker gets a price (placeholder replaced) shortly after load.
    for (const t of DEFAULT_TICKERS) {
      const price = await waitForPrice(page, t);
      expect(price, `price for ${t}`).toBeGreaterThan(0);
      await expect(tid(page, `price-${t}`)).not.toHaveText(PLACEHOLDER);
      await expect(tid(page, `change-${t}`)).toHaveText(/\d/);
    }

    // Prices keep moving: at least one ticker's displayed price changes.
    const snapshot = async () =>
      Promise.all(DEFAULT_TICKERS.map(async (t) => (await tid(page, `price-${t}`).textContent())?.trim()));
    const initial = await snapshot();
    await expect
      .poll(async () => (await snapshot()).some((text, i) => text !== initial[i]), {
        message: 'some watchlist price should change within 15s',
        timeout: 15_000,
        intervals: [500],
      })
      .toBe(true);

    // Sparklines are SVGs that fill in from the stream.
    const spark = tid(page, 'sparkline-AAPL');
    await expect(spark).toBeVisible();
    expect(await spark.evaluate((el) => el.tagName.toLowerCase())).toBe('svg');
  });

  test('clicking a watchlist row selects it in the main chart', async ({ page }) => {
    await openApp(page);
    await tid(page, 'watchlist-row-MSFT').click();
    await expect(tid(page, 'main-chart')).toHaveAttribute('data-ticker', 'MSFT');
    await tid(page, 'watchlist-row-TSLA').click();
    await expect(tid(page, 'main-chart')).toHaveAttribute('data-ticker', 'TSLA');
  });
});
