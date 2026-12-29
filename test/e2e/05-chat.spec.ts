import { expect, test } from '@playwright/test';
import {
  apiQty,
  apiWatchlist,
  chatActions,
  chatMessages,
  ensureFlat,
  ensureHolding,
  ensureNotWatched,
  openApp,
  parseNumber,
  sendChat,
  tid,
  waitForPrice,
} from './helpers';

// Requires the backend to run with LLM_MOCK=true (PLAN §9 mock rules).
// Mock trades always use AAPL; mock watchlist changes always use PYPL.

test.describe('AI chat (mocked LLM)', () => {
  test('"buy" executes a trade shown inline and the AAPL position appears', async ({ page, request }) => {
    await openApp(page);
    await expect(tid(page, 'chat-panel')).toBeVisible();
    await waitForPrice(page, 'AAPL');
    const qtyBefore = await apiQty(request, 'AAPL');

    const reply = await sendChat(page, 'Please buy some Apple');
    await expect(reply).toContainText('Buying 1 share of AAPL.');

    const action = chatActions(page, 'trade').last();
    await expect(action).toBeVisible();
    await expect(action).toHaveAttribute('data-status', 'ok');
    await expect(action).toContainText('AAPL');

    await expect(tid(page, 'position-row-AAPL')).toBeVisible();
    await expect
      .poll(async () => parseNumber(await tid(page, 'position-qty-AAPL').textContent()))
      .toBeCloseTo(qtyBefore + 1, 4);
    expect(await apiQty(request, 'AAPL')).toBeCloseTo(qtyBefore + 1, 4);
  });

  test('"sell" executes a sell shown inline', async ({ page, request }) => {
    await ensureHolding(request, 'AAPL', 1);
    const qtyBefore = await apiQty(request, 'AAPL');
    await openApp(page);

    const reply = await sendChat(page, 'sell one please');
    await expect(reply).toContainText('Selling 1 share of AAPL.');
    const action = chatActions(page, 'trade').last();
    await expect(action).toHaveAttribute('data-status', 'ok');
    expect(await apiQty(request, 'AAPL')).toBeCloseTo(qtyBefore - 1, 4);
  });

  test('a failed action is shown distinctly with its error', async ({ page, request }) => {
    await ensureFlat(request, 'AAPL');
    await openApp(page);

    const reply = await sendChat(page, 'sell');
    // The message is written before execution and may claim success; the action must say failed.
    await expect(reply).toContainText('Selling 1 share of AAPL.');
    const action = chatActions(page, 'trade').last();
    await expect(action).toHaveAttribute('data-status', 'failed');
    await expect(action).toContainText(/insufficient shares/i);
    expect(await apiQty(request, 'AAPL')).toBe(0);
  });

  test('"add" / "remove" change the watchlist via chat', async ({ page, request }) => {
    await ensureNotWatched(request, 'PYPL');
    await ensureFlat(request, 'PYPL');
    await openApp(page);

    const added = await sendChat(page, 'add paypal');
    await expect(added).toContainText('Adding PYPL to your watchlist.');
    const addAction = chatActions(page, 'watchlist').last();
    await expect(addAction).toHaveAttribute('data-status', 'ok');
    await expect(addAction).toContainText('PYPL');
    await expect(tid(page, 'watchlist-row-PYPL')).toBeVisible();
    expect(await apiWatchlist(request)).toContain('PYPL');

    const removed = await sendChat(page, 'remove paypal');
    await expect(removed).toContainText('Removing PYPL from your watchlist.');
    await expect(chatActions(page, 'watchlist').last()).toHaveAttribute('data-status', 'ok');
    await expect(tid(page, 'watchlist-row-PYPL')).toHaveCount(0);
    expect(await apiWatchlist(request)).not.toContain('PYPL');
  });

  test('a message with no action gets the default mock reply and no actions', async ({ page }) => {
    await openApp(page);
    const actionsBefore = await chatActions(page).count();
    const reply = await sendChat(page, 'How is my portfolio doing?');
    await expect(reply).toContainText('This is a mock response from FinAlly.');
    await expect(chatActions(page)).toHaveCount(actionsBefore);
  });

  test('chat history persists across a page reload', async ({ page }) => {
    await openApp(page);
    const token = `history token ${Date.now()}`; // avoids the mock keywords buy/sell/add/remove
    await sendChat(page, token);

    await page.reload();
    await expect(tid(page, 'chat-panel')).toBeVisible();
    const userMsg = chatMessages(page, 'user').filter({ hasText: token });
    await expect(userMsg).toHaveCount(1, { timeout: 15_000 });

    // The assistant reply follows it and earlier action results are re-rendered from history.
    const all = chatMessages(page);
    const texts = await all.allTextContents();
    const roles = await all.evaluateAll((els) => els.map((e) => e.getAttribute('data-role')));
    const idx = texts.findIndex((t) => t.includes(token));
    expect(idx).toBeGreaterThanOrEqual(0);
    expect(roles[idx]).toBe('user');
    expect(roles[idx + 1]).toBe('assistant');
    expect(texts[idx + 1]).toContain('This is a mock response from FinAlly.');
    await expect(chatActions(page).first()).toBeVisible();
  });
});
