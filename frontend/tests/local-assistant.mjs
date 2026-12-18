import assert from 'node:assert/strict';
import { chromium } from '@playwright/test';

const base = 'http://127.0.0.1:5173';
const dashboard = `${base}/dashboard`;
const chat = '/api/v1/demo/assistant/chat/messages';
const browser = await chromium.launch({ channel: process.env.WATTWISE_BROWSER_CHANNEL });

async function signIn(page, id) {
  await page.getByLabel('Demo username').fill(`demo-${id}`);
  await page.getByLabel('Demo password').fill(`wattwise-sample-${id}`);
  await page.getByRole('button', { name: 'Sign in to chat' }).click();
  const name = id === 'missing' ? 'Sample household · Missing tariff' : `Sample household ${id.toUpperCase()}`;
  await page.getByText(name, { exact: true }).waitFor();
}

async function ask(page, message, tr = false) {
  await page.getByRole('textbox', {
    name: tr ? 'Tüketim, cihazlar veya bütçe hakkında soru sor' : 'Ask about usage, appliances or budget',
  }).fill(message);
  const response = page.waitForResponse(item => item.url().endsWith(chat) && item.request().method() === 'POST');
  await page.getByRole('button', { name: tr ? 'Gönder' : 'Send', exact: true }).click();
  const result = await response;
  assert.equal(result.status(), 200, await result.text());
  const reply = await result.json();
  await page.getByText(reply.answerText, { exact: true }).waitFor();
  return { reply, payload: result.request().postDataJSON(), csrf: result.request().headers()['x-csrf-token'] };
}

try {
  const a = await browser.newPage();
  const b = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await Promise.all([a.goto(dashboard), b.goto(dashboard)]);
  await a.getByRole('heading', { name: 'Where the energy went' }).waitFor();
  await Promise.all([signIn(a, 'a'), signIn(b, 'b')]);
  const question = 'How much electricity did the household use this week?';
  const [first, second] = await Promise.all([ask(a, question), ask(b, question)]);
  assert.match(first.reply.answerText, /84 kWh/i);
  assert.match(second.reply.answerText, /10 kWh/i);
  assert.doesNotMatch(second.reply.answerText, /84 kWh/i);
  assert.notEqual(first.reply.conversationId, second.reply.conversationId);
  const foreign = await b.evaluate(async ({ chat, payload, conversation, csrf }) => {
    const response = await fetch(chat, {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ ...payload, conversationId: conversation }),
    });
    return { status: response.status, body: await response.text() };
  }, { chat, payload: first.payload, conversation: first.reply.conversationId, csrf: second.csrf });
  assert.equal(foreign.status, 404, foreign.body);
  const denial = JSON.parse(foreign.body);
  assert.equal(denial.error.message, 'Conversation unavailable.');
  assert.equal(denial.references, undefined);
  assert.equal(denial.answerText, undefined);
  console.log('PASS two accounts, two owned results, foreign conversation rejected');

  const bill = await ask(a, 'What will my official electricity bill be?');
  assert.match(bill.reply.answerText, /official electricity bill is unavailable.*energy-only.*1350 TRY.*excluding other bill charges/i);
  await b.getByLabel('Language').selectOption('tr');
  const turkish = await ask(b, 'Hane bu hafta ne kadar elektrik kullandı?', true);
  assert.match(turkish.reply.answerText, /10 kWh/);
  assert.equal(turkish.reply.locale, 'tr');
  assert.ok(await b.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  console.log('PASS official bill wording and Turkish household chat');

  for (const tr of [false, true]) {
    const missing = await browser.newPage({ viewport: tr ? { width: 390, height: 844 } : { width: 1440, height: 900 } });
    await missing.goto(dashboard);
    await signIn(missing, 'missing');
    if (tr) await missing.getByLabel('Language').selectOption('tr');
    const top = await ask(missing, tr ? 'Bu hafta en çok elektriği hangi cihaz kullandı?' :
      'Which appliance used the most this week?', tr);
    assert.match(top.reply.answerText, tr ? /çamaşır makinesi.*18 kWh/i : /washing machine.*18 kWh/i);
    const followUp = await ask(missing, tr ? 'Peki maliyeti ne kadardı?' : 'And what did it cost?', tr);
    assert.equal(followUp.reply.conversationId, top.reply.conversationId);
    assert.equal(followUp.reply.locale, tr ? 'tr' : 'en');
    assert.equal(followUp.reply.status, 'insufficient_data');
    assert.match(followUp.reply.answerText, tr ? /çamaşır makinesi.*maliyeti hesaplanamaz.*tarife bilgisi eksik/i :
      /washing machine.*unavailable.*tariff is missing/i);
    const usage = top.reply.references.find(item => item.id.endsWith(':washing-machine-week'));
    const cost = followUp.reply.references.find(item => item.id.endsWith(':washing-machine-cost'));
    assert.equal(usage.value, 18);
    assert.equal(cost.value, null);
    assert.equal(cost.unavailableReason, 'tariff_missing');
    assert.equal(cost.sourceType, 'synthetic');
    assert.equal(cost.sampleRunId, usage.sampleRunId);
    assert.deepEqual(cost.period, usage.period);
    console.log(`PASS ${tr ? 'Turkish' : 'English'} missing tariff: 18 kWh, cost unavailable`);
    await missing.close();
  }

  await a.route(`**${chat}`, route => route.fulfill({ status: 503, json: { error: { code: 'assistant_unavailable' } } }));
  await a.getByRole('textbox', { name: 'Ask about usage, appliances or budget' }).fill(question);
  await a.getByRole('button', { name: 'Send', exact: true }).click();
  await a.getByRole('alert').filter({ hasText: 'Chat is unavailable.' }).waitFor();
  await a.getByRole('heading', { name: 'Where the energy went' }).waitFor();
  const navigation = a.getByRole('navigation', { name: 'Main navigation' });
  await navigation.getByRole('link', { name: 'Devices', exact: true }).click();
  await a.waitForURL('**/devices');
  await navigation.getByRole('link', { name: 'Overview', exact: true }).click();
  await a.getByRole('heading', { name: 'Where the energy went' }).waitFor();
  await a.getByText('Sample household A', { exact: true }).waitFor();
  await a.getByRole('button', { name: 'Sign out', exact: true }).click();
  await a.getByRole('button', { name: 'Sign in to chat' }).waitFor();
  assert.equal(await a.getByText(first.reply.answerText, { exact: true }).count(), 0);
  console.log('PASS chat failure is isolated, dashboard navigation works and sign-out clears chat');
} finally {
  await browser.close();
}
