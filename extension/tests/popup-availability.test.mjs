import test from 'node:test';
import assert from 'node:assert/strict';

function element() {
  const item = { style: {}, classList: { add() {}, remove() {} }, children: [], value: '', textContent: '', disabled: false };
  Object.defineProperty(item, 'innerHTML', { set(value) { item.children = []; item.html = value; }, get() { return item.html; } });
  item.appendChild = (child) => item.children.push(child);
  item.addEventListener = (name, fn) => { item[`on${name}`] = fn; };
  return item;
}

test('popup marks unavailable voices and retains the stored selection', async () => {
  const nodes = new Map();
  globalThis.document = {
    querySelector(selector) {
      if (!nodes.has(selector)) nodes.set(selector, element());
      return nodes.get(selector);
    },
    createElement: element,
  };
  let replyState;
  let settings = {};
  globalThis.chrome = {
    storage: { local: { get: async () => ({ settings }), set: async (item) => { settings = item.settings; } } },
    runtime: {
      getManifest: () => ({ version: '1.0' }),
      sendMessage: (_message, callback) => { replyState = callback; },
      onMessage: { addListener() {} },
    },
  };
  globalThis.fetch = async (url) => url.endsWith('/health')
    ? Response.json({ status: 'setup_needed', ready: false, engine: 'kokoro', dependencies: [] })
    : Response.json({ voices: [
      { id: 'af_bella', label: 'Bella', language: 'en', gender: 'f', sample_rate: 24000, available: false },
      { id: 'ef_dora', label: 'Dora', language: 'es', gender: 'f', sample_rate: 24000, available: true },
      { id: 'caramel-2-female', label: 'Caramel 2 Female', language: 'en', gender: 'f', sample_rate: 48000, available: true, tones: ['normal', 'happy'] },
    ] });
  await import('../src/popup.js');
  await new Promise((resolve) => setTimeout(resolve, 10));
  const voices = nodes.get('#voice-select');
  assert.equal(voices.value, 'af_bella');
  assert.equal(voices.children[0].disabled, true);
  assert.match(voices.children[0].textContent, /not installed/);
  assert.equal(voices.children[1].disabled, false);
  assert.equal(nodes.get('#btn-speak').disabled, true);
  assert.match(nodes.get('#status-text').textContent, /Model Manager/);
  replyState({ job: { status: 'idle', chunksTotal: 0, chunksDone: 0 } });
  assert.match(nodes.get('#status-text').textContent, /Model Manager/);
  voices.onchange({ target: { value: 'ef_dora', selectedOptions: [voices.children[1]] } });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(nodes.get('#btn-speak').disabled, false);
  assert.equal(nodes.get('#tone-row').hidden, true);
  const select = (index) => voices.onchange({ target: { value: voices.children[index].value, selectedOptions: [voices.children[index]] } });
  await select(2);
  const tone = nodes.get('#tone-select');
  assert.equal(nodes.get('#tone-row').hidden, false);
  assert.deepEqual(tone.children.map((item) => item.value), ['normal', 'happy']);
  await tone.onchange({ target: { value: 'happy' } });
  assert.equal(settings.tone, 'happy');
  await select(1);
  assert.equal(nodes.get('#tone-row').hidden, true);
  await select(2);
  assert.equal(tone.value, 'happy');
});
