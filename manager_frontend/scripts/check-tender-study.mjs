// Run from manager_frontend after npm ci with Chromium installed via "npx playwright install chromium".
// npm exec --package=playwright -- node scripts/check-tender-study.mjs [screenshot directory]
// Playwright is a test tool only. No application session or external API is used.
import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { delimiter, join } from 'node:path';
import { createServer } from 'vite';

const require = createRequire(import.meta.url);
const { chromium } = require(require.resolve('playwright', { paths: process.env.PATH.split(delimiter) }));
const output = process.argv[2];
if (output) await mkdir(output, { recursive: true });

const server = await createServer({
  server: { host: '127.0.0.1', port: 0 },
  plugins: [{
    name: 'inbox-fixture',
    enforce: 'pre',
    transform(_, id) {
      if (id.endsWith('/src/main.ts')) return `
        import { createApp } from 'vue';
        import './style.css';
        import LeadInbox from './views/LeadInbox.vue';
        import { managerSession } from './services/manager-session';
        import { managerStorefrontSelection } from './services/manager-storefront-selection';
        managerStorefrontSelection.selectedSlug.value = 'main';
        managerSession.auth.value = {
          username: 'test', status: 'active', tenant_id: 1, storefront_id: 1,
          is_platform_owner: true, is_system_tenant: true, capabilities: ['tender.market'],
        };
        createApp(LeadInbox).mount('#app');
      `;
    },
  }],
});

async function verify(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 1180 } });
  page.setDefaultTimeout(60_000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const requests = [];
  const documents = [
    { id: 'a', name: 'Техническое задание.pdf' },
    { id: 'b', name: width > 460 ? 'Проект договора.docx'
      : 'Проект_договора_на_обслуживание_систем_кондиционирования_и_дополнительные_условия_2026.docx' },
  ];
  const headline = 'Обслуживание 12 кондиционеров';
  const report = {
    documents: documents.map(file => ({ filename: file.name, document_id: file.id, origin: 'source', status: 'complete' })),
    analysis_status: 'completed', document_coverage_complete: true, unselected_count: 0,
    findings: [
      { kind: 'work_scope', value: headline, confidence: 'high', evidence: {
        document_id: 'a', quote: 'Обслужить 12 настенных кондиционеров с очисткой внутренних блоков.',
        filename: documents[0].name, location: 'стр. 2',
      } },
      { kind: 'execution_address', value: 'Витебск, ул. Городская, 1', confidence: 'high', evidence: {
        document_id: 'a', quote: 'Витебск, ул. Городская, 1', filename: documents[0].name, location: 'стр. 1',
      } },
    ],
  };
  const complete = { status: 'completed', checked_at: '2026-12-21T11:32:00Z', processed: 2, total: 2, headline };
  const reading = { status: 'reading', processed: 1, total: 2 };
  let summary;
  let listReads = 0;
  await page.route('**/*', async route => {
    const request = route.request();
    const { pathname, hostname } = new URL(request.url());
    if (hostname !== '127.0.0.1') return route.abort();
    if (!pathname.startsWith('/api/')) return route.continue();
    requests.push(request.method() + ' ' + pathname);
    if (pathname.endsWith('/inbox')) {
      listReads++;
      const items = [2, null].map((n, i) => ({
        id: 42 + i, entity_kind: 'order',
        title: i ? 'Диагностика вентиляционного оборудования' : 'Обслуживание кондиционеров в здании поликлиники',
        customer_name: 'Городская поликлиника', status: 'new_lead', source: 'belzakupki',
        created_at: '2026-12-21T11:00:00Z', deadline_at: '2026-12-25T12:00:00Z', budget_amount: 4300,
        tender: { study: !i ? summary : null, document_count: n, document_inventory_complete: n != null },
        is_read: false,
      }));
      return route.fulfill({ json: { items, total: 2, source_counts: { belzakupki: 2 }, pending_count: 2, unread_count: 2 } });
    }
    const preview = { order_id: 42, documents, document_inventory_complete: true };
    if (pathname.endsWith('/42/source-study')) {
      if (!summary) return route.fulfill({ json: { order_id: 42 } });
      // Simulate server-side completion after the tab reloads in the middle of reading.
      if (listReads > 1) summary = complete;
      return route.fulfill({ json: { ...preview, summary, report: summary === complete ? report : null } });
    }
    if (pathname.endsWith('/42/source-draft/prepare'))
      return route.fulfill({ json: { order_id: 42, version: 1, status: 'ready', preview } });
    if (pathname.endsWith('/42/source-evidence-jobs')) {
      assert.deepEqual(request.postDataJSON().document_ids, ['a', 'b']);
      summary = reading;
      return route.fulfill({ json: { job_id: 'j', ...reading } });
    }
    throw new Error('Unexpected request ' + pathname);
  });

  const screenshot = async prefix => {
    if (output) await page.screenshot({ path: join(output, prefix + '-' + width + '.png'), fullPage: true });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
  };
  const url = server.resolvedUrls.local[0] + '?source=belzakupki';
  await page.goto(url);
  const study = page.getByRole('button', { name: 'Изучить документы' }).first();
  await study.waitFor();
  assert.equal(requests.length, 1);
  await study.focus();
  await page.keyboard.press('Enter');
  await page.getByText('Читаем 1 из 2').waitFor();
  const afterStart = requests.length;
  assert.equal(requests.filter(path => path.endsWith('source-evidence-jobs')).length, 1);
  assert.equal(requests.filter(path => path.endsWith('source-draft/prepare')).length, 1);
  await page.reload();
  const reportTitle = page.getByText('Кратко по ТЗ');
  await reportTitle.waitFor();
  if (width < 460) await page.evaluate(() => document.documentElement.classList.add('dark'));
  await screenshot('after1395');
  await page.getByRole('button', { name: 'Свернуть', exact: true }).click();
  const open = page.getByRole('button', { name: 'Открыть разбор', exact: true });
  await open.waitFor();
  await screenshot('collapsed1395');
  await open.click();
  await reportTitle.waitFor();
  await page.reload();
  await reportTitle.waitFor();
  await page.locator('summary').first().focus();
  await page.keyboard.press('Enter');
  await page.locator('blockquote').first().waitFor();
  await screenshot('citation1395');
  await page.goto('about:blank');
  await page.goto(url);
  await reportTitle.waitFor();
  assert.deepEqual(errors, []);
  assert(requests.slice(afterStart).every(path => path.startsWith('GET ') && /inbox$|42\/source-study$/.test(path)));
  assert(!requests.some(path => path.includes('/43/')));
  console.log({ width, requests });
  await page.close();
}

let browser;
try {
  await server.listen();
  browser = await chromium.launch();
  for (const width of [1280, 375]) await verify(browser, width);
} finally {
  await browser?.close();
  await server.close();
}
