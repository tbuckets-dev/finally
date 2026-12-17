import { expect, test } from '@playwright/test';
import { DEFAULT_TICKERS, openApp, tid } from './helpers';

const STREAM = '**/api/stream/prices';

test.describe('SSE resilience', () => {
  test('connection drops, status leaves green, then reconnects and prices resume', async ({ page, context }) => {
    // While `down` is true every (re)connection attempt to the stream fails with a network error,
    // which keeps EventSource in CONNECTING and retrying (it does not give up on network errors).
    let down = false;
    let attemptsWhileDown = 0;
    await page.route(STREAM, async (route) => {
      if (down) {
        attemptsWhileDown++;
        await route.abort('internetdisconnected');
      } else {
        await route.continue();
      }
    });

    // Track the page's EventSources so the test can kill the live connection.
    // (Chromium's offline emulation does not tear down an in-flight SSE response.)
    await page.addInitScript(() => {
      const Native = window.EventSource;
      const live: EventSource[] = [];
      class Tracked extends Native {
        constructor(url: string | URL, init?: EventSourceInit) {
          super(url, init);
          live.push(this);
        }
      }
      (window as any).EventSource = Tracked;
      (window as any).__dropSSE = () => {
        for (const es of live.splice(0)) {
          es.close(); // readyState → CLOSED, like a fatal stream error
          es.dispatchEvent(new Event('error'));
        }
      };
    });

    await openApp(page);
    const status = tid(page, 'connection-status');
    await expect(status).toHaveAttribute('data-status', 'connected');

    // Drop the live connection and make every reconnect attempt fail while "down".
    down = true;
    await context.setOffline(true);
    await page.evaluate(() => (window as any).__dropSSE());

    await expect(status).not.toHaveAttribute('data-status', 'connected', { timeout: 15_000 });
    await expect(status).toHaveAttribute('data-status', /^(reconnecting|disconnected)$/);
    // Stay down long enough for the app's reconnect logic to try (and fail) at least once.
    await expect.poll(() => attemptsWhileDown, { timeout: 15_000 }).toBeGreaterThan(0);
    await expect(status).not.toHaveAttribute('data-status', 'connected');

    // Restore the network.
    await context.setOffline(false);
    down = false;

    await expect(status).toHaveAttribute('data-status', 'connected', { timeout: 20_000 });
    test.info().annotations.push({ type: 'reconnect attempts while down', description: String(attemptsWhileDown) });

    // Prices flow again after reconnecting.
    const snapshot = async () =>
      Promise.all(DEFAULT_TICKERS.map(async (t) => (await tid(page, `price-${t}`).textContent())?.trim()));
    const after = await snapshot();
    await expect
      .poll(async () => (await snapshot()).some((text, i) => text !== after[i]), {
        message: 'prices should resume changing after reconnect',
        timeout: 15_000,
        intervals: [500],
      })
      .toBe(true);
  });

  test('shows reconnecting while the server refuses the stream, then recovers', async ({ page }) => {
    // Variant without offline emulation: the stream ends immediately (server closes it),
    // so the EventSource errors and retries after the server's `retry: 1000`.
    let mode: 'live' | 'short' = 'live';
    await page.route(STREAM, async (route) => {
      if (mode === 'short') {
        await route.fulfill({
          status: 200,
          headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' },
          body: 'retry: 1000\n\n',
        });
      } else {
        await route.continue();
      }
    });

    // Start in "short" mode so the very first connection ends at once.
    mode = 'short';
    await page.goto('/');
    const status = tid(page, 'connection-status');
    await expect(status).toHaveAttribute('data-status', /^(reconnecting|disconnected)$/, { timeout: 15_000 });

    mode = 'live';
    await expect(status).toHaveAttribute('data-status', 'connected', { timeout: 20_000 });
    await expect(tid(page, 'price-AAPL')).toHaveText(/\d/, { timeout: 15_000 });
  });
});
