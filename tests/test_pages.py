from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from recovery_worker.pages import _SCRIPT, closed_page, recovery_page


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is unavailable")
def test_inline_browser_script_parses() -> None:
  result = subprocess.run(
    ["node", "--check"],
    input=_SCRIPT,
    text=True,
    capture_output=True,
    check=False,
  )
  assert result.returncode == 0, result.stderr


def test_browser_heartbeat_redirects_a_lost_session() -> None:
  assert "error.status = response.status" in _SCRIPT
  assert "error.code = data.error?.code" in _SCRIPT
  assert "if (error?.status === 401)" in _SCRIPT
  assert "const data = await api('/api/turn')" in _SCRIPT
  assert "redirectLost(error)" in _SCRIPT


def test_browser_explains_agent_start_and_server_backed_expiry() -> None:
  assert "Recovery agent is starting" in _SCRIPT
  assert "first response can take about a minute" in _SCRIPT
  assert "api('/api/session/activity'" in _SCRIPT
  assert "Math.min(idleDeadline, absoluteDeadline)" in _SCRIPT
  assert "payload.code === 'provider_auth_required'" in _SCRIPT
  assert "data.started_at_ms" in _SCRIPT
  assert "if (!targetReady) refreshTarget();" in _SCRIPT


def test_browser_keeps_tool_calls_in_transcript_order() -> None:
  assert "assistantSegment = null;" in _SCRIPT
  assert "addTool(payload.name, payload.detail)" in _SCRIPT
  assert "if (message.role === 'tool')" in _SCRIPT
  assert "command.textContent = detail" in _SCRIPT
  assert "Working remotely" not in _SCRIPT


def test_recovery_page_has_one_end_action_and_an_explicit_idle_policy() -> None:
  now = datetime.now(timezone.utc)
  page = recovery_page(
    "nonce",
    idle_expires_at=now + timedelta(minutes=20),
    expires_at=now + timedelta(hours=1),
    idle_timeout_seconds=20 * 60,
  )
  assert "Ends automatically" in page
  assert "After 20 minutes without activity" in page
  assert page.count("End recovery") == 3
  assert "Cancel session" not in page
  assert "Secure remote access" in page
  assert "stops any active recovery agent" in page
  assert "const initialSession = null;" not in page
  assert 'id="messages" aria-live=' not in page
  assert "Session details" not in page
  assert "Bound target only" not in page


def test_closed_page_has_one_final_state() -> None:
  page = closed_page("nonce", return_url="https://mobius.example")
  assert "Recovery finished." in page
  assert "cancel" not in page.lower()
  assert "outcome" not in page.lower()


def test_end_recovery_remains_available_while_agent_is_working() -> None:
  assert "$('#finish').disabled = finishing" in _SCRIPT
  assert "$('#finish-mobile').disabled = finishing" in _SCRIPT
  assert "disabled || !targetReady || !providerReady" in _SCRIPT
  assert "Wait for the active recovery turn" not in _SCRIPT


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is unavailable")
def test_activity_lines_read_like_the_shell() -> None:
  start = _SCRIPT.index("const ACTIVITIES = new Map(")
  end = _SCRIPT.index("function renderActivity()")
  harness = _SCRIPT[start:end] + r"""
const cases = [
  [['Bash'], false, 'Ran a command'],
  [['Bash', 'Bash', 'Read'], false, 'Ran commands, read a file'],
  [['Skill'], false, 'Used a skill'],
  [['Read', 'Grep'], true, 'Searching the code · Reading a file'],
  [['mcp_custom'], false, 'mcp_custom'],
];
for (const [names, live, expected] of cases) {
  const actual = activitySummary(names, live);
  if (actual !== expected) throw new Error(`${names} ${live}: ${actual} !== ${expected}`);
}
"""
  result = subprocess.run(
    ["node", "-e", harness], text=True, capture_output=True, check=False,
  )
  assert result.returncode == 0, result.stderr


def test_transcript_is_built_from_text_nodes() -> None:
  assert "innerHTML" not in _SCRIPT
  assert "renderMarkdown(content, rawText.get(content)" in _SCRIPT
  now = datetime.now(timezone.utc)
  page = recovery_page(
    "nonce",
    idle_expires_at=now + timedelta(minutes=20),
    expires_at=now + timedelta(hours=1),
    idle_timeout_seconds=20 * 60,
  )
  for kind in ("terminal", "files", "search", "edit", "web", "plan", "sparkle"):
    assert f'<template id="icon-{kind}">' in page


