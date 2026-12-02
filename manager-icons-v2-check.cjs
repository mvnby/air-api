// From a checkout of the exact source SHA with a freshly built manager_frontend/dist.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require(process.env.KITLANE_PLAYWRIGHT_MODULE);
const { createFixtureServer } = require(path.resolve('manager_frontend/tests/visual/order-request/server.cjs'));

const mode = process.env.KITLANE_MODE;
assert.ok(['baseline','after'].includes(mode), 'KITLANE_MODE must be baseline or after');
const after = mode === 'after';
const out = process.env.KITLANE_SCREENSHOTS;
const fixture = createFixtureServer(5332);
const origin = 'http://127.0.0.1:5332';
const scope = '?company=999&site=minsk';
const today = '2026-10-25T10:00:00Z';
const tag = {id:97001, title:'Тихий монтаж', slug:'qa-quiet', is_filter:false, is_public:false};
const group = {id:97002, title:'Синтетическая группа', slug:'qa-group', color:'#abcdef', is_public:false, allow_multiple:true, tags:[tag]};
const category = {id:97003, slug:'qa-control', name:'Управление', sort_order:1, is_active:true};
const icon = '/manager/assets/catalog-feature-icons/quiet.svg';
const feature = {id:97004, slug:'qa-silent', name:'Синтетический тихий режим', scope_type:'universal',
  short_description:'Проверка сохранённой иконки', icon_caption:'Тихая работа', icon, category,
  is_active:true, sort_order:1, created_at:today, updated_at:today};
const refused = 'Тестовый сервер отклонил удаление без изменения данных';
const report = {mode, source:process.env.KITLANE_SOURCE_SHA, profiles:[]};

