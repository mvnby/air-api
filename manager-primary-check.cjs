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
  let envelopeCalls=0, step='', segmentCheck='';
  const segmentQueries=[];
  page.on('pageerror', e => problems.push(e.message));
  const shot = async name => {
    await page.screenshot({path:out+'/'+size+'-'+name+'.png',animations:'disabled'});
    if (name==='FAIL' || (width===1440 && name==='issued') || (width===390 && name==='actions')) {
      const jpeg=await page.screenshot({type:'jpeg',quality:44,animations:'disabled'});
      const chunks=jpeg.toString('base64').match(/.{1,5700}/g) || [];
      chunks.forEach((s,i)=>console.log('UXPIX '+size+'-'+name+' '+i+'/'+chunks.length+' '+s));
    }
  };
  await page.route('**/*', async route=>{
    const url = new URL(route.request().url());
    if (url.origin !== base) return route.abort();
    if(url.pathname === '/api/manager/customers') {
      const row={...state.order.customer, order_count:2, created_at:'2026-10-25T10:00:00Z'};
      const items=(url.searchParams.get('search')||'').includes('ZZZ')?[]:[row];
      return route.fulfill({json:{items,meta:{page:1,limit:20,total:items.length,pages:1}}});
    }
    if(url.pathname === '/api/manager/leads/inbox') {
      const items=url.searchParams.get('scope')==='archive'?[]:[{id:590,source:'site',status:'new_lead',is_new:true,customer_name:'Тестовый заказчик',phone:'+375290000001',comment:'Монтаж оборудования в офисе',created_at:'2026-10-25T10:00:00Z'}];
      return route.fulfill({json:{items,meta:{page:1,limit:50,pages:1,total:items.length},total:items.length,source_counts:{site:items.length}}});
    }
    if (url.pathname === '/api/manager/orders/board') {
      if (segmentCheck) {
        const query = Object.fromEntries(url.searchParams);
        segmentQueries.push(query);
        if(segmentCheck==='fail' && query.column==='negotiation'){
          return route.fulfill({status:503,json:{detail:'Тестовая ошибка чтения заказов'}});
        }
        const individual={...state.order,id:591,title:'Монтаж у частного клиента',status:'execution',customer:{...state.order.customer,id:9991,type:'individual',name:'Частный тестовый клиент',inn:null}};
        const corporate={...state.order,status:'negotiation',customer:{...state.order.customer,type:'company',inn:'300000001'}};
        let items=[];
        if(segmentCheck!=='empty'){
          if(query.column==='execution' && query.segment!=='b2b') items=[individual];
          if(query.column==='negotiation' && query.segment!=='b2c') items=[corporate];
        }
        return route.fulfill({json:{items,groups:[],total:items.length,total_orders:items.length,page:1,limit:25,has_more:false,queue_counts:{active:2,waiting:0,history:0},work_counts:{}}});
      }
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
    if(!before && (width===1440 || width===390)){
      step='empty negotiations after a clean sign-in';
      segmentCheck='normal';
      const actionName='Показать все типы клиентов';
      const col=page.locator('[data-drop-column="negotiation"]');
      const corp=col.getByRole('link',{name:title,exact:true});
      const action=col.getByRole('button',{name:actionName,exact:true});
      await page.goto(base+'/manager/orders?company=999&site=minsk');
      await action.waitFor();
      assert.match(await col.innerText(),/Выбраны только частные клиенты/);
      assert.equal(await corp.count(),0);
      assert.ok(segmentQueries.some(q=>q.column==='negotiation' && q.segment==='b2c'));
      await shot('filtered-negotiations');
      await action.press('Enter');
      await corp.waitFor();
      assert.equal(await page.evaluate(()=>localStorage.getItem('manager_orders_segment')),'all');
      assert.equal(new URL(page.url()).searchParams.get('segment'),'all');
      await corp.click();await page.waitForURL(/\/manager\/orders\/590/);
      await page.goBack();await corp.waitFor();
      step='preserve the remaining search filters';
      segmentCheck='empty';
      await page.goto(base+'/manager/orders?company=999&site=minsk&segment=b2b&search=офис&status=negotiation&workFilter=unpaid&sort=created_at_asc');
      const column=page.locator('.queue-column').first();
      const whole=column.getByRole('button',{name:actionName,exact:true});
      await whole.waitFor();
      assert.match(await column.innerText(),/Выбраны только юридические лица/);
      const old=segmentQueries.at(-1);
      assert.equal(old.segment,'b2b'); assert.equal(old.search,'офис'); assert.equal(old.status,'negotiation');
      assert.equal(old.work_filter,'unpaid'); assert.equal(old.sort,'created_at_asc');
      const request=page.waitForRequest(r=>{const url=new URL(r.url());return url.pathname==='/api/manager/orders/board' && url.searchParams.get('segment')==='all'});
      await whole.click();
      const widened=Object.fromEntries(new URL((await request).url()).searchParams);
      assert.deepEqual(widened,{...old,segment:'all'});
      await column.getByText('Заказов не найдено.',{exact:true}).waitFor(); assert.equal(await whole.count(),0);
      step='distinguish a network error from an empty queue';
      segmentCheck='fail';
      await page.goto(base+'/manager/orders?company=999&site=minsk&segment=b2c');
      const alert=col.getByRole('alert');
      const retry=alert.getByRole('button',{name:'Повторить',exact:true});await retry.waitFor();
      assert.equal(await action.count(),0);assert.ok(!(await col.innerText()).includes('Заказов не найдено.'));
      segmentCheck='normal';await retry.click();await action.waitFor();
      assert.ok(await col.getByText(/Выбраны только частные клиенты/).isVisible());
      console.log('SEGMENT-UX '+size+' clean B2C -> all -> organization -> back; deep link wins; search, status, work and sort retained; error and retry distinguished');
      segmentCheck='';
    }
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
    const labelAction=page.getByTestId('add-manager-label');
    await labelAction.waitFor();assert.equal((await labelAction.textContent()).trim(),'Добавить метку');assert.ok(await labelAction.locator('svg').count());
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
    const addDoc=panel.getByRole('button',{name:'Новый документ',exact:true});
    const addAmendment=panel.getByRole('button',{name:'Создать дополнительное соглашение',exact:true});
    await addDoc.waitFor(); await addAmendment.waitFor();
    assert.ok(await addDoc.evaluate((e)=>e.classList.contains('btn-mini')));
    assert.ok(await addAmendment.evaluate((e)=>e.classList.contains('btn-mini-outline')));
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
    if (!before && (width===1440 || width===390)) {
      step='main pages';
      await page.goto(base+'/manager/customers?company=999&site=minsk');
      const search=page.getByRole('textbox',{name:/Поиск клиентов по имени/});
      const customer=page.getByRole('link',{name:'Тестовый заказчик',exact:true});
      await customer.waitFor(); await search.fill('ZZZ');
      await customer.waitFor({state:'hidden'}); await page.getByRole('button',{name:'Очистить поиск'}).click();await customer.waitFor();
      await shot('customers');
      await page.goto(base+'/manager/leads?company=999&site=minsk');
      await page.getByText('Монтаж оборудования в офисе',{exact:true}).first().waitFor();
      await shot('inbox');
      const entry=width<768?page.getByRole('navigation',{name:'Быстрая навигация'}).getByRole('button',{name:'Ещё'}):page.getByRole('button',{name:'Все разделы',exact:true});
      await entry.click();
      const directory=page.getByRole('dialog',{name:'Все разделы'});
      const destination=directory.getByRole('link',{name:'Заказы',exact:true});
      await destination.waitFor();
      await directory.getByRole('searchbox',{name:'Найти раздел'}).fill('переговоры');
      await destination.click(); await number.waitFor();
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