# A minimal DOM: just enough for the renderer, serialised as compact markup so
# each case reads as the structure the browser would build. Text is escaped in
# the serialisation, so a raw "<" in a case proves it never became markup.
_DOM_SHIM = r"""
class Node {
  constructor(tag) {
    this.tag = tag; this.children = []; this.style = {}; this.className = '';
    this.isConnected = true; this.parentElement = null;
  }
  append(...items) {
    for (const item of items) {
      if (typeof item !== 'string') item.parentElement = this;
      this.children.push(item);
    }
  }
  replaceChildren(...items) { this.children = []; this.append(...items); }
  set textContent(value) { this.children = [String(value)]; }
  scrollIntoView() { globalThis.scrolls = (globalThis.scrolls || 0) + 1; }
}
globalThis.document = { createElement: tag => new Node(tag) };
const escape = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;');
function serialise(node) {
  if (typeof node === 'string') return escape(node);
  const attrs = [];
  if (node.className) attrs.push(`.${node.className}`);
  for (const key of ['href', 'target', 'rel', 'start']) {
    if (node[key] !== undefined) attrs.push(`${key}=${node[key]}`);
  }
  for (const [key, value] of Object.entries(node.style)) attrs.push(`${key}:${value}`);
  const open = attrs.length ? `${node.tag} ${attrs.join(' ')}` : node.tag;
  return `<${open}>${node.children.map(serialise).join('')}</${node.tag}>`;
}
function md(text) {
  const root = new Node('div');
  renderMarkdown(root, text);
  return root.children.map(serialise).join('');
}
function expect(actual, expected, name) {
  if (actual !== expected) throw new Error(`${name}\n  got:  ${actual}\n  want: ${expected}`);
}
"""


def _renderer() -> str:
  start = _SCRIPT.index("const LIST_ITEM = ")
  end = _SCRIPT.index("function addMessage(")
  return _DOM_SHIM + _SCRIPT[start:end]


def _run_node(harness: str) -> None:
  result = subprocess.run(
    ["node", "-e", harness], text=True, capture_output=True, check=False,
  )
  assert result.returncode == 0, result.stderr


def test_composer_brain_is_a_non_submit_button_with_a_named_popover() -> None:
  now = datetime.now(timezone.utc)
  page = recovery_page(
    "nonce", idle_expires_at=now + timedelta(minutes=20),
    expires_at=now + timedelta(hours=1), idle_timeout_seconds=20 * 60,
  )
  trigger = page.index('id="brain-trigger" type="button"')
  assert trigger < page.index('id="composer"') < page.index('id="message" rows=')
  assert 'aria-controls="brain-panel" aria-expanded="false"' in page
  assert 'id="brain-panel" role="dialog" aria-label="Chat options" tabindex="-1" hidden' in page
  assert 'id="brain-usage-dialog" aria-labelledby="brain-usage-title"' in page
  assert '<script nonce="nonce">' in page
  assert "body: JSON.stringify({ message: text, provider })" in _SCRIPT
  assert "updateBrainContext(provider, payload)" in _SCRIPT


