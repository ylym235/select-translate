/**
 * 划译 SelectTranslate v2 — 选中即译
 *
 * 交互：
 *   · 选中文字 → 浮出「译」圆钮（主入口）
 *   · 静默模式：选中后自动翻译，结果收在右下角小浮条，不挡视线，点开看全文
 *   · 快捷键：Ctrl+Shift+T 翻译当前选区；Ctrl+Shift+Y 静默/标准模式切换
 *   · 译文可编辑润色、可追问、可复制、可换目标语言
 *
 * 引擎（走本插件自带 Python 后端 /api/plugins/select-translate/translate）：
 *   1) 本机 Hermes 已配置的大模型（默认 qwen3.8-max）——质量最好，术语准
 *   2) MyMemory 公开接口兜底——模型不可用时自动降级
 *   3) 后端整体挂掉时，浏览器内直连 MyMemory 兜底
 */

import { host } from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'

const ID = 'selection-translate'
const API = '/api/plugins/select-translate'

// ────────────────────────────────────────────────────────────────
// 语言 & 状态
// ────────────────────────────────────────────────────────────────
const LANG_LABEL = {
  zh: '中文',
  'zh-TW': '繁體',
  en: 'English',
  ja: '日本語',
  ko: '한국어',
  ru: 'Русский',
  fr: 'Français',
  de: 'Deutsch',
  es: 'Español',
  vi: 'Tiếng Việt'
}

let enabled = true
let silentMode = false
let targetLang = 'zh'
let style = 'natural'
let glossary = {}
let ctxRef = null

const persisted = {
  get(k, d) {
    try {
      const v = ctxRef && ctxRef.storage && ctxRef.storage.get ? ctxRef.storage.get(k) : undefined
      return Promise.resolve(v).then(x => (x === undefined || x === null ? d : x))
    } catch {
      return Promise.resolve(d)
    }
  },
  set(k, v) {
    try {
      if (ctxRef && ctxRef.storage && ctxRef.storage.set) ctxRef.storage.set(k, v)
    } catch {
      /* noop */
    }
  }
}

// ────────────────────────────────────────────────────────────────
// 语言判定
// ────────────────────────────────────────────────────────────────
function isMostlyChinese(text) {
  const cn = (text.match(/[\u4e00-\u9fff]/g) || []).length
  const letters = (text.match(/[A-Za-z]/g) || []).length
  return cn > 0 && cn >= letters
}

function detectLang(text) {
  if (/[\u4e00-\u9fff]/.test(text)) return 'zh'
  if (/[\u3040-\u30ff]/.test(text)) return 'ja'
  if (/[\uac00-\ud7af]/.test(text)) return 'ko'
  if (/[\u0400-\u04ff]/.test(text)) return 'ru'
  return 'en'
}

