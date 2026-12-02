import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  const response = await request.get('http://127.0.0.1:8100/api/v1/demo/overview?scenario=normal');
  expect(response.ok(), 'Start the backend with WATTWISE_ENABLE_DEMO_API=true on port8100').toBeTruthy();
});

test('five live scenarios, matching devices, error retry and recovery', async ({ page }, testInfo) => {
  const replies: { path: string; scenario: string; status: number }[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('response', response => {
    const url = new URL(response.url());
    if (url.pathname.startsWith('/api/v1/demo/')) replies.push({ path: url.pathname, scenario: url.searchParams.get('scenario')!, status: response.status() });
  });
  await page.goto('/dev/mock-api-check');
  await expect(page.getByTestId('data-mode')).toContainText('api');
  const scenario = page.getByRole('combobox', { name: 'Scenario', exact: true });
  for (const name of ['normal', 'empty', 'partial-data', 'device-disconnected'] as const) {
    await scenario.selectOption(name);
    await expect(page.getByTestId('mock-result')).toContainText(`Scenario: ${name}`);
    await expect(page.getByTestId('matching-devices')).toContainText('match');
    await expect(page.getByTestId('mock-result')).toContainText('Sample data');
    if (name === 'empty') {
      await expect(page.getByTestId('selected-energy')).toHaveText('—');
      await expect(page.getByTestId('mock-result')).toContainText('no_readings');
    } else await expect(page.getByTestId('selected-energy')).toHaveText('70,00 kWh');
    if (name === 'partial-data') {
      await expect(page.getByTestId('today-energy')).toHaveText('6,40 kWh');
      await expect(page.getByTestId('today-coverage')).toHaveText('partial');
      await expect(page.getByTestId('mock-result')).toContainText('two hours of household energy are genuinely missing');
    }
    if (name === 'device-disconnected') {
      await expect(page.getByTestId('appliance-plug-fridge')).toHaveText('—');
      await expect(page.getByTestId('other-energy')).toHaveText('—');
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
  await scenario.selectOption('error');
  await expect(page.getByRole('alert')).toContainText('HTTP 503');
  await expect(page.getByRole('alert')).toContainText('service_unavailable');
  await expect(page.getByRole('alert')).toContainText('Request ID:');
  await page.getByRole('button', { name: 'Retry selected scenario' }).click();
  await expect(page.getByRole('alert')).toContainText('HTTP 503');
  await scenario.selectOption('normal');
  await expect(page.getByTestId('selected-energy')).toHaveText('70,00 kWh');
  await page.screenshot({ path: testInfo.outputPath('normal.png'), fullPage: true });
  for (const name of ['normal', 'empty', 'partial-data', 'device-disconnected', 'error']) {
    for (const path of ['/api/v1/demo/overview', '/api/v1/demo/devices']) {
      expect(replies.some(r => r.path === path && r.scenario === name && r.status === (name === 'error' ? 503 : 200)), `${name} ${path} must reach real HTTP`).toBeTruthy();
    }
  }
  expect(errors).toEqual([]);
});

test('week/day switching keeps trend, total and breakdown on the same period', async ({ page }) => {
  await page.goto('/dev/mock-api-check');
  await expect(page.getByTestId('selected-energy')).toHaveText('70,00 kWh');
  await expect(page.getByTestId('appliance-plug-ac')).toHaveText('24,00 kWh');
  await expect(page.getByTestId('other-energy')).toHaveText('26,00 kWh');
  await expect(page.getByTestId('trend-buckets').locator('li')).toHaveCount(7);
  await page.getByRole('combobox', { name: 'Selected period', exact: true }).selectOption('day');
  await expect(page.getByTestId('selected-energy')).toHaveText('12,00 kWh');
  await expect(page.getByTestId('appliance-plug-ac')).toHaveText('4,00 kWh');
  await expect(page.getByTestId('other-energy')).toHaveText('5,00 kWh');
  await expect(page.getByTestId('today-energy')).toHaveText('8,40 kWh');
  await expect(page.getByTestId('trend-buckets').locator('li')).toHaveCount(1);
  await expect(page.getByTestId('selected-period')).toContainText('2026-10-27T00:00:00+03:00');
  await page.getByRole('combobox', { name: 'Selected period', exact: true }).selectOption('week');
  await expect(page.getByTestId('selected-energy')).toHaveText('70,00 kWh');
});

test('delayed previous selection cannot replace the new response', async ({ page }) => {
  let sawDelayedRequest = false;
  await page.route('**/api/v1/demo/overview?*', async route => {
    const url = new URL(route.request().url());
    if (!url.searchParams.has('start')) {
      sawDelayedRequest = true;
      url.searchParams.set('delay_ms', '1000');
    }
    try { const response = await route.fetch({ url: url.toString() }); await route.fulfill({ response }); }
    catch { /* An aborted superseded browser request is expected. */ }
  });
  await page.goto('/dev/mock-api-check');
  await expect(page.getByRole('status')).toContainText('Loading selected');
  await expect.poll(() => sawDelayedRequest).toBeTruthy();
  await page.getByRole('combobox', { name: 'Selected period', exact: true }).selectOption('day');
  await expect(page.getByTestId('selected-energy')).toHaveText('12,00 kWh');
  await page.waitForTimeout(1200);
  await expect(page.getByTestId('selected-energy')).toHaveText('12,00 kWh');
});

test('a superseded delayed error cannot replace a later successful scenario', async ({ page }) => {
  const delayedErrorPaths = new Set<string>();
  await page.route('**/api/v1/demo/*?*', async route => {
    const url = new URL(route.request().url());
    if (url.searchParams.get('scenario') === 'error') {
      delayedErrorPaths.add(url.pathname);
      url.searchParams.set('delay_ms', '1000');
    }
    try { const response = await route.fetch({ url: url.toString() }); await route.fulfill({ response }); }
    catch { /* The old scenario is aborted when the user switches. */ }
  });
  await page.goto('/dev/mock-api-check');
  await expect(page.getByTestId('selected-energy')).toHaveText('70,00 kWh');
  await page.getByRole('combobox', { name: 'Scenario', exact: true }).selectOption('error');
  await expect.poll(() => delayedErrorPaths.size).toBe(2);
  await expect(page.getByRole('status')).toContainText('Loading selected');
  await page.getByRole('combobox', { name: 'Scenario', exact: true }).selectOption('normal');
  await expect(page.getByTestId('selected-energy')).toHaveText('70,00 kWh');
  await page.waitForTimeout(1200);
  await expect(page.getByTestId('selected-energy')).toHaveText('70,00 kWh');
  await expect(page.getByRole('alert')).toHaveCount(0);
});
