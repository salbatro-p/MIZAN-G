/* Node 24+ strips the source types; no duplicate implementation or dependencies. */
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import {checkStatus, defaults, elapsedSeconds, providerReady, sandboxReady, validateConfig} from '../web/src/types.ts';
import {api} from '../web/src/api.ts';

const image = `python@sha256:${'a'.repeat(64)}`;
const health = {
  real_provider: {available: true, model: 'model-a', endpoint: 'http://127.0.0.1:8001/v1'},
  sandbox: {available: true, image},
};
const config = {...defaults, provider: 'real', model: 'model-a', endpoint: 'http://127.0.0.1:8001/v1/'};
const run = {status: 'running', created_at: '2026-10-23T10:00:00Z', started_at: '2026-10-23T11:00:00Z', summary: null};
const now = Date.parse('2026-10-23T11:00:05Z');

test('model readiness belongs to exact endpoint/model; trailing slash is normalized', () => {
  assert.equal(providerReady(config, health), true);
  assert.equal(providerReady({...config, model: 'model-b'}, health), false);
  assert.equal(providerReady({...config, endpoint: 'http://127.0.0.1:8002/v1'}, health), false);
  assert.equal(providerReady(config, {...health, real_provider: {...health.real_provider, available: false}}), false);
  assert.equal(providerReady(config, null), false);
});
test('sandbox readiness belongs to the exact immutable image', () => {
  assert.equal(sandboxReady({...config, docker_image: image}, health), true);
  assert.equal(sandboxReady({...config, docker_image: image.replaceAll('a', 'b')}, health), false);
  assert.equal(sandboxReady(config, health), false);
});
test('queued time is zero and active time starts at actual worker start', () => {
  assert.equal(elapsedSeconds({...run, status: 'queued', started_at: null}, [], now), 0);
  assert.equal(elapsedSeconds(run, [], now), 5);
  assert.equal(elapsedSeconds({...run, started_at: undefined}, [{type: 'running', created_at: run.started_at}], now), 5);
  assert.equal(elapsedSeconds({...run, started_at: undefined}, [], now), null);
  assert.equal(elapsedSeconds({...run, started_at: 'invalid'}, [], now), null);
});
test('terminal durations use the recorded engine result, never queue time', () => {
  assert.equal(elapsedSeconds({...run, status: 'completed', summary: {duration_seconds: 3.25}}, [], now), 3.25);
  assert.equal(elapsedSeconds({...run, status: 'cancelled', started_at: null}, [], now), null);
});
test('legacy simulation settings import with an empty Docker image; Docker requires digest', () => {
  const legacy = {...defaults}; delete legacy.docker_image;
  assert.equal(validateConfig(legacy).docker_image, '');
  assert.equal(validateConfig({...defaults, runner: 'docker', docker_image: image}).docker_image, image);
  for (const docker_image of ['', 'python:3.12-slim', 'python@sha256:bad', `python@sha256:${'G'.repeat(64)}`]) {
    assert.throws(() => validateConfig({...defaults, runner: 'docker', docker_image}), /invalidDockerImage/);
  }
});

const validationCases = JSON.parse(readFileSync(new URL('../configs/validation-cases.json', import.meta.url), 'utf8'));
for (const example of validationCases) {
  test(`shared configuration contract: ${example.name}`, () => {
    if (!example.valid) assert.throws(() => validateConfig(example.input));
    else {
      const result = validateConfig(example.input);
      for (const [key, value] of Object.entries(example.normalized ?? {})) assert.deepEqual(result[key], value);
    }
  });
}

test('check badge uses semantic classification, never subprocess completion as success', () => {
  for (const classification of ['behavioral_failure','application_error','environment_error','no_tests','all_skipped','no_verified_tests','incomplete_report','test_inventory_changed']) {
    assert.equal(checkStatus({status:'finished',returncode:1,classification}), classification);
  }
  assert.equal(checkStatus({status:'finished',returncode:0,classification:'passed'}), 'passed');
  assert.equal(checkStatus({status:'finished',returncode:1,classification:'passed'}), 'execution_error');
  assert.equal(checkStatus({status:'finished',returncode:1}), 'execution_error');
  assert.equal(checkStatus({status:'finished',returncode:0}), 'inconclusive');
  assert.equal(checkStatus({status:'cleanup_failed',classification:'passed',returncode:0}), 'cleanup_failed');
  assert.equal(checkStatus({status:'validation_failed'}), 'validation_failed');
});

test('request deadline aborts a stalled fetch and an external abort releases it', async context => {
  const received=[];
  context.mock.method(globalThis, 'fetch', (_url, options) => new Promise((_resolve,reject) => {
    received.push(options.signal);
    const abort=()=>reject(new DOMException('Aborted','AbortError'));
    if(options.signal.aborted) abort(); else options.signal.addEventListener('abort',abort,{once:true});
  }));
  await assert.rejects(api('/health', undefined, 20), /requestTimeout/);
  assert.equal(received[0].aborted,true);
  const controller=new AbortController();
  const pending=api('/health',{signal:controller.signal},1000);
  controller.abort();
  await assert.rejects(pending,{name:'AbortError'});
  assert.equal(received[1].aborted,true);
});

test('request deadline includes a stalled response body', async context => {
  context.mock.method(globalThis, 'fetch', async (_url, options) => ({
    ok:true,
    json:()=>new Promise((_resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true})),
  }));
  await assert.rejects(api('/health', undefined, 20), /requestTimeout/);
});
