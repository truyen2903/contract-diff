/* Offline browser QA in disposable profiles, never the author's browser storage. */
const {chromium}=require(process.env.CONTRACTDIFF_PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs/promises'),path=require('node:path'),os=require('node:os');
const {pathToFileURL}=require('node:url');const assert=require('node:assert/strict');
const watchdog=setTimeout(()=>{console.error('Browser QA timed out');process.exit(1);},90000);
(async()=>{
 const root=path.resolve(__dirname,'..'),qaRoot=path.resolve(root,'../..','tmp/natural-audit');
 await fs.mkdir(qaRoot,{recursive:true});
 const data=JSON.parse(await fs.readFile(path.join(root,'dataset.json'),'utf8'));
 const manifest=JSON.parse(await fs.readFile(path.join(root,'manifest.json'),'utf8'));
 const temp=await fs.mkdtemp(path.join(os.tmpdir(),'contractdiff-text-review-'));
 const url=pathToFileURL(path.join(root,'review.html')).href;
 const browser=await chromium.launch({channel:'chrome',headless:true,timeout:15000,chromiumSandbox:true,args:['--disable-gpu','--disable-software-rasterizer']});
 const findings={browser:browser.version(),annotation_schema:'text-change-v1',contractdiff_executed:false,external_requests:[],console_errors:[],checks:[]};
 async function profile(){const context=await browser.newContext({acceptDownloads:true,offline:true,viewport:{width:1440,height:1000}});const page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>findings.console_errors.push(e.message));page.on('console',m=>{if(m.type()==='error')findings.console_errors.push(m.text());});page.on('request',r=>{if(/^https?:/.test(r.url()))findings.external_requests.push(r.url());});return {context,page};}
 async function exported(page,name,button='Lưu tiến độ JSON'){const [d]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:button,exact:true}).click()]);const file=path.join(temp,name);await d.saveAs(file);return {file,json:JSON.parse(await fs.readFile(file,'utf8'))};}
 try{
  const {context,page}=await profile();await page.goto(url+'?qa=1');
  assert.match(await page.locator('#overall').innerText(),/0\/127/);
  await page.getByRole('button',{name:'Xuất bản duyệt hoàn tất',exact:true}).click();assert.match(await page.locator('#message').innerText(),/người duyệt/);
  await page.locator('#reviewer').fill('QA ONLY — temporary profile');
  await page.getByRole('button',{name:'Xuất bản duyệt hoàn tất',exact:true}).click();assert.match(await page.locator('#message').innerText(),/chưa duyệt/);
  findings.checks.push('Missing reviewer and incomplete primary review block completion');
  await page.locator('[data-pair="3"]').click();await page.getByRole('button',{name:'Chấp nhận gợi ý',exact:true}).click();
  await page.reload();assert.match(await page.locator('#overall').innerText(),/1\/127/);
  await page.locator('[data-pair="3"]').click();await page.locator('#note').fill('QA note for roundtrip');
  await page.locator('[data-field="description"]').fill('QA: changed cell text');
  await page.getByRole('button',{name:'Lưu nhãn đã sửa',exact:true}).click();
  const progress=await exported(page,'progress.json');assert.equal(progress.json.decisions['T01-C001'].events[0].text_changed,true);
  assert.equal(progress.json.scoring_target,'text_change');assert.equal(progress.json.semantic_fields_scored,false);
  await page.getByRole('button',{name:'Đánh dấu chưa chắc',exact:true}).click();
  await page.locator('#importfile').setInputFiles(progress.file);await page.getByText('Đã nhập tiến độ đúng phiên bản dữ liệu.',{exact:true}).waitFor();
  assert.equal(await page.locator('[data-field="description"]').inputValue(),'QA: changed cell text');
  findings.checks.push('Accept/correction, pending, reload and real JSON export/import retain primary text fields');
  const wrongFile=path.join(temp,'wrong.json');await fs.writeFile(wrongFile,JSON.stringify({...progress.json,dataset_sha256:'wrong'}));
  await page.locator('#importfile').setInputFiles(wrongFile);await page.getByText(/Không nhập được: File không khớp/).waitFor();
  assert.equal(await page.locator('#note').inputValue(),'QA note for roundtrip');
  const literal=structuredClone(progress.json);literal.decisions['T01-C001'].note='<img src=x onerror="alert(1)"><script>throw 1</script>';
  const literalFile=path.join(temp,'literal.json');await fs.writeFile(literalFile,JSON.stringify(literal));await page.locator('#importfile').setInputFiles(literalFile);
  await page.getByText('Đã nhập tiến độ đúng phiên bản dữ liệu.',{exact:true}).waitFor();assert.equal(await page.locator('img[src="x"]').count(),0);
  assert.equal(await page.locator('#note').inputValue(),literal.decisions['T01-C001'].note);
  findings.checks.push('Wrong-hash import rejected and imported markup stays literal');
  await page.getByRole('button',{name:'+ Thêm sự kiện trong vùng này',exact:true}).click();assert.equal(await page.locator('[data-event]').count(),2);
  await page.locator('[data-remove="1"]').click();assert.equal(await page.locator('[data-event]').count(),1);
  await page.locator('[data-field="text_changed"]').selectOption('null');await page.locator('#note').fill('QA unresolved text');
  await page.getByRole('button',{name:'Lưu nhãn đã sửa',exact:true}).click();assert.match(await page.locator('#message').innerText(),/Cần chọn Có\/Không/);
  await page.locator('[data-field="text_changed"]').selectOption('true');await page.getByRole('button',{name:'Lưu nhãn đã sửa',exact:true}).click();
  findings.checks.push('Multiple events work and unknown primary text verdict blocks saving');
  for(const [width,height] of [[1440,1000],[1024,768],[768,1024],[390,844],[320,568]]){await page.setViewportSize({width,height});const scroll=await page.evaluate(()=>document.documentElement.scrollWidth);assert.ok(scroll<=width);}
  await page.screenshot({path:path.join(qaRoot,'pilot-text-review-mobile.png'),fullPage:true});
  findings.checks.push('No page overflow at widths 1440, 1024, 768, 390 and 320');
  for(let i=0;i<data.pairs.length;i++){await page.locator(`[data-pair="${i}"]`).click();await page.locator('#jump').selectOption(String(data.pairs[i].changes.length-1));assert.match(await page.locator('main').innerText(),new RegExp(data.pairs[i].changes.at(-1).change_id));}
  findings.checks.push('All six pairs and final items render');await context.close();

  const legacy=await profile();const lp=legacy.page;
  const old={dataset_id:data.dataset_id,dataset_sha256:manifest.dataset_sha256,reviewer:'QA legacy author',decisions:{
   'N01-C011':{decision:'fix',note:'Keep human note C011',reviewed_at:'2026-11-29T01:00:00Z',events:[{...data.pairs[0].changes[10].proposal,meaning_changed:false,description:'Nhận xét cũ: cùng nghĩa.'}]},
   'N01-C018':{decision:'accept',note:'Keep accepted record',reviewed_at:'2026-11-29T01:00:00Z'},
   'N01-C019':{decision:'fix',note:'Keep human note C019',reviewed_at:'2026-11-29T01:00:00Z',events:[{...data.pairs[0].changes[18].proposal,meaning_changed:false}]},
   'N01-C004':{decision:'pending',note:'Keep unfinished draft',events:[{...data.pairs[0].changes[3].proposal,meaning_changed:false,description:'PRIVATE DRAFT — KEEP'}]}}};
  const legacyFile=path.join(temp,'legacy.json');await fs.writeFile(legacyFile,JSON.stringify(old));
  await lp.goto(url+'?qa=1');await lp.locator('#importfile').setInputFiles(legacyFile);await lp.getByText('Đã nhập tiến độ đúng phiên bản dữ liệu.',{exact:true}).waitFor();
  await lp.goto(url);assert.match(await lp.locator('#overall').innerText(),/126\/127/);
  for(const index of [10,17,18]){await lp.locator('#jump').selectOption(String(index));assert.equal(await lp.locator('[data-field="text_changed"]').inputValue(),'true');assert.equal(await lp.locator('.semantic-reference').getAttribute('open'),null);}
  await lp.locator('#jump').selectOption('18');assert.equal(await lp.locator('#note').inputValue(),'Keep human note C019');
  await lp.locator('.semantic-reference > summary').click();assert.equal(await lp.locator('[data-semantic="meaning_changed"]').inputValue(),'false');
  await lp.locator('[data-semantic="meaning_changed"]').selectOption('null');await lp.getByRole('button',{name:'Lưu nhãn đã sửa',exact:true}).click();
  assert.match(await lp.locator('#state').innerText(),/Đã sửa nhãn/);assert.equal(await lp.locator('[data-field="text_changed"]').inputValue(),'true');
  findings.checks.push('N01-C011/C018/C019 migrate to text=true, semantic reference stays separate and collapsed');
  findings.checks.push('Unknown semantic opinion does not block saving the primary text review');
  await lp.locator('#jump').selectOption('3');assert.equal(await lp.locator('#note').inputValue(),'Keep unfinished draft');
  await lp.locator('.semantic-reference > summary').click();assert.equal(await lp.locator('[data-semantic="description"]').inputValue(),'PRIVATE DRAFT — KEEP');
  await lp.locator('#importfile').setInputFiles(path.join(root,'ai-review.json'));await lp.getByText('Đã bổ sung 0 nhãn AI; giữ nguyên quyết định và bản nháp của bạn.',{exact:true}).waitFor();
  assert.equal(await lp.locator('#note').inputValue(),'Keep unfinished draft');
  findings.checks.push('Human notes, semantic descriptions, pending status, original records and merge precedence preserved');
  await lp.locator('#jump').selectOption('18');await lp.reload();await lp.locator('#jump').selectOption('18');
  assert.equal(await lp.locator('[data-field="text_changed"]').inputValue(),'true');
  await lp.getByRole('button',{name:'Chấp nhận gợi ý',exact:true}).click();assert.equal(await lp.locator('[data-field="text_changed"]').inputValue(),'true');
  await lp.screenshot({path:path.join(qaRoot,'pilot-text-review-c019.png'),fullPage:true});
  const merged=await exported(lp,'merged.json');assert.equal(merged.json.annotation_schema,'text-change-v1');
  assert.equal(merged.json.decisions['N01-C019'].events[0].text_changed,true);assert.equal(merged.json.decisions['N01-C019'].events[0].semantic_review.meaning_changed,null);
  assert.equal(merged.json.decisions['N01-C019'].text_review.previous_record.events[0].meaning_changed,false);
  assert.equal(merged.json.decisions['N01-C004'].decision,'pending');
  findings.checks.push('New JSON schema roundtrips text flags independently of semantic reference and keeps before snapshots');
  await lp.locator('[data-pair="4"]').click();assert.equal(await lp.locator('[data-field="text_changed"]').inputValue(),'true');
  await lp.locator('[data-pair="5"]').click();assert.equal(await lp.locator('[data-field="text_changed"]').inputValue(),'false');
  findings.checks.push('FORMAT_ONLY T02 is text=true; identical T03 is text=false');
  // Finalization fixture in this disposable context: finish only the pending fixture.
  await lp.locator('[data-pair="0"]').click();await lp.locator('#jump').selectOption('3');await lp.getByRole('button',{name:'Chấp nhận gợi ý',exact:true}).click();
  const complete=await exported(lp,'qa-complete.json','Xuất bản duyệt hoàn tất');
  assert.equal(complete.json.scoring_target,'text_change');assert.equal(complete.json.semantic_fields_scored,false);
  findings.completed_fixture_file=complete.file;findings.checks.push('Complete mixed-source text review exports with semantic scoring explicitly disabled');
  await legacy.context.close();
  assert.deepEqual(findings.console_errors,[]);assert.deepEqual(findings.external_requests,[]);
  findings.status='PASS';findings.dataset_sha256=manifest.dataset_sha256;
  await fs.writeFile(path.join(qaRoot,'pilot-text-browser-qa.json'),JSON.stringify(findings,null,2));console.log(JSON.stringify(findings,null,2));
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>clearTimeout(watchdog));
