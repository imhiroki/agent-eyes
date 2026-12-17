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
    AbortSignal, Blob,
    labels: {stopped:'Stopped'},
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

test('previews keep polling through slow or broken frames and rest while hidden', async () => {
  const source = readFileSync('agent_eyes/server.py', 'utf8');
  const code = source.slice(source.indexOf('function movePointer('), source.indexOf('</script>'));
  const timers = [], requests = [], decodes = [], swapped = [], revoked = [], pointer = {}, name = {};
  const runtime = {
    AbortSignal, performance: {now: () => 0},
    document: {hidden: false, getElementById: id => (
      {id, style: pointer, lastElementChild: {style: name}, replaceWith: frame => swapped.push(frame)})},
    Image: class { decode() { return new Promise((resolve, reject) => decodes.push({resolve, reject})); } },
    URL: {createObjectURL: () => 'blob:1', revokeObjectURL: url => revoked.push(url)},
    fetch: path => new Promise(resolve => requests.push({path, resolve})),
    setTimeout: (callback, delay) => timers.push(Math.round(delay)),
  };
  vm.runInNewContext(code, runtime);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const poll = async (state, x, ok = true) => {
    const headers = {'X-Preview-State': state, 'X-Pointer-X': x, 'X-Pointer-Y': x, ETag: 'same'};
    runtime.preview('a');
    await settle();
    requests.at(-1).resolve({ok, headers:{get: key => headers[key]}, blob: async () => ({})});
    await settle();
  };
  await settle();  // /status stays unanswered throughout
  assert.deepEqual(requests.map(request => request.path), ['/preview/a', '/preview/b', '/status']);
  await poll('working', '0.25');
  assert.deepEqual([pointer.transform, name.transform], ['translate(25%,25%)', 'translate(0px,0px)']);
  await poll('working', '0.875');
  assert.deepEqual([pointer.transform, name.transform],
    ['translate(87.5%,87.5%)', 'translate(calc(-100% - 40px),calc(-100% - 22px))']);
  assert.deepEqual([decodes.length, swapped.length, timers], [1, 0, [42, 42]]);
  decodes[0].reject(new Error('broken frame'));
  await settle();
  await poll('working', '0.5');
  decodes[1].resolve();
  await settle();
  assert.deepEqual([swapped.map(frame => frame.id), revoked.length, timers[2]], [['img-a'], 2, 42]);
  await poll('done', '0.5');
  assert.deepEqual([decodes.length, timers[3]], [2, 250]);
  await poll('working', '0.5', false);
  runtime.document.hidden = true;
  runtime.preview('a');
  await settle();
  assert.deepEqual([requests.length, timers.slice(4)], [8, [500, 500]]);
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

test('voice replies include only a heard, unchanged decision', async () => {
  for (const mode of ['heard', 'interrupted', 'replaced']) {
    const {runtime, recognitions, processor} = await utterances(0);
    vm.runInNewContext("activeDecision = 'request'", runtime);
    if (mode !== 'interrupted') vm.runInNewContext("spokenDecision = 'request'", runtime);
    for (let j=0; j<12; j++) {
      await processor.onaudioprocess({inputBuffer:{getChannelData:()=>[j ? 0 : 1]}});
    }
    if (mode === 'replaced') vm.runInNewContext("activeDecision = 'replacement'", runtime);
    const requests = [];
    runtime.fetch = async (path, {body}) => {
      if (path === '/voice') requests.push(JSON.parse(body));
      return {ok:false};
    };
    recognitions[0]('yes');
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(requests[0].decision_id, mode === 'heard' ? 'request' : null);
  }
});

test('a remote stop releases the old reply queue for new decisions', async () => {
  const {runtime} = await utterances(0);
  const messages = [];
  runtime.document.querySelector = () => ({replaceChildren() {}, prepend() {}});
  runtime.labels.decision = 'Approve?';
  runtime.say = message => messages.push(message);
  runtime.fetch = () => new Promise(() => {});
  runtime.command('status');
  runtime.observeGeneration({session:0, generation:1, barrier:1});
  vm.runInNewContext("activeDecision = 'new'; showEvents([])", runtime);
  assert.deepEqual(messages, ['C. Approve?']);
});

test('own stop acknowledgement precedes results even if another worker pauses', async () => {
  const {runtime} = await utterances(0);
  const messages = [];
  runtime.say = text => messages.push(text);
  runtime.document.querySelector = () => ({replaceChildren() {}});
  runtime.SLOTS = {a:{name:'A'}};
  let finish, origin;
  runtime.fetch = (path, {body}) => new Promise(resolve => {
    const request = JSON.parse(body);
    origin = [request.client, request.sequence];
    finish = resolve;
  });
  vm.runInNewContext("context = null; AudioContext = class { constructor() { throw Error() } }", runtime);
  const stop = runtime.command('stop all');
  const result = {ok:true, session:0, generation:1, barrier:1, stopped_all:true, reply:'Stopped', stop_origin:origin};
  const events = [{id:1, kind:'result', slot:'a', text:'Done'}];
  runtime.observeGeneration({...result, generation:0.5, barrier:0.5, stop_origin:['other',1]});
  runtime.observeGeneration({...result, generation:2});
  runtime.showEvents(events);
  assert.deepEqual(messages, ['Stopped', 'A. Done']);
  finish({ok:true, json:async () => result});
  await stop;
  runtime.showEvents(events);
  assert.deepEqual(messages, ['Stopped', 'A. Done']);
});

test('a second recording does not suppress the global stop response', async () => {
  for (const poll of [true, false]) for (const reverse of [true, false]) {
    const {runtime, recognitions} = await utterances(2);
    const spoken = [];
    runtime.say = text => spoken.push(text);
    runtime.fetch = async (_, {body}) => {
      const {client, sequence, text} = JSON.parse(body);
      if (text === 'stop A') return {ok:true, json:async () => ({ok:false,session:0,generation:1,barrier:1})};
      const result = {ok:true, session:0, generation:1, barrier:1, stopped_all:true, reply:'Stopped', stop_origin:[client,sequence]};
      if (poll) runtime.observeGeneration(result);
      return {ok:true, json:async () => result};
    };
    recognitions[reverse ? 1 : 0]('stop all');
    recognitions[reverse ? 0 : 1](reverse ? 'stop A' : 'status');
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(spoken, ['Stopped']);
  }
});

test('a rejected command reports failure across a new barrier', async () => {
  const {runtime} = await utterances(0);
  runtime.labels.failed = 'Failed';
  runtime.fetch = async () => ({ok:true, json:async () => ({ok:false,session:0,generation:1,barrier:1})});
  const pending = runtime.command('report');
  runtime.observeGeneration({session:0,generation:1,barrier:1});
  await pending;
  assert.equal(vm.runInNewContext('reply.textContent', runtime), 'Failed');
});

test('late stop replies and stale failures cannot replace a newer result', async () => {
  for (const stopped of [true, false]) {
    const {runtime} = await utterances(0);
    runtime.say = () => {};
    let finish;
    const clock = {session:0, generation:+stopped, barrier:+stopped};
    runtime.fetch = (_, {body}) => new Promise((resolve, reject) => {
      const {client, sequence} = JSON.parse(body);
      if (stopped) clock.stop_origin = [client, sequence];
      finish = () => stopped ? resolve({ok:true, json:async () => ({...clock, ok:true, stopped_all:true, reply:'Stopped'})}) : reject(Error());
    });
    const pending = runtime.command(stopped ? 'stop all' : 'status');
    runtime.observeGeneration(clock);
    runtime.fetch = async () => ({ok:true, json:async () => ({...clock, ok:true, generation:2, reply:'Started'})});
    await runtime.command('report');
    finish();
    await pending;
    assert.equal(vm.runInNewContext('reply.textContent', runtime), 'Started');
  }
});

test('a spoken stop announces its actual scope once, whichever response arrives first', async () => {
  for (const first of ['reply', 'poll', 'other']) {
    const {runtime, recognitions} = await utterances(1);
    runtime.labels.later_stop = 'Later';
    const spoken = [];
    runtime.say = text => spoken.push(text);
    runtime.fetch = async (_, {body}) => {
      const {client, sequence} = JSON.parse(body);
      const result = {ok:true, session:0, generation:1, barrier:1, stopped_all:true,
        stop_reply:'A Stopped. B Working', stop_origin:[client,sequence]};
      if (first === 'poll') runtime.observeGeneration(result);
      if (first === 'other') runtime.observeGeneration({...result, generation:2, barrier:2, stop_reply:'C Stopped', stop_origin:['other',1]});
      return {ok:true, json:async () => result};
    };
    recognitions[0]('stop all');
    await new Promise(resolve => setImmediate(resolve));
    // A later stop all makes the per-agent status out of date.
    assert.deepEqual(spoken, [first === 'other' ? 'Later' : 'A Stopped. B Working'], first);
  }
});

test('a stop result that arrives after newer work started is worded as history', async () => {
  const history = 'Earlier: A Stopped. New work.';
  for (const path of ['direct', 'poll', 'capture']) {
    const {runtime, recognitions, processor} = await utterances(path === 'capture' ? 0 : 1);
    Object.assign(runtime.labels, {earlier_stop: 'Earlier: {text}. New work.', later_stop: 'Later'});
    const spoken = [];
    runtime.say = text => spoken.push(text);
    const shown = () => vm.runInNewContext('reply.textContent', runtime);
    const stop = {ok:true, session:0, generation:1, barrier:1, stopped_all:true, stop_reply:'A Stopped', started:{a:0}};
    const restarted = {generation:3, started:{a:3}};
    if (path === 'capture') {
      const sample = x => processor.onaudioprocess({inputBuffer:{getChannelData:()=>[x]}});
      await sample(1);
      stop.stop_origin = vm.runInNewContext('[client,sequence]', runtime);
      runtime.observeGeneration(stop);
      runtime.observeGeneration({...stop, ...restarted});
      for (let i=0; i<11; i++) await sample(0);
      assert.deepEqual(spoken, [history]);
      continue;
    }
    let finish;
    runtime.fetch = (_, {body}) => new Promise(resolve => {
      const {client, sequence} = JSON.parse(body);
      stop.stop_origin = [client, sequence];
      finish = () => resolve({ok:true, json:async () => stop});
    });
    recognitions[0]('stop all');
    await new Promise(resolve => setImmediate(resolve));
    if (path === 'poll') {
      runtime.observeGeneration({...stop, ...restarted});
      assert.equal(shown(), history);
    } else {
      runtime.observeGeneration({...stop, generation:2, barrier:2, stop_origin:['other',1]});
      runtime.fetch = async () => ({ok:true, json:async () => ({...restarted, ok:true, session:0, barrier:2, reply:'Started A'})});
      await runtime.command('report');
      assert.equal(shown(), 'Started A');
    }
    finish();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(spoken, path === 'poll' ? [history] : ['Started A', 'Later']);
    assert.equal(shown(), path === 'poll' ? history : 'Started A');
  }
});

test('a late rejected stop keeps the reply to newer work', async () => {
  for (const restarted of [true, false]) {
    const {runtime, recognitions} = await utterances(1);
    Object.assign(runtime.labels, {nothing_to_stop: 'Nothing left', earlier_stop: 'Earlier: {text}. New work.'});
    const spoken = [];
    runtime.say = text => spoken.push(text);
    const state = {session:0, generation:1, barrier:1, started:{a:0}};
    let finish;
    runtime.fetch = () => new Promise(resolve => {
      finish = () => resolve({ok:true, json:async () => ({...state, ok:false, reply:'Nothing left'})});
    });
    recognitions[0]('stop all');
    await new Promise(resolve => setImmediate(resolve));
    runtime.observeGeneration({...state, stop_origin:['other',1]});
    if (restarted) {
      // The server may reject the stop after the newer start, so its generation already includes it.
      Object.assign(state, {generation:2, started:{a:2}});
      runtime.fetch = async () => ({ok:true, json:async () => ({...state, ok:true, reply:'Started A'})});
      await runtime.command('report');
    }
    finish();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(spoken, restarted ? ['Started A', 'Earlier: Nothing left. New work.'] : ['Nothing left']);
    assert.equal(vm.runInNewContext('reply.textContent', runtime), restarted ? 'Started A' : 'Nothing left');
  }
});

test('spoken commands carry the time of the first loud callback', async () => {
  const {runtime, recognitions, processor} = await utterances(0);
  let now = 0;
  runtime.window.performance = {timeOrigin: 1000, now: () => now};
  for (now of [5.25, 50]) {
    for (let j=0; j<12; j++, now++) await processor.onaudioprocess({inputBuffer:{getChannelData:()=>[j ? 0 : 1]}});
  }
  const requests = [];
  runtime.fetch = async (_, {body}) => requests.push(JSON.parse(body)) && {ok:false};
  recognitions[0]('stop all');
  recognitions[1]('status');
  await new Promise(resolve => setImmediate(resolve));
  await runtime.command('stop all');
  assert.deepEqual(requests.map(request => request.onset), [1005.25, 1050, undefined]);
});

test('a stop seen during speech drops pending commands but not a stop spoken after it', async () => {
  // A spoken stop carries its reply and a manual one its time; a manual stop without a time counts as later.
  for (const [stop, sent] of [[{stop_reply:'A Stopped'}, ['stop all']], [{manual_stop:1}, ['stop all']],
    [{manual_stop:Date.now() + 1e6}, []], [{}, []]]) {
    for (const duringCapture of [true, false]) {
      const {commands, runtime, recognitions, processor} = await utterances(duringCapture ? 0 : 2);
      const sample = x => processor.onaudioprocess({inputBuffer:{getChannelData:()=>[x]}});
      if (duringCapture) await sample(1);
      runtime.observeGeneration({session:0, generation:1, barrier:1, stop_origin:['other',1], ...stop});
      if (duringCapture) for (let j=0; j<11; j++) await sample(0);
      else recognitions[1]('report');
      recognitions[0]?.('stop all');
      await new Promise(resolve => setImmediate(resolve));
      assert.deepEqual(commands, sent, JSON.stringify(stop));
      assert.equal(vm.runInNewContext('recognizing', runtime), 0);
    }
  }
});

test('a stop result is worded again, in its place, when new work starts before it is spoken', async () => {
  // Without audio the local voice speaks instead; with audio the stop is synthesized again.
  for (const audio of [undefined, 'audio']) {
    const {runtime} = await utterances(0);
    runtime.labels.earlier_stop = 'Earlier: {text}';
    const rows = [], requests = [];
    runtime.document.querySelector('#history').prepend = row => rows.push(row.textContent);
    vm.runInNewContext('context.decodeAudioData = async () => ({})', runtime);
    let synthesized;
    runtime.fetch = (path, {body} = {}) => path === 'audio' ? {arrayBuffer: async () => null} : new Promise(resolve => {
      const first = requests.push(JSON.parse(body).text) === 1;
      const reply = () => resolve({ok:true, json:async () => ({audio: first ? audio : undefined})});
      if (first) synthesized = reply;
      else reply();
    });
    const stop = {session:0, generation:1, barrier:1, stop_reply:'A Stopped', started:{a:0}};
    runtime.observeGeneration({...stop, stop_origin:vm.runInNewContext('[client,sequence]', runtime)});
    await new Promise(resolve => setImmediate(resolve));
    runtime.observeGeneration({...stop, generation:2, started:{a:2}});
    vm.runInNewContext("activeDecision = 'd'; pendingSpeech.set('d', {kind:'decision', decision_id:'d'}); say('Approve?', 'd')", runtime);
    synthesized();
    for (let i=0; i<5; i++) await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(rows, ['Earlier: A Stopped', 'Approve?']);
    assert.deepEqual(requests, audio ? ['A Stopped', 'Earlier: A Stopped', 'Approve?'] : ['A Stopped', 'Approve?']);
  }
});

test('a stop observed while recording is spoken after capture', async () => {
  const {runtime, processor} = await utterances(0);
  const spoken = [];
  runtime.say = text => spoken.push(text);
  const sample = x => processor.onaudioprocess({inputBuffer:{getChannelData:()=>[x]}});
  await sample(1);
  runtime.observeGeneration({session:0,generation:1,barrier:1,stop_origin:vm.runInNewContext('[client,sequence]',runtime)});
  assert.deepEqual(spoken, []);
  for (let i=0; i<11; i++) await sample(0);
  assert.deepEqual(spoken, ['Stopped']);
});
