const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

async function utterances(count = 2) {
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
    navigator: {mediaDevices: {getUserMedia: async () => ({getTracks: () => []})}},
    AudioContext: class {
      resume() {}
      close() {}
      createMediaStreamSource() { return {connect() {}}; }
      createScriptProcessor() { return Object.assign(processor, {connect() {}}); }
    },
    async fetch(path, {body}) {
      if (path === '/listen') return new Promise(resolve => recognitions.push(
        text => resolve({ok:true, json:async () => ({text, urgent:["stop all","stop A"].includes(text)})})));
      if (path === '/voice') {
        const payload = JSON.parse(body);
        assert.equal(payload.defer, true);
        assert.equal(typeof payload.generation, 'number');
        commands.push(payload.text);
      }
      const stopped = ['stop', '全停止', 'stop all', '全部止めて。', 'please stop all', 'stop all please', '全部、止めて', '全停止！'].includes(commands.at(-1));
      return {ok:true, json:async () => ({ok:true, reply:'ok', session:0, generation:commands.filter(c => ["stop A","stop B"].includes(c)).length + Number(stopped), barrier:stopped ? commands.length : 0})};
    },
  };
  vm.runInNewContext(readFileSync('agent_eyes/call.js','utf8'), runtime);
  await phone.onclick();
  for (let i=0; i<count; i++) {
    for (let j=0; j<12; j++) {
      await processor.onaudioprocess({inputBuffer:{getChannelData:()=>[j ? 0 : 1]}});
    }
  }
  return {commands, recognitions, runtime, processor};
}

test('emergency stop discards commands still being transcribed', async () => {
  const {commands, recognitions, runtime} = await utterances();
  await runtime.command('stop');
  recognitions[0]('デモ開始');
  recognitions[1]('report');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(commands, ['stop']);
});

test('a second utterance cannot discard a pending stop', async () => {
  const {commands, recognitions} = await utterances();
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
    const {commands, recognitions, runtime} = await utterances();
    await runtime.command(text);
    recognitions[0]('stop all');
    recognitions[1]('status');
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(commands, [text, 'stop all']);
  }
});

test('typed global stops discard pending start requests', async () => {
  for (const text of ['全停止！', '全停止', 'stop all', '全部止めて。', 'please stop all', 'stop all please', '全部、止めて']) {
    const {commands, recognitions, runtime} = await utterances();
    await runtime.command(text);
    recognitions[0]('report');
    recognitions[1]('demo');
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(commands, [text]);
  }
});

test('a recognized emergency stop overtakes unfinished transcription', async () => {
  const {commands, recognitions} = await utterances(3);
  recognitions[2]('stop all');
  recognitions[1]('status');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(commands, ['stop all']);
  recognitions[0]('report');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(commands, ['stop all']);
});

test('urgent stop cannot let yes overtake a pending no or stop all', async () => {
  for (const first of ['no', 'stop all']) {
    const {commands, recognitions} = await utterances(3);
    recognitions[1]('stop A');
    recognitions[2]('yes');
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(commands, ['stop A']);
    recognitions[0](first);
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(commands, first === 'no' ? ['stop A', 'no', 'yes'] : ['stop A', 'stop all']);
  }
});

test('only uninterrupted speech marks the current decision as heard', async () => {
  const {runtime} = await utterances(0);
  let voice;
  runtime.document.documentElement.lang = 'en';
  runtime.SpeechSynthesisUtterance = class {};
  runtime.window.speechSynthesis = {
    getVoices: () => [{lang:'en', localService:true}],
    speak: value => { voice = value; },
    cancel() {},
  };
  for (const interrupt of [true, false]) {
    vm.runInNewContext(`
      activeDecision = 'current';
      pendingSpeech.set(1, {kind:'decision', decision_id:activeDecision});
      say('Approve?', 1);
    `, runtime);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(vm.runInNewContext('spokenDecision', runtime), null);
    if (interrupt) runtime.interrupt();
    voice.onend();
    assert.equal(vm.runInNewContext('spokenDecision', runtime), interrupt ? null : 'current');
  }
});

test('a new call announces an outstanding decision even after the event was read', async () => {
  const {runtime} = await utterances(0);
  runtime.document.querySelector = () => ({replaceChildren() {}, prepend() {}});
  runtime.labels.decision = 'Approve?';
  const messages = [];
  runtime.say = text => messages.push(text);
  vm.runInNewContext("last = 90; activeDecision = 'pending'; showEvents([]); showEvents([]);", runtime);
  assert.deepEqual(messages, ['C. Approve?']);
});

test('a silent decision does not block completion announcements', async () => {
  const {runtime} = await utterances(0);
  runtime.document.querySelector = () => ({replaceChildren() {}, prepend() {}});
  runtime.labels.decision = 'Approve?';
  runtime.SLOTS = {a:{name:'A'}};
  runtime.document.documentElement.lang = 'en';
  vm.runInNewContext("activeDecision = 'silent'; showEvents([{slot:'a', id:1, text:'Done', kind:'result'}]);", runtime);
  await new Promise(resolve => setImmediate(resolve));
  vm.runInNewContext('showEvents([])', runtime);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(vm.runInNewContext('spokenDecision', runtime), null);
  assert.equal(vm.runInNewContext('pendingSpeech.size', runtime), 0);
});

test('a new call cannot inherit an unacknowledged start', async () => {
  const {runtime} = await utterances(0);
  const requests = [];
  runtime.fetch = async (path, {body}) => {
    requests.push(JSON.parse(body));
    return new Promise(() => {});
  };
  runtime.command('report', 0);
  runtime.hangup();
  await vm.runInNewContext('phone.onclick()', runtime);
  vm.runInNewContext("command('stop A', stopGeneration)", runtime);
  assert.equal(requests.length, 2);
  assert.notEqual(requests[0].client, requests[1].client);
});

test('a fresh turn after stop all does not wait for abandoned recognition', async () => {
  const {commands, recognitions, processor} = await utterances();
  recognitions[1]('stop all');
  await new Promise(resolve => setImmediate(resolve));
  for (let j=0; j<12; j++) {
    await processor.onaudioprocess({inputBuffer:{getChannelData:()=>[j ? 0 : 1]}});
  }
  recognitions[2]('status');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(commands, ['stop all', 'status']);
  recognitions[0]('report');
});

test('stop during capture discards the old buffer without blocking announcements', async () => {
  const {runtime, processor, recognitions} = await utterances(0);
  const sample = x => processor.onaudioprocess({inputBuffer:{getChannelData:()=>[x]}});
  await sample(1);
  await runtime.command('stop all');
  for (let j=0; j<11; j++) await sample(0);
  assert.equal(recognitions.length, 0);
  assert.equal(vm.runInNewContext('recognizing', runtime), 0);
});
