// Drives the web app as the demo user and saves the screenshots.
// Usage: node shots.mjs <app-url> <out-dir>
import { chromium } from 'playwright';

const [base, out] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));

await page.goto(base);
await page.getByRole('button', { name: 'Sign in as the demo user' }).waitFor();
await page.screenshot({ path: `${out}/sign-in.png` });

await page.getByRole('button', { name: 'Sign in as the demo user' }).click();
await page.locator('#categories li').first().waitFor();
await page.locator('#trend .col').first().waitFor();
await page.screenshot({ path: `${out}/month.png` });

// Add an expense and see it land in the month.
await page.getByLabel('Amount').fill('23.40');
await page.getByLabel('Category').selectOption({ label: 'Eating out' });
await page.getByLabel('What for').fill('Pizza night');
await page.getByRole('button', { name: 'Add expense' }).click();
await page.getByRole('cell', { name: 'Pizza night' }).waitFor();
await page.screenshot({ path: `${out}/expenses.png`, fullPage: true });

// Set a budget for a category.
await page.locator('[data-edit]').nth(2).click();
await page.locator('.budget-edit:not([hidden]) input').fill('120');
await page.locator('.budget-edit:not([hidden]) button').click();
await page.waitForTimeout(600);
await page.locator('#prev').click();
await page.waitForTimeout(800);
await page.screenshot({ path: `${out}/last-month.png` });

await browser.close();
if (errors.length) {
  console.error(errors.join('\n'));
  process.exit(1);
}