def _brain() -> str:
  start = _SCRIPT.index("const brainProviders = new Map();")
  end = _SCRIPT.index("function applyDeadlines(")
  make_start = _SCRIPT.index("function make(tag, className)")
  make_end = _SCRIPT.index("function safeHref(", make_start)
  return _DOM_SHIM + r"""
class Control extends Node {
  constructor() {
    super('control');
    this.attributes = {};
    this.handlers = {};
    this.dataset = {};
    this.style = {};
    this.content = { cloneNode: () => new Control() };
  }
  get textContent() { return this.children.map(node => node.textContent ?? node).join(''); }
  set textContent(value) { super.textContent = value; }
  setAttribute(name, value) { this.attributes[name] = value; }
  toggleAttribute(name, on) { this.attributes[name] = on; }
  addEventListener(event, callback) { this.handlers[event] = callback; }
  emit(event, data) { return this.handlers[event](data); }
  focus() { document.activeElement = this; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  contains(child) {
    return child === this || this.children.some(node => node instanceof Control && node.contains(child));
  }
  querySelectorAll(selector) {
    return this.children.flatMap(node => node instanceof Control
      ? [...(node.dataset.brainControl ? [node] : []), ...node.querySelectorAll(selector)] : []);
  }
  getBoundingClientRect() { return { top: 200, bottom: 248 }; }
}
document.createElement = () => new Control();
document.body = document.activeElement = new Control();
document.handlers = {};
document.addEventListener = Control.prototype.addEventListener;
const window = { addEventListener() {} };
const selectors = new Map();
const $ = selector => {
  if (!selectors.has(selector)) selectors.set(selector, new Control());
  return selectors.get(selector);
};
const radio = $('input[name=provider]:checked');
radio.value = 'claude';
$('#brain').append($('#brain-trigger'), $('#brain-panel'));
$('#brain-panel').append($('#brain-models'));
$('#brain-panel').hidden = true;
let finishing = false, busy = false, providerReady = true;
function setBusy() { renderBrainModelState(); }
const requests = [];
function api(path, options = {}) {
  return new Promise((resolve, reject) => requests.push({ path, options, resolve, reject }));
}
const tick = () => new Promise(resolve => setImmediate(resolve));
const connected = {
  connected: true,
  models: [
    { id: 'small', label: 'Small', is_default: true, default_effort: 'low',
      efforts: [{ id: 'low', label: 'Low' }, { id: 'high', label: 'High' }] },
    { id: 'large', label: '<Large>' },
  ],
  selected_model: null, selected_effort: null,
  usage: {
    windows: [
      { label: '5 hours', used_percent: 28, resets_at: '2026-12-01T16:30:00Z' },
      { label: 'Weekly', used_percent: 62, resets_at: null },
    ],
  },
  context: { used: 9234, maximum: null, model: 'small' },
};
const codexData = { connected: true, models: [{ id: 'nova', label: 'Nova', is_default: true }],
  selected_model: null, selected_effort: null, usage: null, context: null };
const usage = { input_tokens: 10000, output_tokens: 2000, reported_turns: 1, total_turns: 2 };
""" + _SCRIPT[make_start:make_end] + _SCRIPT[start:end]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is unavailable")
def test_brain_uses_the_chat_picker_layout_and_keeps_real_measurements() -> None:
  _run_node(_brain() + r"""
(async () => {
  expect(requests.length, 0, 'no prefetch');
  brainTrigger.emit('click');
  expect(brainPanel.hidden, false, 'button opens the panel');
  expect(brainTrigger.attributes['aria-expanded'], 'true', 'expanded is announced');
  expect(document.activeElement, brainPanel, 'focus enters the panel');
  expect(brainPanel.style.maxHeight, '184px', 'constrained above the trigger');
  expect(requests.map(r => r.path).join('|'), '/api/brain/claude|/api/brain/codex|/api/brain-usage', 'one read per section');
  expect(requests.every(r => !r.options.method), true, 'opening is read-only');
  requests.shift().resolve(connected);
  requests.shift().resolve(codexData);
  requests.shift().resolve(usage);
  await tick();
  const legend = $('#brain-key').children;
  expect(legend.map(row => row.textContent).join('|'), '28% 5-hour usage|62% 7-day usage|9.2k context · limit unknown', 'compact regular-chat legend');
  expect(legend[0].title.startsWith('Resets '), true, 'literal reset supplied by the provider');
  expect($('#brain-context-fill').attributes.height, '0', 'unknown limit stays unfilled');
  expect($('#brain-models').children.map(row => row.children[0].children[1].children[0].children[0].textContent).join('|'),
    'Small|Nova|<Large>', 'selected row and connected provider rows');
  expect($('#brain-chat-usage-row').textContent, '12k tokens · partial', 'real usage coverage');
  updateBrainContext('claude', { used: 8_000, maximum: 10_000, model: 'small' });
  expect($('#brain-key').children[2].textContent, '8k/10k context', 'stream updates the legend');
  expect(Number($('#brain-context-fill').attributes.height) > 0, true, 'known context fills right lobe');
  document.handlers.keydown({ key: 'Escape', preventDefault() {} });
  expect(brainPanel.hidden, true, 'Escape dismisses');
  expect(document.activeElement, brainTrigger, 'Escape restores trigger focus');
  $('#message').focus();
  brainTrigger.emit('click');
  expect(document.activeElement, $('#message'), 'opening does not blur the composer');
  document.handlers.pointerdown({ target: document.body });
  expect(brainPanel.hidden, true, 'outside pointer dismisses');
})();
""")
  assert "if (!event.target.closest('#brain,#brain-usage-dialog," in _SCRIPT
  assert "closest('#brain,#brain-usage-dialog')) touchActivity()" in _SCRIPT


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is unavailable")
def test_picker_saves_the_real_model_and_effort_and_ignores_stale_reads() -> None:
  _run_node(_brain() + r"""
(async () => {
  brainFor().data = connected;
  brainPanel.hidden = false;
  renderBrain();
  const old = readProviderBrain('claude');
  const stale = requests.shift();
  const write = saveBrainChoice('claude', { effort: 'high' });
  const put = requests.shift();
  expect(put.options.method, 'PUT', 'effort is persisted');
  expect(put.options.body, '{"effort":"high"}', 'effort belongs to its provider');
  expect(brainSettingsBusy(), true, 'send waits for the choice to save');
  put.resolve({ selected_model: null, selected_effort: 'high' });
  await write;
  stale.resolve(connected);
  await old;
  expect(brainFor().data.selected_effort, 'high', 'old reads cannot undo a saved choice');
  const model = saveBrainChoice('claude', { model: 'large' });
  const failed = requests.shift();
  expect(failed.options.body, '{"model":"large"}', 'a row selects the model');
  failed.reject(new Error('Offline'));
  await model;
  expect(brainFor().data.selected_model, null, 'failed choice keeps the confirmed model');
  expect($('#brain-model-state').textContent, 'Could not save. Try again.', 'retry is explained');
  expect(brainSettingsBusy(), false, 'failed save releases the composer');
})();
""")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is unavailable")
def test_markdown_renders_the_documented_subset() -> None:
  _run_node(_renderer() + r"""
expect(md('| File | Status |\n|---|:--:|\n| a.py | ok |\n| b\\|c.py | **bad** |'),
  '<div .md-table-wrap><table .md-table><thead><tr><th>File</th><th textAlign:center>Status</th></tr></thead>'
  + '<tbody><tr><td>a.py</td><td textAlign:center>ok</td></tr>'
  + '<tr><td>b|c.py</td><td textAlign:center><strong>bad</strong></td></tr></tbody></table></div>',
  'pipe table');
expect(md('Summary:\n> quoted line\n> - item\nAfter'),
  '<p .md-paragraph>Summary:</p><blockquote .md-quote><p .md-paragraph>quoted line</p>'
  + '<ul .md-list><li>item</li></ul></blockquote><p .md-paragraph>After</p>',
  'quote does not merge into the paragraph');
expect(md('See [docs](https://example.com/a?b=1) now'),
  '<p .md-paragraph>See <a .md-link href=https://example.com/a?b=1 target=_blank '
  + 'rel=noopener noreferrer>docs</a> now</p>',
  'safe link');
for (const href of ['javascript:alert(1)', 'data:text/html,<b>x</b>', '/relative', 'mailto:a@b.c']) {
  expect(md(`[x](${href})`), `<p .md-paragraph>${escape(`[x](${href})`)}</p>`, `unsafe link ${href}`);
}
expect(md('An *italic* and _also_ word, not snake_case_name or 2 * 3 * 4'),
  '<p .md-paragraph>An <em>italic</em> and <em>also</em> word, not snake_case_name or 2 * 3 * 4</p>',
  'italics');
expect(md('**bold *nested* text** and `*code*`'),
  '<p .md-paragraph><strong>bold <em>nested</em> text</strong> and <code .md-inline-code>*code*</code></p>',
  'nesting and code wins');
expect(md('# Title\n\n1. one\n   more\n2. two\n  - sub\n\n---\n```\n<b>raw</b>\n```'),
  '<p .md-heading>Title</p><ol .md-list start=1><li>one\nmore</li><li>two</li>'
  + '<li marginLeft:1.25em>sub</li></ol><hr .md-rule></hr><pre .md-code-block>&lt;b>raw&lt;/b></pre>',
  'headings, lists, rules and fences');
expect(md('3. three\n4. four'), '<ol .md-list start=3><li>three</li><li>four</li></ol>', 'ordered start');
""")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is unavailable")
def test_unknown_markdown_keeps_its_raw_form_and_line_breaks() -> None:
  _run_node(_renderer() + r"""
expect(md('first line\nsecond line\n<details>\n[^1]: note'),
  '<p .md-paragraph>first line\nsecond line\n&lt;details>\n[^1]: note</p>',
  'unknown syntax keeps line breaks');
expect(md('a | b\nnot a delimiter\n| x |'),
  '<p .md-paragraph>a | b\nnot a delimiter\n| x |</p>',
  'pipes without a delimiter row stay raw');
expect(md('| a | b |\n|---|\n| 1 | 2 |'),
  '<p .md-paragraph>| a | b |\n|---|\n| 1 | 2 |</p>',
  'mismatched delimiter stays raw');
""")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is unavailable")
def test_streamed_deltas_render_once_per_animation_frame() -> None:
  _run_node(_renderer() + r"""
const frames = [];
globalThis.requestAnimationFrame = callback => frames.push(callback);
const message = new Node('div');
const content = new Node('div');
message.append(content);
for (const delta of ['Hello ', '**wor', 'ld** and', ' **more']) appendAssistant(content, delta);
expect(String(frames.length), '1', 'one frame scheduled for many deltas');
expect(String(content.children.length), '0', 'nothing rendered before the frame');
frames.shift()();
expect(String(globalThis.scrolls), '1', 'one scroll per frame');
expect(serialise(content), '<div><p .md-paragraph>Hello <strong>world</strong> and **more</p></div>', 'rendered the whole text');
appendAssistant(content, '**');
expect(String(frames.length), '1', 'a later delta schedules a new frame');
frames.shift()();
expect(serialise(content).includes('<strong>more</strong>') ? 'ok' : serialise(content), 'ok', 'later delta rendered');
""")