// ────────────────────────────────────────────────────────────────
// 翻译：后端优先，失败逐级降级
// ────────────────────────────────────────────────────────────────
async function callBackend(text, opts) {
  const resp = await fetch(`${API}/translate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text,
      target: opts.target || targetLang,
      style: opts.style || style,
      glossary: opts.glossary || glossary,
      engine: opts.engine || 'auto'
    })
  })
  if (!resp.ok) throw new Error(`后端 HTTP ${resp.status}`)
  const data = await resp.json()
  if (!data.ok) throw new Error(data.error || '后端翻译失败')
  return { text: data.translation, engine: data.engine }
}

const MM_LANG = {
  zh: 'zh-CN',
  'zh-TW': 'zh-TW',
  en: 'en-GB',
  ja: 'ja-JP',
  ko: 'ko-KR',
  ru: 'ru-RU',
  fr: 'fr-FR',
  de: 'de-DE',
  es: 'es-ES',
  vi: 'vi-VN'
}

async function callMymemoryDirect(text, target) {
  const src = detectLang(text)
  if (src === target) return { text, engine: 'local' }
  const chunk = text.slice(0, 480)
  const url = `https://api.mymemory.translated.net/get?q=${encodeURIComponent(chunk)}&langpair=${MM_LANG[src] || 'en-GB'}|${MM_LANG[target] || 'zh-CN'}`
  const resp = await fetch(url)
  if (!resp.ok) throw new Error(`MyMemory HTTP ${resp.status}`)
  const data = await resp.json()
  const t = data && data.responseData && data.responseData.translatedText
  if (!t || /MYMEMORY WARNING/i.test(t)) throw new Error('MyMemory 不可用')
  return { text: t, engine: 'mymemory' }
}

async function translateAny(text, opts = {}) {
  const chain = [() => callBackend(text, opts), () => callMymemoryDirect(text, opts.target || targetLang)]
  let lastErr = null
  for (const fn of chain) {
    try {
      return await fn()
    } catch (e) {
      lastErr = e
    }
  }
  throw lastErr || new Error('全部引擎失败')
}

// ────────────────────────────────────────────────────────────────
// 主题变量
// ────────────────────────────────────────────────────────────────
const CSS_VARS = {
  bg: 'var(--ui-bg-elevated, var(--ui-bg-secondary, #232326))',
  stroke: 'var(--ui-stroke-secondary, rgba(127,127,127,.25))',
  text: 'var(--ui-text-primary, inherit)',
  accent: 'var(--ui-accent, #3b82f6)'
}

let btnEl = null
let cardEl = null
let toastEl = null

function removeBtn() {
  if (btnEl) {
    btnEl.remove()
    btnEl = null
  }
}

function removeCard() {
  if (cardEl) {
    if (cardEl._cleanup) cardEl._cleanup()
    cardEl.remove()
    cardEl = null
  }
}

function removeToast() {
  if (toastEl) {
    toastEl.remove()
    toastEl = null
  }
}

function mkButton(label, primary) {
  const b = document.createElement('button')
  b.type = 'button'
  b.textContent = label
  b.style.cssText = [
    'padding:4px 10px',
    'border-radius:6px',
    `border:1px solid ${CSS_VARS.stroke}`,
    primary ? `background:${CSS_VARS.accent};border-color:transparent;color:#fff` : 'background:transparent;color:inherit',
    'font:inherit',
    'font-size:0.75rem',
    'cursor:pointer'
  ].join(';')
  return b
}

// ────────────────────────────────────────────────────────────────
// 静默浮条
// ────────────────────────────────────────────────────────────────
function showSilentBar(text, rect) {
  removeToast()
  const bar = document.createElement('div')
  bar.setAttribute('data-sel-translate-toast', '')
  bar.style.cssText = [
    'position:fixed',
    'right:16px',
    'bottom:56px',
    'z-index:2147483002',
    'max-width:380px',
    'padding:8px 12px',
    'border-radius:10px',
    `border:1px solid ${CSS_VARS.stroke}`,
    `background:${CSS_VARS.bg}`,
    `color:${CSS_VARS.text}`,
    'box-shadow:0 10px 28px rgba(0,0,0,.28)',
    'font-size:0.8125rem',
    'line-height:1.6',
    'cursor:pointer'
  ].join(';')
  bar.textContent = '译…'
  bar.title = '点击查看完整译文'
  bar.onclick = () => {
    removeToast()
    showCard(rect ? rect.left : window.innerWidth - 480, rect ? rect.bottom + 6 : 120, text, { focus: true })
  }
  document.body.appendChild(bar)
  toastEl = bar
  return bar
}

function setSilentBar(bar, str, isErr) {
  if (!bar || !bar.isConnected) return
  bar.textContent = str
  if (isErr) bar.style.borderColor = 'rgba(239,68,68,.55)'
}

// ────────────────────────────────────────────────────────────────
// 译文卡片
// ────────────────────────────────────────────────────────────────
function showCard(x, y, text, opts = {}) {
  removeCard()
  const el = document.createElement('div')
  el.setAttribute('data-sel-translate-card', '')
  const width = 480
  el.style.cssText = [
    'position:fixed',
    `left:${Math.max(12, Math.min(x || 0, window.innerWidth - width - 20))}px`,
    `top:${Math.max(12, Math.min(y || 0, window.innerHeight - 380))}px`,
    'z-index:2147483003',
    `width:${width}px`,
    'max-height:min(460px, 82vh)',
    'display:flex',
    'flex-direction:column',
    'border-radius:10px',
    `border:1px solid ${CSS_VARS.stroke}`,
    `background:${CSS_VARS.bg}`,
    `color:${CSS_VARS.text}`,
    'box-shadow:0 16px 40px rgba(0,0,0,.34)',
    'font-size:0.8125rem',
    'overflow:hidden'
  ].join(';')

  // 标题栏
  const header = document.createElement('div')
  header.style.cssText = `display:flex;align-items:center;gap:8px;padding:8px 12px;border-bottom:1px solid ${CSS_VARS.stroke};font-size:0.75rem;font-weight:600;cursor:move`

  const title = document.createElement('span')
  title.style.cssText = `color:${CSS_VARS.accent};flex:1`
  title.textContent = `译成 ${LANG_LABEL[targetLang] || targetLang}`

  const langSel = document.createElement('select')
  langSel.style.cssText = `border:1px solid ${CSS_VARS.stroke};background:transparent;color:inherit;font-size:0.6875rem;border-radius:5px;padding:2px 4px;cursor:pointer`
  for (const code of Object.keys(LANG_LABEL)) {
    const o = document.createElement('option')
    o.value = code
    o.textContent = LANG_LABEL[code]
    o.selected = code === targetLang
    o.style.color = '#000'
    langSel.appendChild(o)
  }

  const closeBtn = document.createElement('button')
  closeBtn.type = 'button'
  closeBtn.textContent = '✕'
  closeBtn.style.cssText = 'border:0;background:transparent;color:inherit;cursor:pointer;font-size:0.875rem;padding:0 2px'
  closeBtn.onclick = removeCard

  header.append(title, langSel, closeBtn)

  // 译文区
  const body = document.createElement('textarea')
  body.setAttribute('data-sel-translate-result', '')
  body.spellcheck = false
  body.style.cssText = [
    'padding:10px 12px',
    'border:0',
    'outline:none',
    'resize:none',
    'background:transparent',
    'color:inherit',
    'font:inherit',
    'font-size:0.8125rem',
    'line-height:1.7',
    'min-height:90px',
    'flex:1',
    'overflow-y:auto'
  ].join(';')
  body.value = '翻译中…'
  body.readOnly = true

  const status = document.createElement('div')
  status.style.cssText = 'padding:0 12px 6px;font-size:0.6875rem;opacity:.65;min-height:14px'

  const footer = document.createElement('div')
  footer.style.cssText = `display:flex;gap:6px;padding:8px 12px;border-top:1px solid ${CSS_VARS.stroke};flex-wrap:wrap`

  const copyBtn = mkButton('复制译文', true)
  copyBtn.disabled = true
  const editBtn = mkButton('编辑')
  const askBtn = mkButton('追问')
  const retryBtn = mkButton('重译')
  const origBtn = mkButton('看原文')
  footer.append(copyBtn, editBtn, askBtn, retryBtn, origBtn)

  const askRow = document.createElement('div')
  askRow.style.cssText = 'display:none;gap:6px;padding:0 12px 10px'
  const askInput = document.createElement('input')
  askInput.type = 'text'
  askInput.placeholder = '追问，例如：这段是什么意思？/ 译得口语一点'
  askInput.style.cssText = `flex:1;padding:5px 8px;border-radius:6px;border:1px solid ${CSS_VARS.stroke};background:transparent;color:inherit;font:inherit;font-size:0.75rem;outline:none`
  const askSend = mkButton('发送', true)
  askRow.append(askInput, askSend)

  el.append(header, body, status, footer, askRow)
  document.body.appendChild(el)
  cardEl = el

  // 拖动
  let dragging = false
  let dx = 0
  let dy = 0
  header.onmousedown = e => {
    if (e.target.closest('select,button')) return
    dragging = true
    const r = el.getBoundingClientRect()
    dx = e.clientX - r.left
    dy = e.clientY - r.top
    e.preventDefault()
  }
  const onMove = e => {
    if (!dragging) return
    el.style.left = `${Math.max(0, Math.min(e.clientX - dx, window.innerWidth - 100))}px`
    el.style.top = `${Math.max(0, Math.min(e.clientY - dy, window.innerHeight - 60))}px`
  }
  const onUp = () => {
    dragging = false
  }
  document.addEventListener('mousemove', onMove, true)
  document.addEventListener('mouseup', onUp, true)

  const esc = e => {
    if (e.key === 'Escape' && cardEl === el) removeCard()
  }
  document.addEventListener('keydown', esc, true)

  el._cleanup = () => {
    document.removeEventListener('mousemove', onMove, true)
    document.removeEventListener('mouseup', onUp, true)
    document.removeEventListener('keydown', esc, true)
  }

  // 翻译
  let lastResult = ''
  let showingOrig = false

  async function runTranslation(engineHint) {
    if (showingOrig) {
      origBtn.textContent = '看原文'
      showingOrig = false
    }
    if (isMostlyChinese(text) && targetLang.startsWith('zh')) {
      lastResult = text
      body.value = text
      status.textContent = '原文已经是中文'
      copyBtn.disabled = false
      return
    }
    body.value = '翻译中…'
    body.readOnly = true
    editBtn.textContent = '编辑'
    copyBtn.disabled = true
    status.textContent = ''
    try {
      const res = await translateAny(text, { target: targetLang, engine: engineHint })
      if (cardEl !== el) return
      lastResult = res.text
      body.value = res.text
      const engLabel =
        {
          llm: '本机大模型',
          free: '免费接口',
          mymemory: '免费接口',
          cache: '缓存',
          local: '本地'
        }[res.engine] || res.engine
      status.textContent = `${engLabel} · ${text.length} 字符 · 点「编辑」可人工润色`
      copyBtn.disabled = false
      if (opts.focus) body.focus()
    } catch (err) {
      if (cardEl !== el) return
      body.value = `翻译失败：${err.message}`
      status.textContent = '可点「追问」把内容发给助手处理'
    }
  }
  runTranslation()

  langSel.onchange = () => {
    targetLang = langSel.value
    persisted.set('targetLang', targetLang)
    title.textContent = `译成 ${LANG_LABEL[targetLang] || targetLang}`
    refreshChips()
    runTranslation()
  }

  copyBtn.onclick = () => {
    navigator.clipboard.writeText(body.value).catch(() => {})
    copyBtn.textContent = '已复制 ✓'
    setTimeout(() => (copyBtn.textContent = '复制译文'), 1500)
  }

  editBtn.onclick = () => {
    body.readOnly = !body.readOnly
    editBtn.textContent = body.readOnly ? '编辑' : '完成'
    if (!body.readOnly) {
      body.focus()
      status.textContent = '已解锁编辑，可直接润色'
    } else {
      lastResult = body.value
      status.textContent = '已保存你润色后的版本'
    }
  }

  origBtn.onclick = () => {
    if (!showingOrig) {
      body.value = text
      showingOrig = true
      origBtn.textContent = '看译文'
    } else {
      body.value = lastResult
      showingOrig = false
      origBtn.textContent = '看原文'
    }
  }

  retryBtn.onclick = () => runTranslation('llm')

  askBtn.onclick = () => {
    const open = askRow.style.display === 'flex'
    askRow.style.display = open ? 'none' : 'flex'
    if (!open) askInput.focus()
  }

  async function doAsk() {
    const q = askInput.value.trim()
    if (!q) return
    askInput.value = ''
    askInput.disabled = true
    askSend.disabled = true
    status.textContent = '追问中…'
    try {
      const pack = `以下是原文和已有译文，请按用户问题处理，只输出回答。\n\n原文：\n${text}\n\n译文：\n${lastResult}\n\n用户问题：${q}`
      const res = await callBackend(pack, { target: targetLang, engine: 'llm' })
      if (cardEl !== el) return
      body.value = res.text
      lastResult = res.text
      status.textContent = '追问结果已替换到译文区（可编辑 / 复制）'
    } catch (e) {
      status.textContent = `追问失败：${e.message}`
    } finally {
      askInput.disabled = false
      askSend.disabled = false
    }
  }
  askSend.onclick = doAsk
  askInput.onkeydown = e => {
    if (e.key === 'Enter') {
      e.preventDefault()
      doAsk()
    }
  }
}

// ────────────────────────────────────────────────────────────────
// 选中浮动按钮
// ────────────────────────────────────────────────────────────────
function onMouseUp(e) {
  if (!enabled) return
  setTimeout(() => {
    if (!enabled) return
    if (e.target.closest && e.target.closest('[data-sel-translate-btn],[data-sel-translate-card],[data-sel-translate-toast]')) return
    const sel = window.getSelection()
    const text = sel ? sel.toString().trim() : ''
    removeBtn()
    if (!text || text.length < 2) return
    if (!sel.rangeCount) return

    const rect = sel.getRangeAt(0).getBoundingClientRect()
    if (!rect || (rect.width === 0 && rect.height === 0)) return

    if (silentMode) {
      const bar = showSilentBar(text, rect)
      translateAny(text, { target: targetLang })
        .then(res => setSilentBar(bar, res.text.length > 90 ? `${res.text.slice(0, 90)}…` : res.text))
        .catch(err => setSilentBar(bar, `翻译失败：${err.message}`, true))
      return
    }

    const btn = document.createElement('button')
    btn.type = 'button'
    btn.textContent = '译'
    btn.setAttribute('data-sel-translate-btn', '')
    btn.title = `翻译成${LANG_LABEL[targetLang] || targetLang}（Ctrl+Shift+T 也可触发）`
    const x = Math.min(Math.max(rect.left + rect.width / 2 - 14, 8), window.innerWidth - 40)
    const y = Math.max(rect.top - 34, 8)
    btn.style.cssText = [
      'position:fixed',
      `left:${x}px`,
      `top:${y}px`,
      'z-index:2147483001',
      'width:28px',
      'height:28px',
      'border-radius:50%',
      `border:1px solid ${CSS_VARS.stroke}`,
      `background:${CSS_VARS.accent}`,
      'color:#fff',
      'font-size:0.8125rem',
      'font-weight:600',
      'cursor:pointer',
      'box-shadow:0 4px 12px rgba(0,0,0,.3)',
      'display:flex',
      'align-items:center',
      'justify-content:center',
      'padding:0'
    ].join(';')
    btn.onmousedown = ev => ev.preventDefault()
    btn.onclick = ev => {
      ev.stopPropagation()
      removeBtn()
      showCard(rect.left, rect.bottom + 6, text)
    }
    document.body.appendChild(btn)
    btnEl = btn
  }, 10)
}

// ────────────────────────────────────────────────────────────────
// 快捷键
// ────────────────────────────────────────────────────────────────
function onKeyDown(e) {
  const mod = e.ctrlKey || e.metaKey
  if (!mod || !e.shiftKey) return

  if (e.key === 'T' || e.key === 't') {
    const sel = window.getSelection()
    const text = sel ? sel.toString().trim() : ''
    if (!text || text.length < 2) {
      host.notify({ kind: 'info', message: '先选中一段文字，再按 Ctrl+Shift+T' })
      return
    }
    e.preventDefault()
    const rect = sel.rangeCount ? sel.getRangeAt(0).getBoundingClientRect() : null
    removeBtn()
    showCard(rect ? rect.left : 120, rect ? rect.bottom + 6 : 120, text)
  } else if (e.key === 'Y' || e.key === 'y') {
    e.preventDefault()
    silentMode = !silentMode
    enabled = true
    persisted.set('silentMode', silentMode)
    persisted.set('enabled', true)
    refreshChips()
    host.notify({ kind: 'info', message: silentMode ? '划译：静默模式（选中即译，不弹卡片）' : '划译：标准模式（选中后点「译」）' })
  }
}

// ────────────────────────────────────────────────────────────────
// 状态栏
// ────────────────────────────────────────────────────────────────
const CHIP_CLS =
  'inline-flex h-full items-center gap-1 px-1.5 text-[0.6875rem] transition-colors ' +
  'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'

function refreshChips() {
  const a = document.querySelector('[data-sel-translate-chip-toggle]')
  if (a) a.textContent = !enabled ? '划译·关' : silentMode ? '划译·静默' : '划译·开'
  const b = document.querySelector('[data-sel-translate-chip-lang]')
  if (b) b.textContent = `→${LANG_LABEL[targetLang] || targetLang}`
}

function ToggleChip() {
  return jsx('button', {
    type: 'button',
    title: '开/关划译（Ctrl+Shift+Y 静默模式，Ctrl+Shift+T 翻译选区）',
    className: CHIP_CLS,
    'data-sel-translate-chip-toggle': '',
    onClick: () => {
      enabled = !enabled
      silentMode = false
      persisted.set('enabled', enabled)
      persisted.set('silentMode', false)
      refreshChips()
      host.notify({ kind: 'info', message: enabled ? '划译：已开启' : '划译：已关闭' })
    },
    children: silentMode ? '划译·静默' : enabled ? '划译·开' : '划译·关'
  })
}

function LangChip() {
  return jsx('button', {
    type: 'button',
    title: '切换目标语言',
    className: CHIP_CLS,
    'data-sel-translate-chip-lang': '',
    onClick: () => {
      const codes = Object.keys(LANG_LABEL)
      const i = codes.indexOf(targetLang)
      targetLang = codes[(i + 1) % codes.length]
      persisted.set('targetLang', targetLang)
      refreshChips()
      host.notify({ kind: 'info', message: `目标语言：${LANG_LABEL[targetLang]}` })
    },
    children: `→${LANG_LABEL[targetLang] || targetLang}`
  })
}

// ────────────────────────────────────────────────────────────────
// 术语表
// ────────────────────────────────────────────────────────────────
async function loadGlossary() {
  try {
    const r = await fetch(`${API}/glossary`)
    if (r.ok) {
      const d = await r.json()
      if (d && d.glossary) glossary = d.glossary
    }
  } catch {
    /* 后端未就绪：无术语表，照常翻译 */
  }
}

// ────────────────────────────────────────────────────────────────
// 注册
// ────────────────────────────────────────────────────────────────
export default {
  id: ID,
  name: '划译 SelectTranslate',
  register(ctx) {
    ctxRef = ctx

    if (globalThis.__selTranslateCleanup) {
      try {
        globalThis.__selTranslateCleanup()
      } catch {
        /* noop */
      }
    }

    Promise.all([
      persisted.get('enabled', true),
      persisted.get('silentMode', false),
      persisted.get('targetLang', 'zh'),
      persisted.get('style', 'natural')
    ])
      .then(([en, sm, tl, st]) => {
        enabled = en !== false && en !== 'false'
        silentMode = sm === true || sm === 'true'
        targetLang = tl || 'zh'
        style = st || 'natural'
      })
      .catch(() => {})
      .finally(() => {
        document.addEventListener('mouseup', onMouseUp, true)
        document.addEventListener('keydown', onKeyDown, true)
        setTimeout(() => {
          refreshChips()
          loadGlossary()
        }, 300)
      })

    globalThis.__selTranslateCleanup = () => {
      document.removeEventListener('mouseup', onMouseUp, true)
      document.removeEventListener('keydown', onKeyDown, true)
      removeBtn()
      removeCard()
      removeToast()
    }

    ctx.register({
      id: 'toggle-chip',
      area: 'statusBar.right',
      order: 145,
      render: () => jsx(ToggleChip, {})
    })
    ctx.register({
      id: 'lang-chip',
      area: 'statusBar.right',
      order: 146,
      render: () => jsx(LangChip, {})
    })
  }
}