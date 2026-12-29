import { expect, test } from '@playwright/test';
import {
  apiPortfolio,
  apiQty,
  ensureFlat,
  ensureHolding,
  headerCash,
  openApp,
  parseNumber,
  tid,
  tradeViaUi,
  waitForPrice,
} from './helpers';

// Tickers reserved for this spec so other specs don't disturb the deltas.
const BUY_SELL = 'MSFT';
const TO_ZERO = 'JPM';

test.describe('trading', () => {
  test('buy shares: cash decreases and the position appears', async ({ page, request }) => {
    await openApp(page);
    await waitForPrice(page, BUY_SELL);

    const before = await apiPortfolio(request);
    const qtyBefore = before.positions.find((p) => p.ticker === BUY_SELL)?.quantity ?? 0;
    await expect.poll(() => headerCash(page)).toBeCloseTo(before.cash_balance, 2);
    const pnlPointsBefore = Number(await tid(page, 'pnl-chart').getAttribute('data-points'));

    const res = await tradeViaUi(page, BUY_SELL, 'buy', 2);
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.trade).toMatchObject({ ticker: BUY_SELL, side: 'buy', quantity: 2 });
    const fill: number = body.trade.price;
    expect(fill).toBeGreaterThan(0);
    expect(body.cash_balance).toBeCloseTo(before.cash_balance - 2 * fill, 1);

    // Header cash reflects the new balance.
    await expect.poll(() => headerCash(page)).toBeCloseTo(body.cash_balance, 2);
    expect(await headerCash(page)).toBeLessThan(before.cash_balance);

    // Position row shows the new quantity.
    await expect(tid(page, `position-row-${BUY_SELL}`)).toBeVisible();
    await expect
      .poll(async () => parseNumber(await tid(page, `position-qty-${BUY_SELL}`).textContent()))
      .toBeCloseTo(qtyBefore + 2, 4);

    // The trade recorded a snapshot; the P&L chart is refetched and grows.
    await expect
      .poll(async () => Number(await tid(page, 'pnl-chart').getAttribute('data-points')))
      .toBeGreaterThan(pnlPointsBefore);
  });

  test('sell shares: cash increases and the position shrinks', async ({ page, request }) => {
    await ensureHolding(request, BUY_SELL, 2);
    await openApp(page);
    await waitForPrice(page, BUY_SELL);

    const before = await apiPortfolio(request);
    const qtyBefore = before.positions.find((p) => p.ticker === BUY_SELL)!.quantity;
    await expect
      .poll(async () => parseNumber(await tid(page, `position-qty-${BUY_SELL}`).textContent()))
      .toBeCloseTo(qtyBefore, 4);

    const res = await tradeViaUi(page, BUY_SELL, 'sell', 1);
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.cash_balance).toBeGreaterThan(before.cash_balance);

    await expect.poll(() => headerCash(page)).toBeCloseTo(body.cash_balance, 2);
    await expect
      .poll(async () => parseNumber(await tid(page, `position-qty-${BUY_SELL}`).textContent()))
      .toBeCloseTo(qtyBefore - 1, 4);
  });

  test('selling the whole position removes the row', async ({ page, request }) => {
    await ensureFlat(request, TO_ZERO);
    await ensureHolding(request, TO_ZERO, 1.5);
    await openApp(page);
    await expect(tid(page, `position-row-${TO_ZERO}`)).toBeVisible();

    const res = await tradeViaUi(page, TO_ZERO, 'sell', 1.5);
    expect(res.status()).toBe(200);

    await expect(tid(page, `position-row-${TO_ZERO}`)).toHaveCount(0);
    expect(await apiQty(request, TO_ZERO)).toBe(0);
  });

  test('insufficient cash shows the API error inline and changes nothing', async ({ page, request }) => {
    await openApp(page);
    await waitForPrice(page, BUY_SELL);
    const before = await apiPortfolio(request);

    const res = await tradeViaUi(page, BUY_SELL, 'buy', 1_000_000);
    expect(res.status()).toBe(400);
    await expect(tid(page, 'trade-error')).toBeVisible();
    await expect(tid(page, 'trade-error')).toContainText(/insufficient cash/i);

    const after = await apiPortfolio(request);
    expect(after.cash_balance).toBeCloseTo(before.cash_balance, 2);
  });

  test('selling more than held shows an inline error', async ({ page, request }) => {
    await ensureFlat(request, TO_ZERO);
    await openApp(page);

    const res = await tradeViaUi(page, TO_ZERO, 'sell', 1);
    expect(res.status()).toBe(400);
    await expect(tid(page, 'trade-error')).toContainText(/insufficient shares/i);
  });
});
