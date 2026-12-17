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
    setTimeout: (callback, delay, ...args) => timers.push({callback, delay: Math.round(delay), args}),
    clock: {generation: 1, started: {a: 1}}, observeGeneration() {},
  };
  vm.runInNewContext(code, runtime);
  vm.runInNewContext('labelStarted = clock.started', runtime);  // as if /status had answered
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const answer = async (state, x, ok = true) => {
    const headers = {'X-Preview-State': state, 'X-Pointer-X': x, 'X-Pointer-Y': x, ETag: 'same',
                     'X-Clock': JSON.stringify(runtime.clock)};
    requests.findLast(request => request.path === '/preview/a')
      .resolve({ok, headers:{get: key => headers[key]}, blob: async () => ({})});
    await settle();
  };
  const retry = async () => {  // fire the retry the page scheduled itself
    const {callback, args} = timers.at(-1);
    callback(...args);
    await settle();
  };
  const delays = () => timers.map(timer => timer.delay);
  await settle();  // /status stays unanswered throughout
  assert.deepEqual(requests.map(request => request.path), ['/preview/a', '/preview/b', '/status']);
  await answer('working', '0.25');
  assert.deepEqual([pointer.transform, name.transform], ['translate(25%,25%)', 'translate(0px,0px)']);
  await retry();
  await answer('working', '0.875');
  assert.deepEqual([pointer.transform, name.transform],
    ['translate(87.5%,87.5%)', 'translate(calc(-100% - 40px),calc(-100% - 22px))']);
  assert.deepEqual([decodes.length, swapped.length, delays()], [1, 0, [42, 42]]);
  decodes[0].reject(new Error('broken frame'));
  await settle();
  await retry();
  await answer('working', '0.5');
  decodes[1].resolve();
  await settle();
  assert.deepEqual([swapped.map(frame => frame.id), revoked.length, delays()[2]], [['img-a'], 2, 42]);
  await retry();
  await answer('done', '0.5');
  assert.deepEqual([decodes.length, delays()[3]], [2, 250]);
  await retry();
  await answer('working', '0.5', false);
  runtime.document.hidden = true;
  await retry();
  assert.deepEqual([requests.length, delays().slice(4)], [7, [500, 500]]);
  runtime.document.hidden = false;
  await retry();
  await answer('working', '0.5');
  assert.deepEqual([requests.length, requests.at(-1).path, delays().slice(6)], [8, '/preview/a', [42]]);
  assert.ok(timers.every(timer => timer.callback === runtime.preview && timer.args.join() === 'a'));
});

test('previews leave the stop clock to /status and draw a new run only after it updates', async () => {
  const source = readFileSync('agent_eyes/server.py', 'utf8');
  const code = source.slice(source.indexOf('function movePointer('), source.indexOf('</script>'));
  const requests = [], decodes = [], swapped = [], observed = [], elements = {}, decision = {hidden: true};
  const runtime = {
    AbortSignal, performance: {now: () => 0}, labels: {working: 'Working'}, activeDecision: null, showEvents() {}, reply: {},
    document: {hidden: false, querySelector: () => decision, getElementById: id => elements[id] ??= (
      {id, style: {}, lastElementChild: {style: {}}, replaceWith: frame => swapped.push(frame.src)})},
    Image: class { decode() { return new Promise(resolve => decodes.push(resolve)); } },
    URL: {createObjectURL: blob => blob, revokeObjectURL() {}},
    fetch: path => new Promise((resolve, reject) => requests.push({path, resolve, reject})),
    setTimeout() {},
    clock: {generation: 1, started: {a: 1, b: 1}},
    observeGeneration: value => {
      observed.push(value.generation);
      if (value.generation > runtime.clock.generation) runtime.clock = value;
    },
  };
  vm.runInNewContext(code, runtime);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const respond = async (tag, x, clock) => {
    runtime.preview('a');
    await settle();
    const headers = {'X-Preview-State': 'working', 'X-Pointer-X': x, 'X-Pointer-Y': x, ETag: tag,
                     'X-Clock': JSON.stringify(clock)};
    requests.at(-1).resolve({ok: true, headers: {get: key => headers[key]}, blob: async () => tag});
    await settle();
  };
  const workers = {a: {status: 'working'}, b: {status: 'working'}, c: {status: 'idle', pointer: {x: 0, y: 0}}};
  const restarted = {generation: 6, started: {a: 6, b: 5}};
  await settle();
  const first = {generation: 1, started: {a: 1, b: 1}}, firstHeaders = {'X-Clock': JSON.stringify(first), ETag: 'early'};
  requests[0].resolve({ok: true, headers: {get: key => firstHeaders[key]}, blob: async () => 'early'});
  await settle();  // the first frame waits for the delayed initial /status
  assert.deepEqual([requests.length, decodes.length], [3, 0]);
  requests[2].resolve({json: async () => ({...first, decision_id: null, events: [],
    workers: {...workers, a: {status: 'idle'}, b: {status: 'idle'}}})});
  await settle();
  decodes.shift()();
  await settle();
  await respond('old', '0.25', {generation: 5, started: {a: 1, b: 5}});  // B restarted, unseen by the page
  assert.deepEqual([observed, runtime.clock.generation, requests.length, decodes.length, swapped], [[1], 1, 4, 1, ['early']]);
  runtime.clock = restarted;  // a voice reply advances the clock before /status shows the new labels
  await respond('lost', '0.5', restarted);  // fetches /status for the new run's labels
  decodes.shift()();  // the earlier run's frame finishes decoding before /status answers
  await settle();
  assert.equal(requests.at(-1).path, '/status');
  requests.at(-1).reject(new Error('status timed out'));
  await settle();
  assert.deepEqual([requests.length, swapped, runtime.clock.generation, decodes.length], [6, ['early'], 6, 0]);
  await respond('new', '0.75', restarted);
  assert.deepEqual([requests.length, requests.at(-1).path, elements['st-b'].textContent, elements['ptr-a'].style.transform],
    [8, '/status', 'idle', 'translate(25%,25%)']);
  requests.at(-1).resolve({json: async () => ({...restarted, decision_id: 'd1', events: [], workers})});
  await settle();
  assert.deepEqual([observed, decision.hidden, elements['st-b'].textContent, elements['ptr-a'].style.transform],
    [[1, 6], false, 'Working', 'translate(75%,75%)']);
  decodes.shift()();
  await settle();
  assert.deepEqual(swapped, ['early', 'new']);
  await respond('stale', '0.1', {generation: 6, started: {a: 1, b: 5}});
  assert.deepEqual([elements['ptr-a'].style.transform, decodes.length], ['translate(75%,75%)', 0]);
});

