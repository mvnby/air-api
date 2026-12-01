// Run from the application checkout after building manager_frontend/dist.
// This script owns its loopback server and browser contexts. It has no production target.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require(process.env.KITLANE_PLAYWRIGHT_MODULE);
const { createFixtureServer } = require(path.resolve('manager_frontend/tests/visual/order-request/server.cjs'));

const port = 5321;
const origin = 'http://127.0.0.1:' + port;
const out = path.resolve(process.env.KITLANE_SCREENSHOTS || 'panel-captures', 'panels');
const fixture = createFixtureServer(port);
const date = '2026-10-25T10:00:00Z';
const lead = {
  id: 91501, entity_kind: 'lead', title: 'Тест приёмки входящего', source: 'site',
  status: 'new_lead', is_new: true, is_read: true, customer_type: 'individual',
  customer_name: 'Тестовый контакт', email: 'qa@example.invalid', phone: '+375290000001',
  comment: 'Синтетическое обращение для проверки формы', created_at: date,
};
const payment = {
  id: 91502, amount: 123.45, currency: 'BYN', type: 'prepayment', date, created_at: date,
  comment: 'Синтетический платёж QA-91502',
};
const bankPayment = {
  ...payment, id:91504, amount:22.45, type:'additional', comment:null, bank_receipt_id:91505,
  bank_receipt:{id:91505,payment_document_number:'QA 011',received_at:date,payer_name:'Тестовая организация',payment_purpose:'Оплата тестового заказа'},
};
const product = {
  id: 91503, title: 'Тестовый каталог QA-91503', slug: 'qa-91503', price: 99,
  old_price: null, is_inverter: false, power_cooling: null, main_image: null,
  is_published: false, created_at: date, specs: {}, tags: [], gallery_images: [], manuals: [],
};
const company = {
  tenant_id: 999, slug: 'test', display_name: 'Тестовая компания', role: 'manager',
  membership_id: 999, access_kind: 'membership', is_system: true, demo_read_only: false,
  default_storefront_slug: 'minsk',
};
const scope = '?company=999&site=minsk';
const pages = { leads: '/manager/leads', order: '/manager/orders/590', catalog: '/manager/products' };
const summary = [];
const before = process.env.KITLANE_BASELINE === 'true';
const visibleFonts = '[class*="material-icons"], [class*="material-symbols"]';

async function noLigatures(area) {
  const fonts = await area.locator(visibleFonts).evaluateAll(nodes =>
    nodes.filter(node => node.getClientRects().length && getComputedStyle(node).visibility !== 'hidden')
      .map(node => node.textContent.trim()));
  if (before) {if (fonts.length) console.log('BASELINE_LIGATURES',fonts.join(', ')); return;}
  assert.deepEqual(fonts, [], 'Rendered Material font nodes in this panel: ' + fonts.join(', '));
  // Also catch visible fallback words when the class was removed without replacing its text.
  const text = await area.innerText();
  assert.doesNotMatch(text, /(?:^|\s)(?:bolt|close|expand_more|expand_less|person_search|account_balance_wallet|account_balance|receipt_long|inventory_2|cloud_download|fact_check|arrow_forward|delete|refresh|sync|upload|campaign|storefront|business|build|person|call|info)(?=\s|$)/u);
}

async function svg(control) {
  await control.waitFor();
  if (before) return;
  const candidates = control.locator('svg:visible');
  assert.ok(await candidates.count(), 'Expected an inline SVG in ' + await control.innerText());
  const bounds = await candidates.first().boundingBox();
  assert.ok(bounds && bounds.width > 0 && bounds.height > 0, 'SVG has no rendered size');
}

async function pressEnter(page, button) {
  await button.focus();
  assert.ok(await button.evaluate(el => el === document.activeElement), 'Keyboard focus did not reach the control');
  await page.keyboard.press('Enter');
}

