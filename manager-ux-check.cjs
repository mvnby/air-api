// Real Manager bundle, local synthetic order and document APIs.
const { chromium } = require(process.env.KITLANE_PLAYWRIGHT_MODULE);
const { createFixtureServer } = require(process.cwd() + '/manager_frontend/tests/visual/order-request/server.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const base = 'http://127.0.0.1:5318';
const before = process.env.KITLANE_BASELINE === 'true';
const out = process.env.KITLANE_SCREENSHOTS;
const fixture = createFixtureServer(5318);
const title = 'Обслуживание вентиляционных установок';
const metrics = [];
let browser;
async function scenario(width, height, theme) {
  const size = width + 'x' + height + '-' + theme;
  const state = fixture.reset();
  state.order.title = title;
  const issued = state.documents[0];
  Object.assign(issued, {official_number:'024', internal_reference:'doc_ux_issued', artifacts:[...issued.artifacts,{id:5,kind:'pdf',filename:'offer-024.pdf'}]});
  state.documents.push({...issued,id:861,proposal_id:587,status:'draft',revision:1,official_number:null,official_full_number:null,display_number:'Черновик',internal_reference:'doc_ux_draft',artifacts:[]});
  const context = await browser.newContext({viewport:{width,height}, isMobile:width < 768, hasTouch:width < 768, colorScheme:theme, serviceWorkers:'block'});
  const page = await context.newPage();
  const problems = [], consoleErrors = []; page.on('console', m=>{ if(m.type()==='error') consoleErrors.push(m.text()); });
  let envelopeCalls=0, step='';
  page.on('pageerror', e => problems.push(e.message));
  const shot = name => page.screenshot({path:out+'/'+size+'-'+name+'.png',animations:'disabled'});
  await page.route('**/*', async route=>{
    const url = new URL(route.request().url());
    if (url.origin !== base) return route.abort();
    if (url.pathname === '/api/manager/orders/board') {
      const match = url.searchParams.get('column') !== 'execution';
      const items=match?[state.order]:[];
      return route.fulfill({json:{items, groups:[], total:items.length, total_orders:items.length, page:1,limit:25,has_more:false,queue_counts:{active:1,waiting:0,history:0},work_counts:{}}});
    }
    if (url.pathname.endsWith('/envelope-preview')) return route.fulfill({status:503,json:{detail:'Тестовый предпросмотр недоступен'}});
    if (url.pathname.endsWith('/envelope-pdf')) {
      assert.equal(route.request().method(),'POST');
      const payload = route.request().postDataJSON();
      assert.equal(payload.recipient.postal_code,'210000');
      ++envelopeCalls;
      return route.fulfill({contentType:'application/pdf',body:'%PDF-1.4\n% synthetic envelope download\n%%EOF'});
    }
    return route.continue();
  });
  page.setDefaultTimeout(11000);
  try {
    step='board';
    await page.goto(base+'/manager/orders?segment=b2b&company=999&site=minsk');
    const card = page.locator('[data-drop-column="negotiation"]');
    const number=card.getByRole('link',{name:'Открыть заказ №590',exact:true});
    await number.waitFor();
    if (theme==='dark') {
      const toggle=page.getByRole('button',{name:'Тёмная тема',exact:true});
      if(await toggle.isVisible()) await toggle.click();
    }
    await shot('negotiations');
    const link=card.getByRole('link',{name:title,exact:true});
    const titleIsLink=await link.count()===1;
    if(!before){
      assert.ok(titleIsLink,'Order title is a link');
      assert.ok((await link.getAttribute('href')).includes('/manager/orders/590'));
      const pencil=card.getByRole('button',{name:'Переименовать заказ №590'});
      await pencil.click();
      const edit=card.getByRole('textbox',{name:'Название заказа №590'});await edit.fill('Временное название');
      await edit.press('Escape');
      assert.ok(await link.isVisible());
    }
    step='open order';
    await (before?number:link).click();
    await page.waitForURL(/\/manager\/orders\/590/);
    const trigger=page.getByRole('button',{name:'Дополнительные действия',exact:true});
    await trigger.click();
    const envAction=page.getByRole('button',{name:'Печать конверта',exact:true});
    await envAction.waitFor();
    const menu=page.locator('[aria-label="Действия с заказом"]').filter({has:envAction});
    const bounds=await menu.boundingBox();
    if(!before) assert.ok(bounds.x>=-1 && bounds.y>=-1 && bounds.x+bounds.width<=width+1 && bounds.y+bounds.height<=height+1,'Menu inside '+size+': '+JSON.stringify(bounds));
    const actionIcon=await envAction.locator('svg').count();
    if(!before) assert.ok(actionIcon>0);
    await shot('actions');
    step='envelope';
    await envAction.press('Enter');
    const dialog=page.getByRole('dialog',{name:'Печать конверта'});
    await dialog.locator('#envelope-recipient-address').fill('г. Витебск, ул. Тестовая, 10');
    await dialog.locator('#envelope-recipient-index').fill('210000');
    await dialog.locator('#envelope-sender-name').fill('Отправитель');
    await dialog.locator('#envelope-sender-address').fill('г. Витебск, ул. Тестовая, 1');
    await dialog.locator('#envelope-sender-index').fill('210001');
    await shot('envelope');
    const download=page.waitForEvent('download');
    await dialog.getByRole('button',{name:'Скачать PDF для печати',exact:true}).click();
    assert.match((await download).suggestedFilename(),/^envelope-.+-541\.pdf$/);
    await dialog.getByRole('button',{name:'Скачать PDF для печати',exact:true}).waitFor();
    if(await dialog.isVisible()) await page.keyboard.press('Escape');
    if(before && await dialog.isVisible()) await dialog.getByRole('button',{name:'Закрыть печать конверта'}).click();
    await dialog.waitFor({state:'hidden'});
    if(!before) assert.ok(await trigger.evaluate(e=>document.activeElement===e),'Focus after envelope dialog');
    step='documents';
    const nav=page.getByRole('navigation',{name:'Рабочая область заказа',exact:true});
    await nav.getByRole('button',{name:'Документы',exact:true}).click();
    const panel=page.getByTestId('native-documents-workspace');
    const ready=panel.getByTestId('current-document-862');
    const draft=panel.getByTestId('current-document-861');
    await ready.waitFor(); await draft.waitFor();
    const visibleActions=await ready.locator('button:visible,summary:visible,a:visible').count();
    await ready.scrollIntoViewIfNeeded();
    await shot('issued');
    if(!before){
      assert.ok(await panel.getByRole('heading',{name:/Текущие документы.*2/}).isVisible());
      assert.ok((await ready.innerText()).includes('КП-2026-024'));
      assert.ok((await draft.innerText()).includes('Альтернатива'));
      assert.ok(await ready.getByRole('button',{name:'PDF',exact:true}).isVisible());
      assert.equal(await ready.getByRole('button',{name:'Аннулировать',exact:true}).count(),0);
      const disclosure=ready.locator('summary').filter({hasText:'Ещё действия'});
      await disclosure.press('Enter');
      await ready.getByRole('button',{name:'Аннулировать',exact:true}).waitFor();
      await disclosure.press('Enter');
      assert.ok(await draft.getByRole('button',{name:'Предпросмотр',exact:true}).isVisible());
      const sizeOk=await page.evaluate(()=>document.documentElement.scrollWidth <= window.innerWidth+1);
      assert.ok(sizeOk,'No page overflow');
    }
    assert.equal(envelopeCalls,1); assert.equal(state.patches.length,0); assert.equal(state.sends,0); assert.deepEqual(problems,[]);
    const row={size,mode:before?'before':'after',titleIsLink,actionIcon,issuedVisibleControls:visibleActions,envelopeDownloads:envelopeCalls,errors:problems.length};
    console.log(JSON.stringify(row));metrics.push(row);
  } catch(e) {
    await shot('FAIL').catch(()=>{});console.error(size,step,e.message,problems,page.url(),consoleErrors.slice(-12));console.error((await page.locator('body').innerText()).slice(0,3200));throw e;
  } finally {await context.close();}
}
(async()=>{
  await fs.mkdir(out,{recursive:true});
  await new Promise(resolve=>fixture.server.listen(5318,'127.0.0.1',resolve));
  try{
    browser=await chromium.launch({executablePath:process.env.KITLANE_CHROMIUM_PATH,headless:true});
    for(const [w,h,t] of [[1440,900,'light'],[390,844,'dark'],[320,568,'light'],[844,390,'light']]) await scenario(w,h,t);
  }finally{await fs.writeFile(out+'/results.json',JSON.stringify(metrics,null,2));await browser?.close();await new Promise(r=>fixture.server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1;});