async function enter(page, el) {
  await el.waitFor();
  await el.focus();
  assert.ok(await el.evaluate(node => node === document.activeElement), 'Keyboard focus outside the expected action');
  await page.keyboard.press('Enter');
}
async function painted(element) {
  return element.evaluate(node => {
    for (let it=node; it; it=it.parentElement) {
      const css = getComputedStyle(it);
      if (css.display==='none' || css.visibility==='hidden' || Number(css.opacity)===0) return false;
    }
    const rect=node.getBoundingClientRect();
    const x=rect.x+rect.width/2, y=rect.y+rect.height/2;
    return rect.width>0 && rect.height>0 && node.contains(document.elementFromPoint(x,y));
  });
}
async function iconButton(control) {
  await control.waitFor();
  assert.ok(await control.locator('svg:visible').count(), 'Expected rendered inline SVG on action: '+await control.innerText());
}
async function waitImage(image) {
  await image.scrollIntoViewIfNeeded();
  await image.evaluate(async el => { await el.decode(); if (!el.naturalWidth) throw new Error('Empty image: '+el.src); });
}
async function settle(page) {
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

async function run(browser, w, h, theme) {
  const size = w+'x'+h+'-'+theme;
  const state = fixture.reset();
  const context = await browser.newContext({viewport:{width:w,height:h}, isMobile:w<768,hasTouch:w<768,
    colorScheme:theme,serviceWorkers:'block',locale:'ru-RU',reducedMotion:'reduce'});
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const rec = {size, stage:'start', blockedFonts:0, blockedExternal:0, attemptedWrites:[], simulatedDeletes:0,
    previews:0, errors:[], evidence:[], passed:false};
  report.profiles.push(rec);
  page.on('pageerror', e => rec.errors.push(e.message));
  let allowOneInterceptedDelete = false;
  await context.route('**/*', async route => {
    const req=route.request(), url=new URL(req.url()), p=url.pathname, method=req.method();
    if (req.resourceType()==='font') { rec.blockedFonts++; return route.abort('blockedbyclient'); }
    if (url.origin!==origin) { rec.blockedExternal++; return route.abort('blockedbyclient'); }
    if (method==='DELETE' && p==='/api/manager/tags/'+tag.id && allowOneInterceptedDelete) {
      allowOneInterceptedDelete=false; rec.simulatedDeletes++;
      return route.fulfill({status:409,json:{detail:refused}});
    }
    if (method==='POST' && p==='/api/manager/document-system/orders/590/email/compose') {
      rec.previews++;
      // This fixture endpoint returns a representation. It cannot create a draft or send mail.
      return route.continue();
    }
    if (method==='POST' && p==='/api/manager/order-workspace-usage/batch') return route.fulfill({json:{accepted:0}});
    if (!['GET','HEAD','OPTIONS'].includes(method)) {
      rec.attemptedWrites.push(method+' '+p);
      return route.fulfill({status:405,json:{detail:'QA forbids writes'}});
    }
    if (p==='/api/manager/me') return route.fulfill({json:{
      username:'icons-qa',display_name:'Синтетический менеджер',status:'authenticated',role:'owner',
      tenant_id:999,storefront_id:999,staff_user_id:999,is_system_tenant:true,demo_read_only:false,
      capabilities:['crm.manage','catalog.master.read','catalog.master.edit','catalog.master.delete','platform.manage'],
    }});
    if (p==='/api/manager/tags/groups') return route.fulfill({json:[group]});
    if (p==='/api/manager/feature-categories') return route.fulfill({json:[category]});
    if (p==='/api/manager/features') return route.fulfill({json:{items:[feature],total:1}});
    return route.continue();
  });
  const capture = async (label, area) => {
    await settle(page);
    const evidence = await area.evaluate(root => {
      const rendered = node => {
        if (!node.getClientRects().length) return false;
        for (let it=node; it; it=it.parentElement) {
          const s=getComputedStyle(it);
          if (s.visibility==='hidden'||s.display==='none'||Number(s.opacity)===0) return false;
        }
        return true;
      };
      const candidates = [...root.querySelectorAll('[class*="material-icons"], [class*="material-symbols"]')];
      const ligatures = candidates.filter(rendered).map(x=>x.textContent.trim()).filter(Boolean);
      const leaked = [];
      const names = new Set(['label','add','edit','close','delete','refresh','send','loop','sell','view_sidebar','expand_more','expand_less']);
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      while(walker.nextNode()) {
        const node=walker.currentNode, value=node.nodeValue.trim();
        if (names.has(value) && node.parentElement && rendered(node.parentElement)) leaked.push(value);
      }
      return {ligatures, leaked, legacyNodes:candidates.length};
    });
    const file=size+'-'+label+'.png';
    await page.screenshot({path:path.join(out,file),animations:'disabled'});
    rec.evidence.push({label,file,...evidence});
    if (after) {
      assert.deepEqual(evidence.ligatures, [], label+' still renders a font-dependent icon');
      assert.deepEqual(evidence.leaked, [], label+' still renders an English icon token');
    }
  };
  try {
    rec.stage='tags';
    await page.goto(origin+'/manager/tags'+scope);
    const tagHeading=page.getByRole('heading',{name:tag.title,exact:true});
    await tagHeading.waitFor();
    if (theme==='dark' && !await page.locator('html').evaluate(el=>el.classList.contains('dark'))) {
      const toggle=page.getByRole('button',{name:'Тёмная тема',exact:true}); await toggle.click();
    }
    assert.equal(await page.locator('html').evaluate(el=>el.classList.contains('dark')), theme==='dark');
    const card=tagHeading.locator('xpath=ancestor::*[.//button][1]');
    const pageTitle=page.getByRole('heading',{name:/Управление тегами/});
    const tags=pageTitle.locator('xpath=ancestor::*[.//h4][1]');
    const edit=after ? card.getByRole('button',{name:'Редактировать тег «'+tag.title+'»',exact:true}) : card.getByRole('button',{name:'edit',exact:true});
    const del=after ? card.getByRole('button',{name:'Удалить тег «'+tag.title+'»',exact:true}) : card.getByRole('button',{name:'close',exact:true});
    if (w>=768 && !after) await card.hover();
    if (after && w<768) {
      const rowActions=tags.locator('.tag-row-actions button');
      assert.equal(await rowActions.count(),3);
      for (const action of await rowActions.all()) {
        await action.scrollIntoViewIfNeeded();
        const box=await action.boundingBox();
        assert.ok(box && box.width>=44 && box.height>=44,'Touch target must be at least 44×44: '+JSON.stringify(box));
        assert.ok(await painted(action),'A touch action is invisible or obstructed before focus');
      }
    }
    await edit.scrollIntoViewIfNeeded(); await edit.focus();
    await capture('tags',tags);
    if (after) { await iconButton(edit); await iconButton(del); assert.ok(await painted(edit),'Focused tag action hidden or occluded'); }
    if (w<768) await edit.tap(); else await enter(page,edit);
    const editTitle=page.getByRole('heading',{name:'Редактировать тег',exact:true});
    await editTitle.waitFor();
    const form=editTitle.locator('xpath=ancestor::*[.//input][1]');
    const text=form.getByPlaceholder('Например: Белый');
    assert.equal(await text.inputValue(),tag.title);
    await text.fill('Изменение только в форме');
    const close=after ? form.getByRole('button',{name:'Закрыть форму тега',exact:true}) : form.getByRole('button',{name:'close',exact:true});
    await capture('tag-editor',form);
    if (after) await iconButton(close);
    await enter(page,close); await editTitle.waitFor({state:'hidden'}); await tagHeading.waitFor();
    assert.deepEqual(rec.attemptedWrites,[]);

    rec.stage='delete confirmation and cancel';
    if (w<768) await del.tap(); else await enter(page,del);
    const confirm=page.getByRole('dialog',{name:'Удалить тег?',exact:true});
    await confirm.getByText(tag.title,{exact:true}).waitFor();
    await capture('tag-delete-prompt',confirm);
    await enter(page,confirm.getByRole('button',{name:'Отмена',exact:true}));
    await confirm.waitFor({state:'hidden'}); await tagHeading.waitFor();
    assert.equal(rec.simulatedDeletes,0); assert.deepEqual(rec.attemptedWrites,[]);
    rec.stage='intercept confirmed delete';
    await enter(page,del);
    allowOneInterceptedDelete=true;
    await enter(page,confirm.getByRole('button',{name:'Удалить',exact:true}));
    await page.getByText(refused,{exact:true}).waitFor();
    assert.equal(rec.simulatedDeletes,1); await tagHeading.waitFor();
    assert.deepEqual(group.tags,[tag]);

    rec.stage='saved feature icon';
    await page.goto(origin+'/manager/features'+scope);
    await enter(page,page.getByRole('button',{name:new RegExp(feature.name)}));
    const editor=page.getByRole('heading',{name:'Редактирование фичи'}).locator('xpath=ancestor::form[1]');
    const preview=editor.locator('[data-feature-preview="icon"]');
    await waitImage(preview.locator('img'));
    assert.equal(await preview.locator('img').getAttribute('src'),icon);
    await preview.getByText(feature.icon_caption,{exact:true}).waitFor();
    await capture('saved-icon',preview);
    const picker=editor.locator('details').filter({hasText:'Иконки Kitlane для кондиционеров'});
    await enter(page,picker.locator('summary'));
    const quiet=picker.getByRole('button',{name:'Выбрать иконку: Тихий режим',exact:true});
    await waitImage(quiet.locator('img'));
    assert.equal(await quiet.locator('img').getAttribute('src'),icon);
    await quiet.focus(); await capture('icon-gallery',picker);
    // Choosing an asset uploads it. Inspect the matching shipped image and collapse without uploading.
    await enter(page,picker.locator('summary'));
    await quiet.waitFor({state:'hidden'});

    rec.stage='order document email';
    await page.goto(origin+'/manager/orders/590'+scope+'&proposalId=586&section=documents');
    const email=page.getByTestId('native-document-email');
    await enter(page,email);
    const mailTitle=page.getByRole('heading',{name:'Письмо по заказу',exact:true});
    await mailTitle.waitFor();
    const mail=mailTitle.locator('xpath=ancestor::*[.//footer][1]');
    const attachment=mail.getByRole('checkbox',{name:/КП-2026-024/});
    await attachment.waitFor();
    const selected=await attachment.isChecked();
    await attachment.focus(); await page.keyboard.press('Space'); assert.equal(await attachment.isChecked(),!selected);
    await page.keyboard.press('Space'); assert.equal(await attachment.isChecked(),selected);
    const prepare=mail.getByRole('button',{name:/Подготовить письмо/});
    await prepare.waitFor();
    const closeMail=after ? mail.getByRole('button',{name:'Закрыть письмо по заказу',exact:true}) : mail.getByTitle('Закрыть',{exact:true});
    if (after) { await iconButton(closeMail); await iconButton(prepare); }
    await closeMail.focus(); await capture('document-email',mail);
    await enter(page,closeMail); await mailTitle.waitFor({state:'hidden'}); await email.waitFor();
    assert.ok(rec.previews>0,'Missing read-only document composition');
    assert.deepEqual(rec.attemptedWrites,[]);
    assert.equal(state.sends,0); assert.equal(state.mailCreates.length,0);
    assert.deepEqual(rec.errors,[]);
    if(!after) assert.ok(rec.evidence.some(x=>x.ligatures.length>0),'Baseline did not reproduce any font fallback');
    rec.stage='complete'; rec.passed=true;
  } catch(e) {
    rec.error=e.message;
    await page.screenshot({path:path.join(out,size+'-FAIL.png'),animations:'disabled'}).catch(()=>{});
    console.error(size,rec.stage,e.message,rec.attemptedWrites,rec.errors,page.url(),(await page.locator('body').innerText()).slice(-1800));
    throw e;
  } finally { await context.close(); }
}

(async()=>{
  await fs.mkdir(out,{recursive:true});
  await new Promise((ok,fail)=>{fixture.server.once('error',fail);fixture.server.listen(5332,'127.0.0.1',ok)});
  let browser;
  try {
    browser=await chromium.launch({executablePath:process.env.KITLANE_CHROMIUM_PATH,headless:true});
    for(const [w,h] of [[1440,900],[390,844]]) for(const theme of ['light','dark']) {
      try { await run(browser,w,h,theme); } catch { process.exitCode=1; }
    }
  } finally {
    await fs.writeFile(path.join(out,'results.json'),JSON.stringify(report,null,2));
    console.log(JSON.stringify(report.profiles.map(r=>({size:r.size,passed:r.passed,stage:r.stage,counts:r.evidence.map(e=>[e.label,e.ligatures.length])}))));
    await browser?.close(); await new Promise(ok=>fixture.server.close(ok));
  }
})().catch(error=>{console.error(error);process.exitCode=1});
