import assert from 'node:assert/strict';
import { chromium } from '@playwright/test';

const base = process.env.WATTWISE_TEST_URL ?? 'http://127.0.0.1:5174';
const browser = await chromium.launch({ channel: process.env.WATTWISE_BROWSER_CHANNEL });
const password = 'local-synthetic-wattwise';

async function signIn(page, account, usage, cost) {
  await page.goto(`${base}/sign-in`);
  await page.getByLabel('Email', { exact: true }).fill(account);
  await page.getByLabel('Password', { exact: true }).fill(password);
  const session = page.waitForResponse(response => response.url().endsWith('/api/v1/sessions')
    && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  const login = await session;
  assert.equal(login.status(), 200);
  const accountSession = await login.json();
  await page.waitForURL('**/dashboard');
  await page.getByTestId('dashboard-loaded').waitFor();
  assert.match(await page.getByTestId('selected-total').innerText(), new RegExp(`\\b${usage}(?:[,.]0+)? kWh`));
  assert.match(await page.getByTestId('cost').innerText(), new RegExp(`\\b${cost}\\b`));
  return { ...accountSession, api: new URL(login.url()).origin };
}

async function ask(page, question, expected) {
  await page.getByRole('textbox', { name: 'Ask about your household' }).fill(question);
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await page.getByRole('log').getByText(expected).waitFor({ timeout: 100000 });
}

try {
  const a = await browser.newPage();
  const b = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const first = await signIn(a, 'demo-a@example.com', 84, 780);
  const second = await signIn(b, 'demo-b@example.com', 19, 188);
  assert.notEqual(first.householdId, second.householdId);
  const forecastA = await a.getByTestId('forecast').innerText();
  const forecastB = await b.getByTestId('forecast').innerText();
  assert.notEqual(forecastA, forecastB);
  assert.match(await a.getByTestId('budget-remaining').innerText(), /420/);
  assert.match(await b.getByTestId('budget-remaining').innerText(), /312/);
  console.log(`PASS dashboard A 84 kWh / 780 TRY / ${forecastA}; B 19 kWh / 188 TRY / ${forecastB}`);
  await ask(a, 'How much electricity did we use this week?', /84\.00 kWh/);
  await ask(b, 'How much electricity did we use this week?', /19\.00 kWh/);
  await ask(a, 'What has electricity cost so far this billing cycle?', /780\.00 TRY/);
  await ask(b, 'What has electricity cost so far this billing cycle?', /188\.00 TRY/);
  const forecastAmount = (label) => label.replace(/[^0-9,]/g, '').replace(',', '.');
  await ask(a, 'What is my forecasted end-of-cycle energy cost?', `End-of-cycle energy-only cost forecast: ${forecastAmount(forecastA)} TRY.`);
  await ask(b, 'What is my forecasted end-of-cycle energy cost?', `End-of-cycle energy-only cost forecast: ${forecastAmount(forecastB)} TRY.`);
  await ask(a, 'How much of my budget remains?', /Remaining budget: 420\.00 TRY/);
  await ask(b, 'How much of my budget remains?', /Remaining budget: 312\.00 TRY/);
  console.log('PASS Ollama chat agrees with usage, cost, forecast and remaining budget for both accounts');
  const foreign = await b.evaluate(async ({ id, api, csrfToken }) => {
    const path = `${api}/api/v1/households/${id}/local-demo`;
    const overview = await fetch(`${path}/overview`, { credentials: 'include' });
    const chat = await fetch(`${path}/chat`, { method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
      body: JSON.stringify({ message: 'Show usage' }) });
    return [overview.status, chat.status];
  }, { id: first.householdId, api: second.api, csrfToken: second.csrfToken });
  assert.deepEqual(foreign, [404, 404]);
  await b.getByRole('navigation', { name: 'Phone navigation' }).getByRole('button', { name: 'Sign out' }).click();
  await b.waitForURL('**/sign-in');
  assert.equal(await b.getByRole('log').count(), 0);
  console.log('PASS cross-household dashboard and chat denied; phone sign-out clears chat');

  await a.route('**/local-demo/chat', route => route.fulfill({
    status: 503, headers: { 'Access-Control-Allow-Origin': base, 'Access-Control-Allow-Credentials': 'true' },
    json: { error: { code: 'assistant_unavailable' } },
  }));
  await a.getByRole('textbox', { name: 'Ask about your household' }).fill('How much did we use?');
  await a.getByRole('button', { name: 'Send', exact: true }).click();
  await a.getByRole('alert').getByText('Chat is unavailable. The dashboard still works.').waitFor();
  assert.match(await a.getByTestId('selected-total').innerText(), /84/);
  console.log('PASS chat failure leaves the owned dashboard usable');
} finally {
  await browser.close();
}
