const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');

const root = path.join(__dirname, '../..');
const read = filename => fs.readFileSync(path.join(root, filename), 'utf8');
const fence = String.fromCharCode(96).repeat(3);
const sample = (filename, kind) => read('docs/architecture/' + filename)
  .split(fence + 'mermaid').slice(1)
  .map(block => block.replace(/^\r?\n/, '').split(fence)[0])
  .find(source => source.startsWith(kind));
const diagrams = [
  sample('ARCHITECTURE.md', 'flowchart'),
  sample('WORKBENCH_CALL_FLOW.md', 'sequenceDiagram'),
  'flowchart TD\nA -->\n',
  'flowchart TD\nA --> B\nclick A "https://fixture-assets.test/diagram"\n',
];
const html = read('workbench/web/page.py').replace(/\r\n/g, '\n').split('"""')[1]
  .replace('refreshAll();\nlet lastIdleRefresh', 'let lastIdleRefresh');

async function check(browser, width, missing) {
  const page = await browser.newPage({viewport:{width,height:800},serviceWorkers:'block'});
  const external = [];
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin !== 'http://fixture.test') {
      external.push(url.href);
      return route.abort();
    }
    if (url.pathname === '/') return route.fulfill({contentType:'text/html',body:html});
    if (url.pathname.startsWith('/mermaid/')) {
      if (missing && url.pathname.endsWith('.min.js')) return route.fulfill({status:404});
      return route.fulfill({path:path.join(root, 'workbench/web', url.pathname)});
    }
    return route.fulfill({json:{}});
  });
  await page.goto('http://fixture.test/');
  await page.evaluate(({diagrams,fence}) => {
    window.diagramGeometry = {};
    window.addEventListener('message', event => {
      if (event.source !== document.querySelector('.mermaid-renderer')?.contentWindow || !event.data?.image) return;
      const svg = new DOMParser().parseFromString(event.data.image, 'image/svg+xml');
      diagramGeometry[event.data.id] = {
        origin:event.origin,
        labels:[...svg.querySelectorAll('text')].map(node => node.textContent),
        edges:svg.querySelectorAll('path, line, polyline').length,
      };
    });
    window.diagramMessages = diagrams.map((source, i) => ({
      id:510+i, source:'workbench', sender_id:'codex', recipient_id:'user', status:'completed',
      content:'## Before\n' + fence + 'mermaid\n' + source + fence + '\n## After',
    }));
    diagramMessages.push({...diagramMessages[0],id:520,sender_id:'user',content:'User bubble'});
    Object.defineProperty(navigator,'clipboard',{value:{writeText:async text => {window.copiedDiagram = text;}}});
    renderMessages(diagramMessages);
    const heading = messagesNode.querySelector('h2').firstChild;
    getSelection().setBaseAndExtent(heading, 0, heading, 3);
  }, {diagrams,fence});
  if (missing) {
    await page.waitForFunction(() => [...messagesNode.querySelectorAll('button')]
      .filter(button => button.textContent === '重试渲染' && !button.hidden && !button.disabled).length === 4,
      null, {timeout:8000});
  } else {
    await page.waitForFunction(() => document.querySelectorAll('.reply-diagram img').length === 2, null, {timeout:12000});
    assert.equal(await page.evaluate(() => getSelection().toString()), 'Bef');
    const geometry = await page.evaluate(() => diagramGeometry);
    assert.ok(geometry[1].labels.some(label => label.includes('用户浏览器')));
    assert.ok(geometry[2].labels.some(label => label.includes('调度服务')));
    assert.ok(geometry[2].labels.some(label => label.includes('CLI及模型')));
    assert.ok([geometry[1], geometry[2]].every(diagram => diagram.edges > 0 && diagram.origin === 'null'));
    const viewers = page.locator('.reply-diagram-viewer');
    const first = viewers.nth(0);
    const second = viewers.nth(1);
    const viewport = first.locator('.reply-diagram');
    const pan = first.getByRole('button', {name:'Toggle pan mode'});
    const imageWidth = viewer => viewer.locator('img').evaluate(img => img.offsetWidth);
    const initialWidth = await imageWidth(first);
    const secondWidth = await imageWidth(second);
    await first.getByRole('button', {name:'Zoom in'}).click();
    assert.ok(await imageWidth(first) > initialWidth);
    assert.equal(await first.locator('.reply-diagram-scale').textContent(), '125%');
    assert.equal(await second.locator('.reply-diagram-scale').textContent(), '100%');
    assert.equal(await imageWidth(second), secondWidth);
    await first.getByRole('button', {name:'Zoom out'}).click();
    assert.equal(await imageWidth(first), initialWidth);
    await first.getByRole('button', {name:'Zoom out'}).click();
    assert.ok(await imageWidth(first) < initialWidth);
    await first.getByRole('button', {name:'Reset Zoom'}).click();
    await viewport.click({position:{x:15,y:15}});
    assert.equal(await viewport.evaluate(node => document.activeElement === node), true);
    await pan.click();
    assert.equal(await pan.getAttribute('aria-pressed'), 'true');
    assert.match(await pan.textContent(), /平移中/);
    assert.equal(await second.getByRole('button', {name:'Toggle pan mode'}).getAttribute('aria-pressed'), 'false');
    const rect = await viewport.boundingBox();
    await page.mouse.move(rect.x + 130, rect.y + 90);
    await page.mouse.down();
    await page.mouse.move(rect.x + 45, rect.y + 35, {steps:4});
    await page.mouse.up();
    assert.ok(await viewport.evaluate(node => node.scrollLeft > 0 && node.scrollTop > 0));
    await pan.click();
    assert.equal(await pan.getAttribute('aria-pressed'), 'false');
    await first.getByRole('button', {name:'Reset Zoom'}).click();
    assert.equal(await imageWidth(first), initialWidth);
    assert.deepEqual(await viewport.evaluate(node => [node.scrollLeft,node.scrollTop]), [0,0]);
    assert.equal(await viewers.count(), 2, 'fallback blocks have no viewer controls');
  }
  const result = await page.evaluate(() => {
    const blocks = [...messagesNode.querySelectorAll('.reply-code')];
    const images = blocks.map(block => block.querySelector('.reply-diagram img'));
    const fallbackOpen = blocks.map(block => block.querySelector('details').open);
    const originals = blocks.map(block => {
      block.querySelector('details').open = true;
      block.querySelector('details button').click();
      return copiedDiagram;
    });
    const observer = new MutationObserver(() => {});
    observer.observe(messagesNode,{subtree:true,attributes:true,childList:true,characterData:true});
    renderMessages(diagramMessages.map(message => ({...message})));
    const mutations = observer.takeRecords().length;
    observer.disconnect();
    const bubble = messagesNode.querySelector('.message:last-child .bubble').getBoundingClientRect();
    const stream = streamNode.getBoundingClientRect();
    return {
      originals, fallbackOpen,
      images:images.map(img => img?.naturalWidth ?? 0),
      scrolls:images.filter(Boolean).map(img => {
        img.parentElement.scrollLeft = 100;
        return img.parentElement.scrollLeft > 0;
      }),
      messagesFit:messagesNode.scrollWidth === messagesNode.clientWidth &&
        streamNode.scrollWidth === streamNode.clientWidth && bubble.right <= stream.right,
      after:messagesNode.querySelectorAll('h2').length,
      mutations,
    };
  });
  assert.deepEqual(result.originals, diagrams);
  assert.deepEqual(result.fallbackOpen, [missing,missing,true,true]);
  assert.equal(result.mutations, 0);
  assert.equal(result.messagesFit, true);
  assert.equal(result.after, 8);
  assert.deepEqual(result.images.map(Boolean), [!missing,!missing,false,false]);
  assert.ok(result.scrolls.every(Boolean));
  if (!missing) {
    await page.evaluate(() => {
      getSelection().removeAllRanges();
      const next = {...diagramMessages[0],id:525};
      renderMessages([next,...Array.from({length:30}, (_, index) => ({
        ...diagramMessages[4], id:550+index, content:'Extra row',
      }))]);
      streamNode.scrollTop = streamNode.scrollHeight;
    });
    await page.waitForFunction(() => document.querySelector('.reply-diagram'));
    assert.equal(await page.evaluate(() => streamNode.scrollHeight - streamNode.clientHeight - streamNode.scrollTop), 0);
    const lateReply = page.waitForEvent('console', {predicate:message => message.text() === 'late diagram received'});
    await page.evaluate(async () => {
      const pending = {...diagramMessages[0],id:530};
      window.addEventListener('message', event => {
        if (event.data?.id === 6 && event.data.image) console.log('late diagram received');
      });
      renderMessages([pending]);
      await Promise.resolve();
      await Promise.resolve();
      window.removedDiagram = messagesNode.querySelector('.reply-code');
      conversationNode.add(new Option('Other conversation', 'other'));
      conversationNode.value = 'other';
      conversationNode.dispatchEvent(new Event('change'));
    });
    await lateReply;
    assert.equal(await page.evaluate(() => removedDiagram.querySelector('.reply-diagram')), null);
    assert.equal(await page.locator('.reply-diagram').count(), 0);
  }
  assert.deepEqual(external, []);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({width,missing,diagramWidths:result.images,external}));
  await page.close();
}

