/* Explicit local HTTP fixtures: no model, Docker, or repair backend is exercised. */
const {chromium} = require('../web/node_modules/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

const output = path.resolve(__dirname, '../reports/ui-review-fixes');
const dist = path.resolve(__dirname, '../web/dist');
const config = {provider:'simulation', policy:'selective', total_seconds:90, tool_timeout_seconds:15, max_tool_calls:20, max_candidates:2, max_output_bytes:32768, model:'', endpoint:'', runner:'trusted_fixture', docker_image:''};
const health = {status:'ok', version:'UI-FIXTURE', simulation_available:true, real_provider:{available:false,message:'Explicit UI fixture'}, sandbox:{available:false,message:'Explicit UI fixture'}};
const id = 'a'.repeat(32);
const makeRun = checks => ({id,status:'completed',created_at:new Date().toISOString(),updated_at:new Date().toISOString(),started_at:new Date().toISOString(),parent_id:null,issue:'Review fixes — UI fixtures only',repo:'/fixture',config,mode:'SIMULATION',error:null,summary:{checks,duration_seconds:1,diff:''}});
const fresh = () => ({records:[],healthMode:'ok',healthHits:0,abortedHealth:0,startRequests:[],retryRequests:[],writeMode:'ok'});
let scenario = fresh();
const classificationOnly = process.argv.includes('--classification-only');
const interactionOnly = process.argv.includes('--interaction-only');
const report = {distinction:'Offline UI/transport fixtures with a temporary local HTTP server. No repair engine, model inference, or Docker execution.', checks:[], errors:[]};

function json(response, value, status=200) {response.writeHead(status,{'Content-Type':'application/json'});response.end(JSON.stringify(value));}
const server = http.createServer(async (request,response) => {
  const current=scenario;
  try {
    const url = new URL(request.url, 'http://127.0.0.1');
    if (url.pathname==='/api/health') {
      current.healthHits++;
      if(current.healthMode!=='ok') {
        response.on('close',()=>{current.abortedHealth++;});
        if(current.healthMode==='body') {response.writeHead(200,{'Content-Type':'application/json'});response.write('{"status":');}
        return;
      }
      return json(response,health);
    }
    if(url.pathname==='/api/config') return json(response,config);
    if(url.pathname==='/api/fixtures') return json(response,[{id:'ui',name:'UI fixture',path:'/fixture',issue:'Review fixture issue'}]);
    if(url.pathname.endsWith('/events')) return json(response,[]);
    if(url.pathname==='/api/experiments') return json(response,{runs:current.records,notice:'Explicit UI fixture'});
    if(url.pathname==='/api/runs' && request.method==='GET') return json(response,current.records);
    if(request.method==='POST' && (url.pathname==='/api/runs' || url.pathname.endsWith('/retry'))) {
      let body='';for await(const chunk of request) body+=chunk;
      const value=JSON.parse(body);
      const requests=url.pathname.endsWith('/retry')?current.retryRequests:current.startRequests;
      requests.push(value);
      if(current.writeMode==='hang') return;
      const record=makeRun([]);current.records=[record];return json(response,record,202);
    }
    if(url.pathname.startsWith('/api/')) return json(response,{detail:'Unknown fixture route'},404);
    const relative=url.pathname==='/'?'index.html':url.pathname.slice(1);
    const file=path.resolve(dist,relative);
    if(!file.startsWith(dist+path.sep) || !fs.existsSync(file)) return json(response,{detail:'Not found'},404);
    const type=file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':'text/html';
    response.writeHead(200,{'Content-Type':type});response.end(fs.readFileSync(file));
  }catch(error){report.errors.push(String(error));if(!response.headersSent)json(response,{detail:String(error)},500);else response.destroy();}
});

async function main() {
  fs.mkdirSync(output,{recursive:true});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const target=`http://127.0.0.1:${server.address().port}`;
  let browser, page;
  async function open(selected=false) {
    const context=await browser.newContext({viewport:{width:1440,height:1000}});
    if(selected) await context.addInitScript(value=>localStorage.setItem('mizan.selected',value),id);
    page=await context.newPage();page.on('pageerror',error=>report.errors.push(error.message));
    await page.goto(target);return context;
  }
  try {
    browser=await chromium.launch({channel:'msedge',headless:true});
    let context;
    if(!interactionOnly) {
    const classifications={passed:'Passed',behavioral_failure:'Behavioral failure',application_error:'Application error',environment_error:'Environment error',execution_error:'Execution error',no_tests:'No tests discovered',no_verified_tests:'No verified tests',all_skipped:'All tests skipped',incomplete_report:'Incomplete test report',test_inventory_changed:'Test inventory changed',timeout:'Timed out',cancelled:'Cancelled',output_limit:'Output limit exceeded',cleanup_failed:'Cleanup failed',validation_failed:'Test structure validation failed'};
    scenario=fresh();
    scenario.records=[makeRun([
      ...Object.keys(classifications).map(classification=>({name:classification,status:'finished',returncode:classification==='passed'?0:1,classification})),
      {name:'legacy nonzero',status:'finished',returncode:1},
      {name:'legacy zero without test evidence',status:'finished',returncode:0},
      {name:'contradictory passed',status:'finished',returncode:1,classification:'passed'},
    ])];
    context=await open(true);
    await page.getByRole('tab',{name:/^Checks/}).click();
    for(const [classification,label] of Object.entries(classifications)) {
      assert.equal(await page.locator('.check-card').filter({has:page.locator('summary strong',{hasText:new RegExp(`^${classification}$`)})}).locator('.status').innerText(),label);
    }
    assert.equal(await page.locator('.check-card .status-passed').count(),1);
    assert.equal(await page.locator('.check-card .status-execution_error').count(),3);
    assert.equal(await page.locator('.check-card .status-inconclusive').count(),1);
    await page.screenshot({path:path.join(output,'check-classifications-en.png'),fullPage:true});
    await page.getByRole('button',{name:'العربية',exact:true}).click();
    assert.equal(await page.locator('.check-card .status-behavioral_failure').innerText(),'فشل سلوكي');
    assert.equal(await page.locator('.check-card .status-validation_failed').innerText(),'فشل التحقق من بنية الاختبار');
    assert.equal(await page.locator('.check-card .status-no_verified_tests').innerText(),'لا توجد اختبارات متحققة');
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await page.screenshot({path:path.join(output,'check-classifications-ar-mobile.png'),fullPage:true});
    report.checks.push('Semantic classification badges, legacy conservative fallback, contradictory nonzero exit rejection, Arabic labels and 390px layout');
    await context.close();

    if(classificationOnly) {assert.deepEqual(report.errors,[]);report.status='passed';return;}
    scenario=fresh();scenario.healthMode='headers';
    context=await open();
    await page.locator('.banner.warning').filter({hasText:'did not respond in time'}).waitFor({timeout:15000});
    assert.ok(scenario.abortedHealth>=1);
    const previous=scenario.healthHits;
    scenario.healthMode='ok';
    await page.getByRole('button',{name:'Retry now',exact:true}).click();
    await page.getByRole('button',{name:'Start repair',exact:true}).waitFor();
    await page.waitForFunction(()=>!document.querySelector('.banner.warning'));
    assert.ok(scenario.healthHits>previous);
    report.checks.push('Actual HTTP request that never sends headers times out; manual reconnect aborts stale refresh and restores the composer');
    await context.close();

    scenario=fresh();scenario.healthMode='body';
    context=await open();
    await page.locator('.banner.warning').filter({hasText:'did not respond in time'}).waitFor({timeout:15000});
    assert.ok(scenario.abortedHealth>=1);
    scenario.healthMode='ok';
    await page.getByRole('button',{name:'Start repair',exact:true}).waitFor({timeout:6000});
    await page.waitForFunction(()=>!document.querySelector('.banner.warning'));
    report.checks.push('Actual HTTP partial JSON body times out and aborts; scheduled polling recovers without page reload');
    await context.close();

    }
    scenario=fresh();context=await open();
    await page.locator('nav').getByRole('button',{name:'Settings',exact:true}).click();
    await page.locator('body').click({position:{x:700,y:15}});
    let focused=false;
    for(let i=0;i<45;i++) {await page.keyboard.press('Tab');focused=await page.getByRole('button',{name:'Import JSON',exact:true}).evaluate(el=>el===document.activeElement);if(focused)break;}
    assert.ok(focused,'Import must be reachable with Tab');
    await page.evaluate(()=>{window.reviewClicks=[];document.addEventListener('click',event=>window.reviewClicks.push({tag:event.target.tagName,text:event.target.textContent,type:event.target.type}),true);});
    const chooser=page.waitForEvent('filechooser',{timeout:5000});
    await page.keyboard.press('Enter');
    let selectedFile;
    try {selectedFile=await chooser;} catch(error) {console.log('Import debug',await page.evaluate(()=>({clicks:window.reviewClicks,active:document.activeElement.outerHTML,inputs:[...document.querySelectorAll('input[type=file]')].map(el=>el.outerHTML)})));throw error;}
    await selectedFile.setFiles({name:'review-config.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify({total_seconds:1,tool_timeout_seconds:15}))});
    await page.locator('.banner.success').filter({hasText:'Configuration imported'}).waitFor();
    await page.getByRole('button',{name:'Save settings',exact:true}).click();
    assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('mizan.config')).total_seconds),1);
    await page.getByLabel(/^Local model endpoint/).fill('http://user:password@localhost:8001/v1');
    await page.getByRole('button',{name:'Save settings',exact:true}).click();
    await page.getByRole('alert').filter({hasText:'without credentials'}).waitFor();
    assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('mizan.config')).endpoint),'');
    report.checks.push('Tab and Enter open the native file chooser; imported short budget saves; credential-bearing endpoint is rejected before browser persistence');
    await context.close();

    scenario=fresh();scenario.writeMode='hang';context=await open();
    await page.getByRole('button',{name:'Start repair',exact:true}).click();
    await page.getByRole('alert').filter({hasText:'outcome is unknown'}).waitFor({timeout:15000});
    assert.equal(scenario.startRequests.length,1,'Writes must not auto-retry');
    scenario.writeMode='ok';
    await page.getByRole('button',{name:'Start repair',exact:true}).click();
    await page.locator('.run-heading').waitFor();
    assert.equal(scenario.startRequests.length,2);
    assert.equal(scenario.startRequests[0].request_id,scenario.startRequests[1].request_id);
    report.checks.push('A timed-out start reports an uncertain outcome, never auto-retries, and reuses its idempotency key on explicit retry');
    await context.close();

    scenario=fresh();scenario.records=[makeRun([])];scenario.writeMode='hang';context=await open(true);
    await page.getByRole('button',{name:'Retry as new run',exact:true}).click();
    await page.getByRole('alert').filter({hasText:'outcome is unknown'}).waitFor({timeout:15000});
    assert.equal(scenario.retryRequests.length,1);
    scenario.writeMode='ok';
    const acceptedRetry=page.waitForResponse(response=>response.url().endsWith('/retry')&&response.status()===202);
    await page.getByRole('button',{name:'Retry as new run',exact:true}).click();
    await acceptedRetry;
    assert.equal(scenario.retryRequests.length,2);
    assert.equal(scenario.retryRequests[0].request_id,scenario.retryRequests[1].request_id);
    report.checks.push('A timed-out retry keeps the same request_id for an explicit retry and does not silently submit another job');
    await context.close();
    assert.deepEqual(report.errors,[]);
    report.status='passed';
  }catch(error){report.status='failed';report.failure=String(error);if(page&&!page.isClosed())await page.screenshot({path:path.join(output,'failure.png'),fullPage:true});throw error;}
  finally {
    if(browser)await browser.close();
    server.closeAllConnections();await new Promise(resolve=>server.close(resolve));
    fs.writeFileSync(path.join(output,classificationOnly?'browser-review-classifications-report.json':interactionOnly?'browser-review-interactions-report.json':'browser-review-fixes-report.json'),JSON.stringify(report,null,2)+'\n');
    console.log(JSON.stringify(report,null,2));
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
