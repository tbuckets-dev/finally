import { expect, test } from '@playwright/test';
import { apiWatchlist, ensureFlat, ensureNotWatched, openApp, tid, waitForPrice } from './helpers';

// A ticker outside the default list and not used by any other spec.
const TICKER = 'IBM';

test.describe('watchlist', () => {
  test.beforeEach(async ({ request }) => {
    await ensureNotWatched(request, TICKER);
    await ensureFlat(request, TICKER);
  });

  test('add a ticker, see it price, then remove it', async ({ page, request }) => {
    await openApp(page);
    await expect(tid(page, `watchlist-row-${TICKER}`)).toHaveCount(0);

    // Add (lowercase + whitespace: the backend trims and uppercases).
    await tid(page, 'watchlist-add-input').fill(` ${TICKER.toLowerCase()} `);
    await tid(page, 'watchlist-add-button').click();

    await expect(tid(page, `watchlist-row-${TICKER}`)).toBeVisible();
    expect(await waitForPrice(page, TICKER)).toBeGreaterThan(0);
    expect(await apiWatchlist(request)).toContain(TICKER);

    // Survives a reload (persisted server-side).
    await page.reload();
    await expect(tid(page, `watchlist-row-${TICKER}`)).toBeVisible();

    // Remove.
    await tid(page, `watchlist-remove-${TICKER}`).click();
    await expect(tid(page, `watchlist-row-${TICKER}`)).toHaveCount(0);
    expect(await apiWatchlist(request)).not.toContain(TICKER);
  });

  test('rejects an invalid ticker with an inline error', async ({ page, request }) => {
    await openApp(page);
    const before = await apiWatchlist(request);

    await tid(page, 'watchlist-add-input').fill('BAD123');
    await tid(page, 'watchlist-add-button').click();

    await expect(tid(page, 'watchlist-error')).toBeVisible();
    await expect(tid(page, 'watchlist-error')).not.toBeEmpty();
    expect(await apiWatchlist(request)).toEqual(before);
  });
});