async function checkRetry(browser, failure, recoverWithNewMessage = false) {
  const page = await browser.newPage({viewport:{width:1050,height:800},serviceWorkers:'block'});
  const errors = [], external = [];
  const failedAttempts = failure === '404' && !recoverWithNewMessage ? 2 : 1;
  let frames = 0, scripts = 0, failureNotice;
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== 'http://fixture.test') {
      external.push(url.href);
      return route.abort();
    }
    if (url.pathname === '/') return route.fulfill({contentType:'text/html',body:html});
    if (url.pathname === '/mermaid/frame.html') {
      frames++;
      if (failure === 'timeout' && frames === 1) {
        await route.fulfill({contentType:'text/html',body:'<!doctype html><title>No renderer ready</title>'});
        failureNotice();
        return;
      }
    }
    if (url.pathname.startsWith('/mermaid/')) {
      if (url.pathname.endsWith('.min.js')) {
        scripts++;
        if (frames <= failedAttempts) {
          await route.fulfill({status:404});
          failureNotice();
          return;
        }
      }
      return route.fulfill({path:path.join(root, 'workbench/web', url.pathname)});
    }
    return route.fulfill({json:{}});
  });
  await page.clock.install();
  await page.goto('http://fixture.test/');
  let reachedFailure = new Promise(resolve => { failureNotice = resolve; });
  await page.evaluate(fence => {
    const source = 'flowchart TD\nA --> B\n';
    window.retryMessages = [610,611].map(id => ({
      id, source:'workbench', sender_id:'codex', recipient_id:'user', status:'completed',
      content:'## Before retry\n' + fence + 'mermaid\n' + source + fence + '\n## After retry',
    }));
    renderMessages(retryMessages);
  }, fence);
  for (let attempt = 1; attempt <= failedAttempts; attempt++) {
    await reachedFailure;
    await page.clock.fastForward(5100);
    await page.waitForFunction(() => [...messagesNode.querySelectorAll('button')]
      .filter(button => button.textContent === '重试渲染' && !button.disabled).length === 2);
    assert.equal(frames, attempt, 'concurrent diagrams share one renderer loading attempt');
    assert.equal(await page.locator('.reply-diagram img').count(), 0);
    assert.equal(await page.locator('[data-part=body] h2').count(), 4);
    assert.deepEqual(await page.locator('.reply-code pre code').allTextContents(),
      ['flowchart TD\nA --> B\n','flowchart TD\nA --> B\n']);
    await page.clock.fastForward(15000);
    assert.equal(frames, attempt, 'a failed renderer does not retry itself forever');
    if (attempt < failedAttempts) {
      reachedFailure = new Promise(resolve => { failureNotice = resolve; });
      await page.evaluate(() => [...messagesNode.querySelectorAll('button')]
        .filter(button => button.textContent === '重试渲染').forEach(button => button.click()));
    }
  }
  await page.evaluate(({switchConversation, recoverWithNewMessage}) => {
    window.previousRetryBlock = messagesNode.querySelector('.reply-code');
    if (recoverWithNewMessage) {
      renderMessages([...retryMessages, ...retryMessages.map(message => ({...message,id:message.id + 20}))]);
    } else {
      [...messagesNode.querySelectorAll('button')]
        .filter(button => button.textContent === '重试渲染').forEach(button => button.click());
    }
    if (switchConversation && !recoverWithNewMessage) {
      conversationNode.add(new Option('Other conversation', 'other'));
      conversationNode.value = 'other';
      conversationNode.dispatchEvent(new Event('change'));
      renderMessages(retryMessages.map(message => ({...message,id:message.id + 10})));
    }
  }, {switchConversation:failure === '404',recoverWithNewMessage});
  await page.waitForFunction(() => document.querySelectorAll('.reply-diagram img').length === 2,
    null, {timeout:12000});
  assert.equal(frames, failedAttempts + 1, 'retrying or newly arriving diagrams share the recovered renderer');
  assert.equal(scripts, failure === '404' ? failedAttempts + 1 : 1);
  assert.equal(await page.getByRole('button', {name:'重试渲染',exact:true}).count(), recoverWithNewMessage ? 2 : 0);
  assert.equal(await page.locator('[data-part=body] h2').count(), recoverWithNewMessage ? 8 : 4);
  if (recoverWithNewMessage) {
    assert.equal(await page.evaluate(() => previousRetryBlock.isConnected), true);
    assert.equal(await page.locator('[data-message-key="workbench:630"] .reply-diagram img').count(), 1);
    assert.equal(await page.locator('[data-message-key="workbench:631"] .reply-diagram img').count(), 1);
    assert.equal(await page.evaluate(() => previousRetryBlock.querySelector('.reply-diagram img')), null);
  } else if (failure === '404') {
    assert.equal(await page.evaluate(() => previousRetryBlock.isConnected), false);
    assert.equal(await page.evaluate(() => previousRetryBlock.querySelector('.reply-diagram img')), null);
    assert.equal(await page.locator('[data-message-key="workbench:620"]').count(), 1);
  }
  assert.deepEqual(external, []);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({retry:failure,recoverWithNewMessage,frames,scripts,external}));
  await page.close();
}

async function main() {
  assert.ok(diagrams.every(Boolean));
  const browser = await chromium.launch({executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
  try {
    for (const [width, missing] of [[390, false], [1440, false], [390, true]]) {
      await check(browser, width, missing);
    }
    for (const failure of ['404','timeout']) await checkRetry(browser, failure);
    await checkRetry(browser, '404', true);
  } finally {
    await browser.close();
  }
}
main().catch(error => {console.error(error);process.exitCode=1;});
