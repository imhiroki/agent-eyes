const phone = document.querySelector('#phone');
const reply = document.querySelector('#reply');
let context, stream, playing, epoch = 0, last = 0, queue = Promise.resolve();
let listening = false, speaking = false, recognizing = 0;
let recognition = Promise.resolve();
let stopGeneration = 0, activeDecision = null;
const pendingSpeech = new Map();

async function post(path, body) {
  const response = await fetch(path, {method:'POST', body});
  if (!response.ok) throw Error(path);
  return response.json();
}
function interrupt() {
  epoch++;
  playing?.stop();
  window.speechSynthesis?.cancel();
  playing = null;
  queue = Promise.resolve();
  for (const event of pendingSpeech.values()) event.queued = false;
}
function record(text) {
  const row = document.createElement('div');
  row.textContent = text;
  document.querySelector('#history').prepend(row);
}
function say(text, id) {
  text = text.replace(/https?:\/\/\S{33,}/g, labels.link).slice(0,200);
  const turn = epoch;
  queue = queue.then(async () => {
    if (turn !== epoch) return;
    if (id && !pendingSpeech.has(id)) return;
    if (document.documentElement.lang === 'en') throw Error('OS speech');
    const result = await post('/say', JSON.stringify({text}));
    if (!result.audio) throw Error('Irodori');
    const data = await (await fetch(result.audio)).arrayBuffer();
    const buffer = await context.decodeAudioData(data);
    if (turn !== epoch) return;
    playing = context.createBufferSource();
    playing.buffer = buffer;
    const gain = context.createGain();
    gain.gain.value = 10 ** (gainDb / 20);
    playing.connect(gain).connect(context.destination);
    await new Promise(resolve => {
      playing.onended = resolve;
      record(text);
      pendingSpeech.delete(id);
      playing.start();
    });
  }).catch(async () => {
    if (turn !== epoch) return;
    record(text);
    pendingSpeech.delete(id);
    reply.textContent = text;
    const local = window.speechSynthesis?.getVoices().find(voice =>
      voice.localService && voice.lang.startsWith(document.documentElement.lang));
    if (!local) {
      reply.textContent += ' ' + labels.silent;
      return;
    }
    await new Promise(resolve => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.voice = local;
      utterance.lang = document.documentElement.lang;
      utterance.onend = resolve;
      utterance.onerror = () => {
        if (turn === epoch) reply.textContent += ' ' + labels.silent;
        resolve();
      };
      window.speechSynthesis.speak(utterance);
    });
  });
}
let generation = 0;
function observeGeneration(value) {
  if (value > generation) {
    generation = value;
    stopGeneration++;
    interrupt();
  }
}
async function command(text, capturedGeneration, decision = activeDecision) {
  if (!text.trim() || (capturedGeneration !== undefined && capturedGeneration !== stopGeneration)) return;
  interrupt();
  const turn = epoch;
  try {
    const payload = {text, defer:true, decision_id:decision};
    if (capturedGeneration !== undefined) payload.generation = generation;
    const result = await post('/voice', JSON.stringify(payload));
    const current = turn === epoch;
    observeGeneration(result.generation);
    if (!current || !result.ok) return;
    reply.textContent = result.reply;
    if (speaking) return;
    const playback = epoch;
    if (!context) context = new AudioContext({sampleRate:16000});
    await context.resume();
    if (!speaking && playback === epoch) say(result.reply);
  } catch {
    reply.textContent = labels.failed;
  }
}
function showEvents(events) {
  document.querySelector('#log').replaceChildren(...events.slice(-40).reverse().map(event => {
    const row = document.createElement('div');
    row.className = 'ev-' + (event.kind === 'error' ? 'error' : event.slot);
    row.textContent = event.t + ' · ' + SLOTS[event.slot].name + ' · ' + event.text;
    return row;
  }));
  if (listening && (speaking || recognizing)) return;
  const pending = events.filter(event => event.id > last);
  last = pending.at(-1)?.id ?? last;
  const priority = {decision: 0, result: 1, summary: 2, view: 3, error: 4};
  for (const event of pending.sort((a,b) => priority[a.kind] - priority[b.kind])) {
    if (!listening || event.kind === 'error') continue;
    if (event.kind === 'view' && events.some(other =>
      other.slot === event.slot && other.id > event.id)) continue;
    pendingSpeech.set(event.id, event);
  }
  for (const event of [...pendingSpeech.values()].sort((a,b) => priority[a.kind] - priority[b.kind])) {
    if (event.kind === 'decision' && document.querySelector('#decision').hidden) {
      pendingSpeech.delete(event.id);
      continue;
    }
    if (event.queued) continue;
    event.queued = true;
    say(event.slot.toUpperCase() + '. ' + event.text, event.id);
  }
}
function hangup() {
  listening = speaking = false;
  recognition = Promise.resolve();
  recognizing = 0;
  stopGeneration++;
  pendingSpeech.clear();
  interrupt();
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  context?.close();
  context = null;
  phone.textContent = labels.call;
}
phone.onclick = async () => {
  if (listening) return hangup();
  phone.disabled = true;
  try {
    context ||= new AudioContext({sampleRate:16000});
    await context.resume();
    stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}});
    const input = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(1024, 1, 1);
    let chunks = [], quiet = 0, generation, decision;
    const inputStream = stream;
    processor.onaudioprocess = async event => {
      if (!listening || inputStream !== stream) return;
      const samples = event.inputBuffer.getChannelData(0);
      const loud = samples.reduce((sum,x) => sum+x*x,0)/samples.length > .0004;
      if (!loud && !speaking) return;
      if (!speaking) {
        generation = stopGeneration;
        decision = activeDecision;
        interrupt();
      }
      speaking = true;
      quiet = loud ? 0 : quiet + 1;
      chunks.push(Int16Array.from(samples, x => Math.max(-1,Math.min(1,x))*32767));
      if (quiet < 11 && chunks.length < 230) return;
      const audio = new Blob(chunks);
      chunks = [];
      speaking = false;
      const session = stream, captured = generation, target = decision;
      recognizing++;
      const response = post('/listen', audio).catch(() => null);
      recognition = recognition.then(async () => {
        const result = await response;
        if (stream !== session || !listening || captured !== stopGeneration) return;
        if (!result) throw Error('Whisper');
        await command(result.text, captured, target);
      }).catch(() => { reply.textContent = labels.failed; })
        .finally(() => { if (stream === session) recognizing--; });
    };
    input.connect(processor);
    processor.connect(context.destination);
    phone.textContent = labels.end;
    listening = true;
  } catch {
    hangup();
    reply.textContent = labels.failed;
  } finally { phone.disabled = false; }
};
window.addEventListener('pagehide', hangup);
