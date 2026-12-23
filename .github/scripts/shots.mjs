// Drives the web app as the demo household and saves the screenshots for the demo page.
// Usage: node shots.mjs <app-url> <out-dir>
import { writeFileSync } from 'node:fs';
import { chromium } from 'playwright';

const [base, out] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, deviceScaleFactor: 2 });
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));
page.on('response', (r) => { if (r.status() >= 500) errors.push(`${r.status()} ${r.url()}`); });

const shot = async (name, full = false) => {
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${out}/${name}.png`, fullPage: full });
};
const go = async (view, ready) => {
  await page.goto(`${base}#/${view}`);
  await page.locator(ready).first().waitFor();
};

await page.goto(base);
await page.getByRole('button', { name: 'Try the live demo' }).waitFor();
await shot('landing');

await page.getByRole('button', { name: 'Try the live demo' }).click();
await page.locator('.kpi b').first().waitFor();
await page.locator('.chart rect').first().waitFor();
await shot('overview', true);

await go('transactions', '#tx-list tbody tr');
await shot('transactions');
await page.getByRole('button', { name: 'Add transaction' }).click();
await page.locator('#modal [name=amount]').fill('23.40');
await page.locator('#modal [name=merchant]').fill('Pizza night');
await page.locator('#f-cat').selectOption({ label: 'Eating out' });
await page.locator('#modal [name=tags]').fill('friends');
await shot('add-transaction');
await page.locator('#modal-ok').click();
await page.getByText('Pizza night').first().waitFor();

await go('budgets', '.budget .bar');
await shot('budgets', true);

await go('insights', '.chart polyline');
await shot('insights', true);

await go('import', '#drop');
writeFileSync('/tmp/statement.csv', `Date;Description;Amount
${[6, 5, 4, 3, 2].map((n, i) => {
  const d = new Date(Date.now() - n * 864e5);
  const day = `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')}.${d.getFullYear()}`;
  return `${day};${['FRESH MARKET 0423', 'CAFE LUMEN', 'Payroll Northwind GmbH', 'CITY METRO ONLINE', 'Homeware Store'][i]};${['-41,85', '-4,20', '1.250,00', '-2,90', '-64,99'][i]}`;
}).join('\n')}
not a date;Broken row;-1
`);
await page.locator('#imp-file').setInputFiles('/tmp/statement.csv');
await page.getByRole('button', { name: /^Import \d+ new rows$/ }).waitFor();
await shot('import');

await go('recurring', 'tbody tr');
await shot('recurring');
await go('accounts', '.account .spark');
await shot('accounts');
await go('activity', '.list-item');
await shot('activity');
await go('settings', '[data-member]');
await shot('household');

await browser.close();
if (errors.length) {
  console.error(errors.join('\n'));
  process.exit(1);
}
