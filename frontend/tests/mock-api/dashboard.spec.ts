import { expect, test } from '@playwright/test';

// The connected dashboard (#6/#22) against the running mock API.
test.beforeEach(async ({ request }) => {
  const response = await request.get('http://127.0.0.1:8100/api/v1/demo/overview?scenario=normal');
  expect(response.ok(), 'Start the backend with WATTWISE_ENABLE_DEMO_API=true on port 8100').toBeTruthy();
});

test('week and day selections update the dashboard from one response', async ({ page }) => {
  await page.goto('/dashboard');
  await expect(page.getByTestId('data-mode')).toContainText('backend API');
  await expect(page.getByTestId('selected-total')).toHaveText('70,00 kWh · 7 days');
  await expect(page.getByTestId('household-total')).toContainText('70,00');
  await expect(page.getByTestId('other-energy')).toHaveText('26,00 kWh');
  await page.getByRole('button', { name: 'Day', exact: true }).click();
  await expect(page.getByTestId('selected-total')).toHaveText('12,00 kWh · 1 day');
  await expect(page.getByTestId('appliance-plug-ac')).toHaveText('4,00 kWh');
  await expect(page.getByTestId('other-energy')).toHaveText('5,00 kWh');
  await expect(page.getByTestId('today-energy')).toContainText('8,40');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
});

test('partial, disconnected, empty and error scenarios', async ({ page }) => {
  await page.goto('/dashboard');
  const scenario = page.getByLabel('Sample scenario');
  await scenario.selectOption('partial-data');
  await expect(page.getByTestId('partial-notice')).toContainText('two hours of household energy are genuinely missing');
  await expect(page.getByTestId('forecast')).toHaveText('—');
  await scenario.selectOption('device-disconnected');
  await expect(page.getByTestId('device-notice')).toContainText('Fridge');
  await expect(page.getByTestId('appliance-plug-fridge')).toHaveText('Unavailable');
  await expect(page.getByTestId('other-energy')).toHaveText('Unavailable');
  await expect(page.getByTestId('household-total')).toContainText('70,00');
  await scenario.selectOption('empty');
  await expect(page.getByText('No household readings yet')).toBeVisible();
  await scenario.selectOption('error');
  await expect(page.getByRole('alert')).toContainText('HTTP 503');
  const retry = page.waitForResponse(r => r.url().includes('scenario=error'));
  await page.getByRole('button', { name: /Try again/ }).click();
  await retry;
  await scenario.selectOption('normal');
  await expect(page.getByTestId('selected-total')).toHaveText('70,00 kWh · 7 days');
});

test('loading state and a slow superseded request', async ({ page }) => {
  await page.goto('/dashboard');
  await expect(page.getByTestId('dashboard-loaded')).toBeVisible();
  await page.route('**/api/v1/demo/overview**', async route => {
    const day = route.request().url().includes('resolution=day');
    await new Promise(resolve => setTimeout(resolve, day ? 300 : 1500));
    await route.continue().catch(() => {});
  });
  await page.getByRole('button', { name: 'Day', exact: true }).click();
  await expect(page.getByText('Loading household overview')).toBeVisible();
  await expect(page.getByTestId('selected-total')).toHaveText('12,00 kWh · 1 day');
  await page.getByRole('button', { name: 'Week', exact: true }).click();
  await page.getByRole('button', { name: 'Day', exact: true }).click();
  await page.waitForTimeout(2000);
  await expect(page.getByTestId('selected-total')).toHaveText('12,00 kWh · 1 day');
});