async function measurePaymentFocus(button) {
  return button.evaluate(el => {
    const rect=el.getBoundingClientRect();
    const nav=Array.from(document.querySelectorAll('nav[aria-label="Быстрая навигация"]')).find(n=>n.getClientRects().length);
    const edge=nav?nav.getBoundingClientRect().top:window.innerHeight;
    const x=(rect.left+rect.right)/2, y=(rect.top+rect.bottom)/2;
    const hit=document.elementFromPoint(x,y);
    return {top:Math.round(rect.top),bottom:Math.round(rect.bottom),edge:Math.round(edge),clickable:!!hit&&el.contains(hit)};
  });
}
async function paymentSurface(panel) {
  return panel.evaluate(el=>{
    const heading=Array.from(el.querySelectorAll('p')).find(p=>p.textContent==='Банковские поступления по УНП');
    const card=heading.closest('.rounded-xl'), description=heading.nextElementSibling;
    const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
    const mx=(layers)=>{for(const col of ['#fff',...layers]){ctx.fillStyle=col;ctx.fillRect(0,0,1,1)}return Array.from(ctx.getImageData(0,0,1,1).data).slice(0,3)};
    const lum=rgb=>rgb.map(v=>v/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
    const base=getComputedStyle(el).backgroundColor, tint=getComputedStyle(card).backgroundColor, ink=getComputedStyle(description).color;
    const outer=lum(mx([base])), inner=lum(mx([base,tint])), txt=lum(mx([base,tint,ink]));
    return {outer,inner,contrast:(Math.max(inner,txt)+.05)/(Math.min(inner,txt)+.05)};
  });
}
async function scenario(browser, width, height, theme) {
  const size = width + 'x' + height + '-' + theme;
  const state = fixture.reset();
  state.order.payments = [structuredClone(payment), structuredClone(bankPayment)];
  state.order.total_payments = payment.amount + bankPayment.amount;
  state.order.balance_due = state.order.total_amount - state.order.total_payments;
  const context = await browser.newContext({
    viewport: { width, height }, isMobile: width < 768, hasTouch: width < 768,
    colorScheme: theme, serviceWorkers: 'block', locale: 'ru-RU',
  });
  const result = {
    size, passed: false, stage: 'setup', deletes: 0, attemptedWrites: [], catalogQueries: 0,
    attemptedImports: 0, fontRequestsBlocked: 0, pageErrors: [], captures: [],
  };
  summary.push(result);
  const page = await context.newPage();
  page.setDefaultTimeout(11000);
  context.on('page', popup => popup.on('pageerror', err => result.pageErrors.push(err.message)));
  page.on('pageerror', err => result.pageErrors.push(err.message));
  const shot = async name => {
    const filename = size + '-' + name + '.png';
    await page.screenshot({path: path.join(out, filename), animations:'disabled'});
    result.captures.push(filename);
    if (!before && ((width===1440 && name==='lead-qualification') || (width===390 && ['catalog-import','payment-confirmation'].includes(name)))) {
      const session=await context.newCDPSession(page);
      const offsets=await page.evaluate(()=>({x:scrollX,y:scrollY}));
      const pic=await session.send('Page.captureScreenshot',{format:'jpeg',quality:40,clip:{...offsets,width,height,scale:Math.min(0.9,665/width)},captureBeyondViewport:false});
      await session.detach();
      const parts=pic.data.match(/.{1,5700}/g)||[];
      parts.forEach((v,i)=>console.log('PANELPIX '+size+'-'+name+' '+i+'/'+parts.length+' '+v));
    }
  };
  const pageOf = (route, items) => route.fulfill({ json: { items, total: items.length,
    meta: { page: 1, limit: 40, pages: 1, total: items.length } } });
  let editorSession = false;
  await context.route('**/*', async route => {
    const req = route.request();
    const url = new URL(req.url());
    const method = req.method();
    const p = url.pathname;
    if (method === 'DELETE') result.deletes++;
    if (req.resourceType() === 'font') {
      result.fontRequestsBlocked++;
      return route.abort('blockedbyclient');
    }
    if (url.origin !== origin) return route.abort('blockedbyclient');
    if (method === 'POST' && p === '/api/manager/catalog-management/query') {
      result.catalogQueries++;
      return pageOf(route, [product]);
    }
    if (method === 'POST' && ['/api/manager/order-workspace-usage/batch', '/api/manager/catalog-usage/batch'].includes(p))
      return route.fulfill({ json: { accepted: 0 } });
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
      if (p.includes('/import') || p.includes('/catalog/mdv/')) result.attemptedImports++;
      result.attemptedWrites.push(method + ' ' + p);
      return route.fulfill({ status: 405, json: { detail: 'QA disallows writes in this scenario' } });
    }
    if (p === '/api/manager/account/companies')
      return route.fulfill({ json: { staff_user_id:999, username:'panel-qa', is_platform_owner:false,
        default_tenant_id:999, items:[company], total:1, page:1, limit:100 } });
    if (p === '/api/manager/me')
      return route.fulfill({ json: { username:'panel-qa', display_name:'Тестовый менеджер', status:'authenticated',
        role:'manager', staff_user_id:999, tenant_id:999, storefront_id:999, is_system_tenant:true,
        demo_read_only:false, capabilities:editorSession
          ? ['catalog.master.read', 'catalog.master.edit', 'platform.manage'] : ['crm.manage'] } });
    if (p === '/api/manager/leads/inbox') return pageOf(route, [lead]);
    if (p === '/api/manager/customers') return pageOf(route, []);
    if (p === '/api/manager/catalog/import/jobs/current')
      return route.fulfill({ status:404, json:{ detail:'В тестовой сессии нет задания импорта' } });
    return route.continue();
  });
  try {
    result.stage = 'inbox';
    await page.goto(origin + pages.leads + scope);
    await page.getByRole('heading', { name:'Входящие', level:1, exact:true }).waitFor();
    if (theme === 'dark') {
      const toggle = page.getByRole('button', { name:'Тёмная тема', exact:true });
      if (await toggle.isVisible()) await toggle.click();
    }
    const card = page.getByTestId('inbox-card-lead-' + lead.id);
    await card.getByRole('button', { name:lead.title, exact:true }).waitFor();
    await noLigatures(card);
    await card.getByRole('button', { name:'В переговоры', exact:true }).click();
    const heading = page.getByRole('heading', { name:new RegExp('Перевести в переговоры #' + lead.id) });
    await heading.waitFor();
    // The title and contacts live in the same modal. Do not select the application's outer dialog or shell.
    const qualification = heading.locator('xpath=ancestor::*[.//button[contains(normalize-space(.),"Контакты и адрес")]][1]');
    const contacts = qualification.getByRole('button', { name:/Контакты и адрес/ });
    const nameField = qualification.getByRole('textbox', { name:'Имя / контакт', exact:true });
    const closeLead = before ? qualification.locator('button').filter({hasText:/^\s*close\s*$/}).first() : qualification.getByRole('button', { name:'Закрыть квалификацию', exact:true });
    if(!before) {
      const named=page.getByRole('dialog',{name:'Перевести в переговоры #'+lead.id,exact:true});
      await named.waitFor();
      assert.ok(await named.evaluate(el=>el.contains(document.activeElement)));
      await page.keyboard.press('Shift+Tab');
      assert.ok(await named.evaluate(el=>el.contains(document.activeElement)));
    }
    await svg(heading); await svg(contacts); await svg(closeLead);
    await noLigatures(qualification);
    await shot('lead-qualification');
    assert.equal(await nameField.isVisible(), false);
    await pressEnter(page, contacts);
    await nameField.waitFor(); assert.equal(await nameField.inputValue(), lead.customer_name);
    await noLigatures(qualification);
    await nameField.scrollIntoViewIfNeeded();
    await shot('lead-contacts');
    await pressEnter(page, contacts); await nameField.waitFor({state:'hidden'});
    await pressEnter(page, closeLead); await heading.waitFor({state:'hidden'});
    const opener=card.getByRole('button',{name:'В переговоры',exact:true});await opener.waitFor();
    if(!before) {
      assert.ok(await opener.evaluate(el=>el===document.activeElement),'Qualification focus returns to its opener');
      await pressEnter(page,opener);await heading.waitFor();await page.keyboard.press('Escape');await heading.waitFor({state:'hidden'});
    }

    result.stage = 'payment';
    await page.goto(origin + pages.order + scope + '&proposalId=586');
    const nav = page.getByRole('navigation', { name:'Рабочая область заказа' });
    await nav.getByRole('button', { name:'Оплаты', exact:true }).click();
    const payments = page.getByTestId('order-payments-panel');
    const comment = payments.getByText(payment.comment, { exact:true });
    await comment.waitFor();
    const row = comment.locator('xpath=ancestor::*[.//button][1]');
    const remove = before ? row.getByTitle('Удалить платеж',{exact:true}) : row.getByRole('button', { name:'Удалить платёж', exact:true });
    await svg(remove); await noLigatures(payments);
    if(!before) {
      await svg(payments.getByRole('button',{name:'Открыть в журнале',exact:true}));
      await svg(payments.getByText('Банк',{exact:true}));
    }
    await remove.scrollIntoViewIfNeeded(); await shot('payment');
    await pressEnter(page, remove);
    const confirm = payments.getByTestId('delete-payment-' + payment.id);
    await confirm.waitFor();
    assert.match(await confirm.innerText(), /удалить/i);
    const confirmFocus=await measurePaymentFocus(row.getByRole('button',{name:'Отмена',exact:true}));
    const surfaces=await paymentSurface(payments);
    console.log('PANEL_GEOMETRY',size,JSON.stringify({confirmFocus,surfaces}));
    if (process.env.PANEL_ASSERT_SURFACES==='true' && width===390) {
      assert.ok(confirmFocus.clickable && confirmFocus.bottom<=confirmFocus.edge+1,'Confirmation must sit above the mobile navigation');
      assert.ok(surfaces.outer<.25 && surfaces.inner<.25 && surfaces.contrast>=4.5,'Dark payment surfaces and legible text: '+JSON.stringify(surfaces));
    }
    await noLigatures(payments); await shot('payment-confirmation');
    const cancelPayment=row.getByRole('button',{name:'Отмена',exact:true});
    if(!before) assert.ok(await cancelPayment.evaluate(el=>el===document.activeElement),'Cancel gets focus first');
    await pressEnter(page,cancelPayment);
    await confirm.waitFor({state:'hidden'}); await remove.waitFor();
    if(!before) assert.ok(await remove.evaluate(el=>el===document.activeElement),'Payment deletion trigger regains focus');
    const returnFocus=await measurePaymentFocus(remove);console.log('PANEL_RETURN_GEOMETRY',size,JSON.stringify(returnFocus));
    if(process.env.PANEL_ASSERT_SURFACES==='true' && width===390) assert.ok(returnFocus.clickable && returnFocus.bottom<=returnFocus.edge+1,'Cancellation returns to an unobscured payment control');
    assert.equal(await comment.count(), 1);
    assert.deepEqual(state.order.payments, [payment,bankPayment]);
    assert.equal(result.deletes, 0, 'No DELETE request should have been attempted');

    result.stage = 'catalog';
    editorSession = true;
    await page.goto(origin + pages.catalog + scope);
    const catalogTitle = page.getByRole('heading', { name:before ? /Товары/ : 'Товары', level:1, exact:!before });
    const importButton = page.getByRole('button', { name:before ? /Импорт$/ : 'Импорт', exact:!before });
    await svg(catalogTitle); await svg(importButton);
    const catalogHeader = catalogTitle.locator('xpath=ancestor::*[.//button[contains(normalize-space(.),"Импорт")]][1]');
    await noLigatures(catalogHeader);
    await page.getByText(product.title, {exact:true}).filter({visible:true}).first().waitFor();
    assert.ok(result.catalogQueries > 0, 'The fixture should answer the editor catalog query');
    await importButton.scrollIntoViewIfNeeded(); await shot('catalog');
    await pressEnter(page, importButton);
    const importTitle = page.getByRole('heading', {name:before ? /Импорт товаров/ : 'Импорт товаров', exact:!before});
    await importTitle.waitFor();
    const importDialog = importTitle.locator('xpath=ancestor::*[.//textarea][1]');
    const closeImport = before ? importDialog.locator('button').filter({hasText:/^\s*close\s*$/}).first() : importDialog.getByRole('button', { name:'Закрыть импорт', exact:true });
    if(!before) {
      const named=page.getByRole('dialog',{name:'Импорт товаров',exact:true});
      await named.waitFor();assert.ok(await named.evaluate(el=>el.contains(document.activeElement)));
      await page.keyboard.press('Shift+Tab');assert.ok(await named.evaluate(el=>el.contains(document.activeElement)));
    }
    await svg(closeImport); await noLigatures(importDialog); await shot('catalog-import');
    await pressEnter(page, closeImport);
    await importTitle.waitFor({state:'hidden'});
    await importButton.waitFor();
    if(!before) {
      assert.ok(await importButton.evaluate(el=>el===document.activeElement),'Import focus returns to its opener');
      await pressEnter(page,importButton);await importTitle.waitFor();await page.keyboard.press('Escape');await importTitle.waitFor({state:'hidden'});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= window.innerWidth+1),'Page fits viewport');
    }
    assert.equal(result.attemptedImports, 0);
    assert.deepEqual(result.attemptedWrites, []);
    assert.deepEqual(result.pageErrors, []);
    result.stage = 'finished'; result.passed = true;
    console.log('PANEL_RESULT',JSON.stringify(result));
  } catch (error) {
    result.error = error.message;
    console.error('PANEL_FAILURE',size,result.stage,error.message,page.url(),(await page.locator('body').innerText()).slice(0,3200));
    await shot('FAIL-' + result.stage).catch(() => {});
    throw error;
  } finally { await context.close(); }
}

(async () => {
  await fs.mkdir(out, {recursive:true});
  await new Promise((resolve, reject) => {
    fixture.server.once('error', reject); fixture.server.listen(port, '127.0.0.1', resolve);
  });
  let browser;
  try {
    browser = await chromium.launch({executablePath:process.env.KITLANE_CHROMIUM_PATH, headless:true});
    const failures = [];
    for (const [w, h, theme] of [[1440,900,'light'], [390,844,'dark']]) {
      try { await scenario(browser, w, h, theme); }
      catch (error) { failures.push(w + ': ' + error.message); }
    }
    assert.deepEqual(failures, [], 'Browser acceptance failed: ' + failures.join('\n'));
  } finally {
    await fs.writeFile(path.join(out, 'results.json'), JSON.stringify(summary, null, 2));
    await browser?.close();
    await new Promise(resolve => fixture.server.close(resolve));
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