test('a restart drops queued and unread speech from the previous run but keeps the log', async () => {
  const {runtime} = await utterances(0);
  const spoken = [], log = [], result = (id, slot, text) => ({id, slot, kind: 'result', t: '', text});
  Object.assign(runtime, {SLOTS: {a: {name: 'A'}, b: {name: 'B'}}, say: text => spoken.push(text)});
  runtime.document.querySelector = () => ({replaceChildren: (...rows) => log.push(rows.length)});
  runtime.showEvents([result(1, 'a', 'Stopped')]);  // queued, not yet finished
  runtime.observeGeneration({session: 0, generation: 1, barrier: 0, event_floor: {a: 1, b: 2}});
  runtime.showEvents([result(1, 'a', 'Stopped'), result(2, 'b', 'Stopped'), result(3, 'a', 'Done')]);
  assert.deepEqual([spoken, log], [['A. Stopped', 'A. Done'], [1, 3]]);
});

test('a new run hides the previous image until its first frame decodes', async () => {
  let source = readFileSync('agent_eyes/server.py', 'utf8'), elements = {}, decodes = [], started;
  const runtime = {
    AbortSignal, labels: {}, activeDecision: null, clock: {generation: 0, started: {a: 1, b: 1}}, observeGeneration() {}, showEvents() {}, setTimeout() {},
    document: {hidden: true, querySelector: () => ({}), getElementById: id => elements[id] ??= (
      {id, style: {}, lastElementChild: {style: {}}, replaceWith: frame => { elements[id] = frame; }})},
    fetch: async () => ({json: async () => ({generation: 0, started, events: [], workers: {c: {pointer: {x: 0, y: 0}}}})}),
    Image: class { style = {}; decode() { return new Promise((resolve, reject) => decodes.push([resolve, reject])); }
      replaceWith(frame) { elements[this.id] = frame; } },
    URL: {createObjectURL: () => '', revokeObjectURL() {}},
  };
  vm.runInNewContext(source.slice(source.indexOf('function movePointer('), source.indexOf("preview('a');")), runtime);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const decode = async (start, outcome) => { runtime.showFrame('a', 'same', null, start); await settle(); decodes.shift()[outcome](); await settle(); };
  started = {a: 1, b: 1}; await runtime.refresh(); await decode(1, 0);
  const old = elements['img-a'];
  runtime.onTaskClock(started = {a: 2, b: 1}); assert.equal(old.style.visibility, 'hidden');  // /voice start before /status
  await runtime.refresh(); await decode(2, 1);  // a failed decode keeps it hidden
  assert.deepEqual([elements['img-a'], old.style.visibility], [old, 'hidden']);
  await decode(2, 0); assert.deepEqual([elements['img-a'] !== old, elements['img-a'].style.visibility], [true, undefined]);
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

test('a /voice start from the real call hides the old preview before /status', async () => {
  const {runtime} = await utterances(0);
  const source = readFileSync('agent_eyes/server.py', 'utf8'), paths = [];
  const elements = {'img-a': {style: {}}, 'img-b': {style: {}}};
  const [oldA, oldB] = [elements['img-a'], elements['img-b']];
  runtime.document.getElementById = id => elements[id];
  vm.runInNewContext(source.slice(source.indexOf('function movePointer('), source.indexOf("preview('a');")), runtime);
  vm.runInNewContext('clock.started = {a: 1, b: 1}; clock.generation = 1', runtime);
  runtime.fetch = async path => {
    paths.push(path);
    return {ok: true, json: async () => ({ok: true, reply: 'Started', session: 0, generation: 2, barrier: 0, started: {a: 2, b: 1}})};
  };
  runtime.say = () => {};
  await runtime.command('report');
  assert.deepEqual(paths, ['/voice']);
  assert.deepEqual([elements['img-a'], oldA.style.visibility], [oldA, 'hidden']);
  assert.deepEqual([elements['img-b'], oldB.style], [oldB, {}]);
  assert.deepEqual(vm.runInNewContext('clock.started', runtime), {a: 2, b: 1});
});
