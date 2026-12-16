const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

async function twoUtterances() {
  const commands = [];
  const processor = {};
  const phone = {prepend() {}};
  const recognitions = [];
  const runtime = {
    Blob,
    labels: {},
    window: {addEventListener() {}},
    document: {
      documentElement: {lang: 'ja'},
      querySelector: () => phone,
      createElement: () => ({}),
    },
    navigator: {mediaDevices: {getUserMedia: async () => ({})}},
    AudioContext: class {
      resume() {}
      createMediaStreamSource() { return {connect() {}}; }
      createScriptProcessor() { return Object.assign(processor, {connect() {}}); }
    },
    async fetch(path, {body}) {
      if (path === '/listen') return new Promise(resolve => recognitions.push(
        text => resolve({ok:true, json:async () => ({text})})));
      if (path === '/voice') commands.push(JSON.parse(body).text);
      const stopped = ['stop', '全停止', 'stop all', '全部止めて。', 'please stop all', 'stop all please', '全部、止めて', '全停止！'].includes(commands.at(-1));
      return {ok:true, json:async () => ({ok:true, reply:'ok', generation:Number(stopped)})};
    },
  };
  vm.runInNewContext(readFileSync('agent_eyes/call.js','utf8'), runtime);
  await phone.onclick();
  for (let i=0; i<2; i++) {
    for (let j=0; j<12; j++) {
      await processor.onaudioprocess({inputBuffer:{getChannelData:()=>[j ? 0 : 1]}});
    }
  }
  return {commands, recognitions, runtime};
}

test('emergency stop discards commands still being transcribed', async () => {
  const {commands, recognitions, runtime} = await twoUtterances();
  await runtime.command('stop');
  recognitions[0]('デモ開始');
  recognitions[1]('report');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(commands, ['stop']);
});

test('a second utterance cannot discard a pending stop', async () => {
  const {commands, recognitions} = await twoUtterances();
  recognitions[1]('status');
  recognitions[0]('stop A');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(commands, ['stop A', 'status']);
});

test('a slow status request must finish before the next poll', async () => {
  const source = readFileSync('agent_eyes/server.py', 'utf8');
  const poll = source.slice(source.indexOf('async function poll()'), source.indexOf('</script>'));
  let complete;
  const scheduled = [];
  vm.runInNewContext(poll, {
    refresh: () => new Promise(resolve => { complete = resolve; }),
    setTimeout: callback => scheduled.push(callback),
  });
  assert.equal(scheduled.length, 0);
  complete();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(scheduled.length, 1);
});

test('a narrower or negated request preserves a pending global stop', async () => {
  for (const text of ['Bを一時停止', 'stop B', '全部止めないで']) {
    const {commands, recognitions, runtime} = await twoUtterances();
    await runtime.command(text);
    recognitions[0]('stop all');
    recognitions[1]('status');
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(commands, [text, 'stop all']);
  }
});

test('typed global stops discard pending start requests', async () => {
  for (const text of ['全停止！', '全停止', 'stop all', '全部止めて。', 'please stop all', 'stop all please', '全部、止めて']) {
    const {commands, recognitions, runtime} = await twoUtterances();
    await runtime.command(text);
    recognitions[0]('report');
    recognitions[1]('demo');
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(commands, [text]);
  }
});
