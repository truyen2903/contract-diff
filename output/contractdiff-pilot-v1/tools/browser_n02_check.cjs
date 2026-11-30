/* Annotation QA in isolated offline contexts, never the author's browser. */
const {chromium}=require(process.env.CONTRACTDIFF_PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs/promises'),path=require('node:path'),os=require('node:os');
const {pathToFileURL}=require('node:url');const assert=require('node:assert/strict');
const watchdog=setTimeout(()=>process.exit(1),90000);
(async()=>{
 const root=path.resolve(__dirname,'..'),qaRoot=path.resolve(root,'../..','tmp/natural-audit');
 const read=async name=>JSON.parse(await fs.readFile(path.join(root,name),'utf8'));
 const data=await read('dataset.json'),manifest=await read('manifest.json'),ai=await read('ai-review.json');
 const old=await read('audit/ai-review-before-n02-clauses-v1.json');
 const temp=await fs.mkdtemp(path.join(os.tmpdir(),'contractdiff-n02-review-'));
 const url=pathToFileURL(path.join(root,'review.html')).href,key='contractdiff-pilot-v1:'+manifest.dataset_sha256;
 const browser=await chromium.launch({channel:'chrome',headless:true,timeout:15000,chromiumSandbox:true,args:['--disable-gpu']});
 const report={browser:browser.version(),dataset_sha256:manifest.dataset_sha256,revision:'n02-clauses-v1',checks:[],console_errors:[],external_requests:[],contractdiff_executed:false};
 async function profile(){const context=await browser.newContext({offline:true,acceptDownloads:true,viewport:{width:1440,height:1000}});const page=await context.newPage();page.setDefaultTimeout(15000);page.on('pageerror',e=>report.console_errors.push(e.message));page.on('console',m=>{if(m.type()==='error')report.console_errors.push(m.text());});page.on('request',r=>{if(/^https?:/.test(r.url()))report.external_requests.push(r.url());});return {page,context};}
 async function select(page,index){await page.locator('[data-pair="1"]').click();await page.locator('#jump').selectOption(String(index));}
 async function exportFile(page,name,final=false){const [download]=await Promise.all([page.waitForEvent('download'),page.locator(final?'#exportfinal':'#export').click()]);const file=path.join(temp,name);await download.saveAs(file);return {file,json:JSON.parse(await fs.readFile(file,'utf8'))};}
 try{
  const initial=await profile(),page=initial.page;await page.goto(url+'?qa=1');
  await page.evaluate(({key,old})=>localStorage.setItem(key,JSON.stringify({...old,reviewer:'QA old AI annotations'})),{key,old});await page.goto(url);
  for(const [index,id] of [[13,'N02-C014'],[17,'N02-C018']]){
   await select(page,index);const n=ai.decisions[id].events.length;
   assert.equal(await page.locator('[data-event]').count(),n);assert.equal(await page.locator('.atomic-event[open]').count(),1);
   assert.equal(await page.locator('#adoptAnnotations').count(),0);
   const meta=await page.locator('[data-event="0"]').getAttribute('data-original');assert.ok(JSON.parse(meta).old_location.pages.length);
  }
  const migrated=await exportFile(page,'migrated.json');
  assert.equal(migrated.json.decisions['N02-C014'].annotation_history.previous_record.events.length,1);
  assert.deepEqual(migrated.json.decisions['N01-C018'],old.decisions['N01-C018']);
  report.checks.push('Existing AI aggregates refresh to 28/143 events; original records and unrelated decisions retained');
  await initial.context.close();

  const human=await profile(),hp=human.page;await hp.goto(url+'?qa=1');
  const fixture={dataset_id:data.dataset_id,dataset_sha256:manifest.dataset_sha256,reviewer:'QA author',decisions:{
   'N02-C014':{...old.decisions['N02-C014'],review_origin:'human',note:'KEEP C014 AUTHOR NOTE'},
   'N02-C018':{...old.decisions['N02-C018'],review_origin:'human',decision:'pending',reviewed_at:null,note:'KEEP C018 DRAFT'},
   'N01-C001':{...old.decisions['N01-C001'],review_origin:'human',note:'UNRELATED HUMAN NOTE'}
  }};
  const input=path.join(temp,'human.json');await fs.writeFile(input,JSON.stringify(fixture));
  await hp.locator('#importfile').setInputFiles(input);await hp.getByText('Đã nhập tiến độ đúng phiên bản dữ liệu.',{exact:true}).waitFor();await hp.goto(url);
  const tampered=structuredClone(ai);tampered.decisions['N02-C014'].events[0].old_location.start++;
  const badFile=path.join(temp,'bad-location.json');await fs.writeFile(badFile,JSON.stringify(tampered));
  await hp.locator('#importfile').setInputFiles(badFile);await hp.getByText('Không nhập được: Vị trí trích dẫn trong file không hợp lệ.',{exact:true}).waitFor();
  const duplicate=structuredClone(ai);duplicate.decisions['N02-C014'].events.push(structuredClone(duplicate.decisions['N02-C014'].events[0]));
  const duplicateFile=path.join(temp,'duplicate-event.json');await fs.writeFile(duplicateFile,JSON.stringify(duplicate));
  await hp.locator('#importfile').setInputFiles(duplicateFile);await hp.getByText('Không nhập được: ID sự kiện bị trùng.',{exact:true}).waitFor();
  report.checks.push('Stale quote locations and duplicate event IDs are rejected before importing, without replacing saved decisions');
  await select(hp,13);assert.equal(await hp.locator('[data-event]').count(),1);assert.equal(await hp.locator('#note').inputValue(),'KEEP C014 AUTHOR NOTE');
  await hp.locator('#adoptAnnotations').click();assert.equal(await hp.locator('[data-event]').count(),28);assert.match(await hp.locator('#note').inputValue(),/KEEP C014 AUTHOR NOTE/);
  await hp.locator('#accept').click();
  await select(hp,17);assert.equal(await hp.locator('[data-event]').count(),1);assert.equal(await hp.locator('#note').inputValue(),'KEEP C018 DRAFT');
  await hp.locator('#adoptAnnotations').click();assert.equal(await hp.locator('[data-event]').count(),143);assert.match(await hp.locator('#state').innerText(),/nháp/);
  report.checks.push('Human decisions/drafts are never replaced automatically; explicit adoption retains notes, pending state and before snapshots');
  for(const [width,height] of [[1440,1000],[768,1024],[390,844],[320,568]]){await hp.setViewportSize({width,height});assert.ok(await hp.evaluate(()=>document.documentElement.scrollWidth)<=width);}
  await hp.setViewportSize({width:1440,height:1000});
  await hp.locator('.atomic-event').nth(94).locator(':scope > summary').click();
  assert.match(await hp.locator('.atomic-event').nth(94).innerText(),/Điều 24/);
  await hp.locator('#accept').click();
  const completed=await exportFile(hp,'qa-n02-complete.json',true);
  for(const id of ['N02-C014','N02-C018']){
   const record=completed.json.decisions[id];assert.equal(record.review_origin,'human');assert.equal(record.needs_atomic_decomposition,false);
   assert.equal(record.annotation_revision,'n02-clauses-v1');assert.match(record.annotation_history.previous_record.note,/KEEP/);
   assert.deepEqual(record.events.map(e=>[e.event_id,e.old_location,e.new_location,e.coverage]),ai.decisions[id].events.map(e=>[e.event_id,e.old_location,e.new_location,e.coverage]));
  }
  assert.equal(completed.json.decisions['N01-C001'].note,'UNRELATED HUMAN NOTE');
  assert.equal(completed.json.decisions['N02-C018'].events.at(-1).event_id,'N02-C018-E143');
  await hp.locator('#importfile').setInputFiles(completed.file);await hp.getByText('Đã nhập tiến độ đúng phiên bản dữ liệu.',{exact:true}).waitFor();await hp.reload();
  await select(hp,17);assert.equal(await hp.locator('#adoptAnnotations').count(),0);assert.equal(await hp.locator('[data-event]').count(),143);
  report.checks.push('Collapsed events remain readable at four widths; confirmation/export/import/reload preserve every event ID, quote location, coverage and history');
  await hp.locator('.atomic-event').first().locator(':scope > summary').click();
  await hp.screenshot({path:path.join(qaRoot,'pilot-n02-c018.png')});
  await select(hp,13);await hp.screenshot({path:path.join(qaRoot,'pilot-n02-c014.png')});
  report.completed_fixture_file=completed.file;
  report.checks.push('Complete mixed-source review still passes the primary text workflow; semantic reference remains optional and unscored');
  assert.deepEqual(report.console_errors,[]);assert.deepEqual(report.external_requests,[]);report.status='PASS';
  await fs.writeFile(path.join(qaRoot,'pilot-n02-browser-qa.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
  await human.context.close();
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>clearTimeout(watchdog));
