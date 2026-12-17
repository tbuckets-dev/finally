import { expect, type APIRequestContext, type Locator, type Page } from '@playwright/test';

export const DEFAULT_TICKERS = ['AAPL', 'GOOGL', 'MSFT', 'AMZN', 'TSLA', 'NVDA', 'META', 'JPM', 'V', 'NFLX'];

/** Placeholder shown before the first price arrives (PLAN §10, contract). */
export const PLACEHOLDER = '—';

/** When set, tests that need a pristine DB (01-fresh-start) relax absolute-state checks. */
export const ALLOW_DIRTY_DB = !!process.env.E2E_ALLOW_DIRTY_DB;

// ---------------------------------------------------------------- parsing

/** "$10,000.00" / "-$12.40" / "1,234.5" → number. Returns NaN if there are no digits. */
export function parseNumber(text: string | null | undefined): number {
  if (!text) return NaN;
  const negative = /-|−|\(/.test(text);
  const cleaned = text.replace(/[^0-9.]/g, '');
  if (!/\d/.test(cleaned)) return NaN;
  const n = parseFloat(cleaned);
  return negative ? -n : n;
}

export async function readMoney(locator: Locator): Promise<number> {
  return parseNumber(await locator.textContent());
}

// ---------------------------------------------------------------- page

export const tid = (page: Page, id: string) => page.getByTestId(id);

/** Open the app and wait until the SSE stream is connected and the portfolio has loaded. */
export async function openApp(page: Page): Promise<void> {
  await page.goto('/');
  await expect(tid(page, 'connection-status')).toHaveAttribute('data-status', 'connected', { timeout: 20_000 });
  await expect(tid(page, 'header-cash')).toHaveText(/\$\s?[\d,]+\.\d{2}/, { timeout: 15_000 });
}

/** Wait for a watchlist price cell to show a real number, return it. */
export async function waitForPrice(page: Page, ticker: string): Promise<number> {
  const cell = tid(page, `price-${ticker}`);
  await expect(cell).toHaveText(/\d/, { timeout: 15_000 });
  return parseNumber(await cell.textContent());
}

export async function headerCash(page: Page): Promise<number> {
  return readMoney(tid(page, 'header-cash'));
}

/** All watchlist rows, via the data-testid prefix. */
export const watchlistRows = (page: Page) => page.locator('[data-testid^="watchlist-row-"]');

export const chatMessages = (page: Page, role?: 'user' | 'assistant') =>
  page.locator(role ? `[data-testid="chat-message"][data-role="${role}"]` : '[data-testid="chat-message"]');

export const chatActions = (page: Page, kind?: 'trade' | 'watchlist') =>
  page.locator(kind ? `[data-testid="chat-action"][data-kind="${kind}"]` : '[data-testid="chat-action"]');

/**
 * Send a chat message through the UI and wait for the assistant reply to render.
 * Returns the new assistant message locator.
 */
export async function sendChat(page: Page, text: string): Promise<Locator> {
  const assistant = chatMessages(page, 'assistant');
  const before = await assistant.count();
  await tid(page, 'chat-input').fill(text);
  const response = page.waitForResponse(
    (r) => r.url().endsWith('/api/chat') && r.request().method() === 'POST',
    { timeout: 40_000 },
  );
  await tid(page, 'chat-send').click();
  expect((await response).status()).toBe(200);
  await expect(assistant).toHaveCount(before + 1, { timeout: 15_000 });
  await expect(tid(page, 'chat-loading')).toHaveCount(0);
  return assistant.nth(before);
}

/** Submit a trade through the trade bar and wait for the API response. */
export async function tradeViaUi(page: Page, ticker: string, side: 'buy' | 'sell', quantity: number | string) {
  await tid(page, 'trade-ticker').fill(ticker);
  await tid(page, 'trade-quantity').fill(String(quantity));
  const response = page.waitForResponse(
    (r) => r.url().endsWith('/api/portfolio/trade') && r.request().method() === 'POST',
  );
  await tid(page, side === 'buy' ? 'trade-buy' : 'trade-sell').click();
  return response;
}

// ---------------------------------------------------------------- API (setup / verification)

export interface Position {
  ticker: string;
  quantity: number;
  avg_cost: number;
  current_price: number;
  market_value: number;
  unrealized_pnl: number;
  unrealized_pnl_percent: number;
  weight_percent: number;
}
export interface Portfolio {
  cash_balance: number;
  total_value: number;
  positions_value: number;
  unrealized_pnl: number;
  unrealized_pnl_percent: number;
  positions: Position[];
}

export async function apiPortfolio(request: APIRequestContext): Promise<Portfolio> {
  const res = await request.get('/api/portfolio');
  expect(res.status(), 'GET /api/portfolio').toBe(200);
  return res.json();
}

export async function apiQty(request: APIRequestContext, ticker: string): Promise<number> {
  const p = await apiPortfolio(request);
  return p.positions.find((x) => x.ticker === ticker)?.quantity ?? 0;
}

export async function apiTrade(request: APIRequestContext, ticker: string, side: 'buy' | 'sell', quantity: number) {
  // A newly tracked ticker may need a moment for its first price; retry briefly on 400 "not yet available".
  for (let i = 0; i < 10; i++) {
    const res = await request.post('/api/portfolio/trade', { data: { ticker, side, quantity } });
    if (res.status() === 200) return res.json();
    const body = await res.text();
    if (!/not yet available/i.test(body)) throw new Error(`trade ${side} ${quantity} ${ticker} failed: ${res.status()} ${body}`);
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error(`trade ${side} ${quantity} ${ticker}: price never became available`);
}

/** Make sure we hold at least `min` shares of `ticker` (buys the shortfall). */
export async function ensureHolding(request: APIRequestContext, ticker: string, min: number) {
  const qty = await apiQty(request, ticker);
  if (qty < min) await apiTrade(request, ticker, 'buy', +(min - qty).toFixed(4));
}

/** Sell any open position in `ticker`. */
export async function ensureFlat(request: APIRequestContext, ticker: string) {
  const qty = await apiQty(request, ticker);
  if (qty > 0) await apiTrade(request, ticker, 'sell', qty);
}

export async function apiWatchlist(request: APIRequestContext): Promise<string[]> {
  const res = await request.get('/api/watchlist');
  expect(res.status(), 'GET /api/watchlist').toBe(200);
  return (await res.json()).tickers;
}

export async function ensureNotWatched(request: APIRequestContext, ticker: string) {
  if ((await apiWatchlist(request)).includes(ticker)) {
    const res = await request.delete(`/api/watchlist/${ticker}`);
    expect(res.status()).toBe(204);
  }
}

export async function ensureWatched(request: APIRequestContext, ticker: string) {
  const res = await request.post('/api/watchlist', { data: { ticker } });
  expect([200, 201]).toContain(res.status());
}

// ---------------------------------------------------------------- colours

export type RGB = { r: number; g: number; b: number };

export function parseColor(css: string): RGB | null {
  const m = css.match(/rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)/i);
  if (m) return { r: +m[1], g: +m[2], b: +m[3] };
  const hex = css.trim().match(/^#([0-9a-f]{6})$/i);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
  }
  return null;
}

/**
 * Read a heatmap cell's P&L attribute and its rendered fill colour in one
 * snapshot (the frontend recomputes both on every price tick).
 * Handles an SVG shape (fill), an SVG group containing a shape, or an HTML box (background).
 */
export async function readHeatmapCell(cell: Locator): Promise<{ pnl: number; color: string }> {
  return cell.evaluate((el) => {
    const pnl = parseFloat(el.getAttribute('data-pnl-percent') ?? 'NaN');
    const isShape = (e: Element) => ['rect', 'path', 'polygon'].includes(e.tagName.toLowerCase());
    let color = '';
    const target = isShape(el) ? el : el.querySelector('rect, path, polygon');
    if (target) {
      const fill = getComputedStyle(target).fill;
      if (fill && fill !== 'none' && !fill.startsWith('url')) color = fill;
    }
    if (!color) {
      // HTML box: the cell itself or its first descendant with a non-transparent background.
      const candidates = [el, ...Array.from(el.querySelectorAll('*'))];
      for (const c of candidates) {
        const bg = getComputedStyle(c).backgroundColor;
        if (bg && bg !== 'transparent' && !/rgba\(.*,\s*0\)$/.test(bg)) {
          color = bg;
          break;
        }
      }
    }
    return { pnl, color };
  });
}
