import assert from 'node:assert/strict';
import { chromium } from '@playwright/test';

const base = process.env.WATTWISE_TEST_URL ?? 'http://127.0.0.1:5173';
const browser = await chromium.launch({ channel: process.env.WATTWISE_BROWSER_CHANNEL });
const household = {
  householdId: 'sample-home', revision: 1, name: 'Private test household',
  timezone: 'Europe/Istanbul', billingCycle: null, budget: null, tariff: null,
  setupCompleteness: { status: 'incomplete', missingFields: [] },
};

async function openSettings(width) {
  const page = await browser.newPage({ viewport: { width, height: 850 } });
  await page.route('**/api/v1/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const headers = {
      'Access-Control-Allow-Origin': new URL(base).origin,
      'Access-Control-Allow-Credentials': 'true',
      'Access-Control-Allow-Methods': 'GET,PATCH,DELETE,OPTIONS',
      'Access-Control-Allow-Headers': 'content-type,x-csrf-token',
    };
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
    if (request.method() === 'PATCH') return route.fulfill({ status: 401, headers, json: {
      error: { code: 'session_required', message: 'Sign in to continue.' },
    } });
    if (request.method() === 'DELETE') return route.fulfill({ status: 204, headers });
    if (path.endsWith('/session')) return route.fulfill({ headers, json: {
      user: { userId: 'sample-user', email: 'sample@example.com' },
      householdId: household.householdId, expiresAt: '2099-01-01T00:00:00Z', csrfToken: 'sample-csrf',
    } });
    return route.fulfill({ headers, json: household });
  });
  await page.goto(`${base}/settings`);
  await page.getByLabel('Household name', { exact: true }).waitFor();
  assert.equal(await page.getByLabel('Household name', { exact: true }).inputValue(), household.name);
  return page;
}

try {
  const desktop = await openSettings(1440);
  await desktop.getByRole('button', { name: /save/i }).click();
  await desktop.getByText('Sign in to see and change your household settings.').waitFor();
  assert.equal(await desktop.getByLabel('Household name', { exact: true }).count(), 0);
  assert.equal(await desktop.getByText('Signed in', { exact: true }).count(), 0);
  console.log('PASS expired save clears settings and signed-in state');

  const phone = await openSettings(390);
  const logout = phone.getByRole('navigation', { name: 'Phone navigation' }).getByRole('button', { name: 'Sign out' });
  await logout.click();
  await phone.waitForURL('**/sign-in');
  assert.equal(await phone.getByLabel('Household name', { exact: true }).count(), 0);
  console.log('PASS phone navigation signs out and clears settings');
} finally {
  await browser.close();
}
