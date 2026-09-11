/**
 * 划译 SelectTranslate — 选中文字，浮出「译」按钮，一键翻译成中文
 *
 * 在 Hermes 桌面端任何位置（对话框、思考内容、报错、日志）选中一段文字，
 * 右键 → 「翻译成中文」，弹出译文卡片。不选中文字时右键不拦截，
 * 保持应用原生行为。
 *
 * 翻译引擎：有道 aidemo 公开接口（CORS 已验证可用，单次约 1000 字符上限，
 * 自动按句切块顺序翻译后拼接）。失败时降级提示，可点「问 Hermes」
 * 把原文塞进输入框让助手翻译。
 */

import { host } from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'

const ID = 'select-translate'

// ────────────────────────────────────────────────────────────────
// 翻译核心
// ────────────────────────────────────────────────────────────────
const CHUNK_LIMIT = 700 // 实测 900 OK / 1500 FAIL，留安全余量

function splitChunks(text) {
  // 按句子边界切块，每块 <= CHUNK_LIMIT
  const sentences = text.split(/(?<=[.!?。！？\n])\s*/)
  const chunks = []
  let cur = ''
  for (const s of sentences) {
    if (!s) continue
    if ((cur + s).length > CHUNK_LIMIT && cur) {
      chunks.push(cur)
      cur = s
    } else {
      cur += s
    }
    // 单句超长则硬切
    while (cur.length > CHUNK_LIMIT) {
      chunks.push(cur.slice(0, CHUNK_LIMIT))
      cur = cur.slice(CHUNK_LIMIT)
    }
  }
  if (cur) chunks.push(cur)
  return chunks.length ? chunks : [text.slice(0, CHUNK_LIMIT)]
}

async function translateChunk(text) {
  const body = new URLSearchParams({ q: text, from: 'Auto', to: 'Auto' })
  const resp = await fetch('https://aidemo.youdao.com/trans', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body
  })
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
  const data = await resp.json()
  const t = data && data.translation
  if (!t || !t.length) throw new Error('空结果')
  return Array.isArray(t) ? t.join('') : String(t)
}

async function translateText(text, onProgress) {
  const chunks = splitChunks(text)
  const parts = []
  for (let i = 0; i < chunks.length; i++) {
    if (onProgress) onProgress(i + 1, chunks.length)
    parts.push(await translateChunk(chunks[i]))
  }
  return parts.join('')
}

// 内容语言检测：中文字符占比高就跳过翻译
function isMostlyChinese(text) {
  const cn = (text.match(/[\u4e00-\u9fff]/g) || []).length
  const letters = (text.match(/[A-Za-z]/g) || []).length
  return cn > 0 && cn >= letters
}

// ────────────────────────────────────────────────────────────────
// UI：右键菜单 + 译文卡片（纯 DOM，不依赖 React 挂载点）
// ────────────────────────────────────────────────────────────────
let menuEl = null
let cardEl = null

function removeMenu() {
  if (menuEl) {
    menuEl.remove()
    menuEl = null
  }
}

function removeCard() {
  if (cardEl) {
    cardEl.remove()
    cardEl = null
  }
}

function showMenu(x, y, selectedText) {
  removeMenu()
  const el = document.createElement('div')
  el.setAttribute('data-sel-translate-menu', '')
  el.style.cssText = [
    `position:fixed`,
    `left:${Math.min(x, window.innerWidth - 200)}px`,
    `top:${Math.min(y, window.innerHeight - 120)}px`,
    `z-index:2147483000`,
    `min-width:180px`,
    `padding:4px`,
    `border-radius:8px`,
    `border:1px solid var(--ui-stroke-secondary)`,
    `background:var(--ui-bg-elevated, var(--ui-bg-secondary, #232326))`,
    `box-shadow:0 8px 24px rgba(0,0,0,.25)`,
    `font-size:0.8125rem`,
    `color:var(--ui-text-primary)`
  ].join(';')

  const mkItem = (label, onClick) => {
    const item = document.createElement('button')
    item.type = 'button'
    item.textContent = label
    item.style.cssText =
      'display:block;width:100%;text-align:left;padding:6px 10px;border:0;border-radius:5px;background:transparent;color:inherit;font:inherit;cursor:pointer'
    item.onmouseenter = () => (item.style.background = 'var(--chrome-action-hover, rgba(127,127,127,.18))')
    item.onmouseleave = () => (item.style.background = 'transparent')
    item.onclick = e => {
      e.stopPropagation()
      removeMenu()
      onClick()
    }
    return item
  }

  el.appendChild(
    mkItem('🌐 翻译成中文', () => {
      showCard(selectedText, x, y)
    })
  )
  el.appendChild(
    mkItem('📋 复制', () => {
      navigator.clipboard.writeText(selectedText).catch(() => {})
    })
  )

  document.body.appendChild(el)
  menuEl = el

  // 点击别处 / Esc 关闭
  const dismiss = e => {
    if (menuEl && !menuEl.contains(e.target)) removeMenu()
    document.removeEventListener('mousedown', dismiss, true)
  }
  const esc = e => {
    if (e.key === 'Escape') {
      removeMenu()
      document.removeEventListener('keydown', esc, true)
    }
  }
  setTimeout(() => document.addEventListener('mousedown', dismiss, true), 0)
  document.addEventListener('keydown', esc, true)
}

function showCard(text, x, y) {
  removeCard()
  const el = document.createElement('div')
  el.setAttribute('data-sel-translate-card', '')
  el.style.cssText = [
    'position:fixed',
    `left:${Math.max(12, Math.min(x, window.innerWidth - 460))}px`,
    `top:${Math.max(12, Math.min(y, window.innerHeight - 340))}px`,
    'z-index:2147483001',
    'width:440px',
    'max-height:420px',
    'display:flex',
    'flex-direction:column',
    'border-radius:10px',
    'border:1px solid var(--ui-stroke-secondary)',
    'background:var(--ui-bg-elevated, var(--ui-bg-secondary, #232326))',
    'box-shadow:0 12px 32px rgba(0,0,0,.3)',
    'font-size:0.8125rem',
    'color:var(--ui-text-primary)',
    'overflow:hidden'
  ].join(';')

  // 标题栏
  const header = document.createElement('div')
  header.style.cssText =
    'display:flex;align-items:center;justify-content:space-between;padding:8px 12px;border-bottom:1px solid var(--ui-stroke-secondary);font-weight:600;font-size:0.75rem;color:var(--ui-accent)'
  header.textContent = '翻译成中文'
  const closeBtn = document.createElement('button')
  closeBtn.type = 'button'
  closeBtn.textContent = '✕'
  closeBtn.style.cssText = 'border:0;background:transparent;color:inherit;cursor:pointer;font-size:0.875rem'
  closeBtn.onclick = removeCard
  header.appendChild(closeBtn)

  const body = document.createElement('div')
  body.style.cssText = 'padding:10px 12px;overflow-y:auto;line-height:1.7;white-space:pre-wrap;word-break:break-word'
  body.textContent = '翻译中…'

  // 底部按钮区
  const footer = document.createElement('div')
  footer.style.cssText = 'display:flex;gap:8px;padding:8px 12px;border-top:1px solid var(--ui-stroke-secondary)'
  const copyBtn = document.createElement('button')
  copyBtn.type = 'button'
  copyBtn.textContent = '复制译文'
  copyBtn.disabled = true
  const askBtn = document.createElement('button')
  askBtn.type = 'button'
  askBtn.textContent = '问 Hermes'
  for (const b of [copyBtn, askBtn]) {
    b.style.cssText =
      'padding:4px 12px;border-radius:6px;border:1px solid var(--ui-stroke-secondary);background:transparent;color:inherit;font:inherit;cursor:pointer'
  }
  footer.appendChild(copyBtn)
  footer.appendChild(askBtn)

  el.appendChild(header)
  el.appendChild(body)
  el.appendChild(footer)
  document.body.appendChild(el)
  cardEl = el

  const esc = e => {
    if (e.key === 'Escape' && cardEl === el) {
      removeCard()
      document.removeEventListener('keydown', esc, true)
    }
  }
  document.addEventListener('keydown', esc, true)

  if (isMostlyChinese(text)) {
    body.textContent = '选中内容已经是中文，无需翻译。'
    return
  }

  translateText(
    text,
    (i, n) => {
      if (cardEl === el) body.textContent = `翻译中…（${i}/${n} 段）`
    }
  )
    .then(result => {
      if (cardEl !== el) return
      body.textContent = result
      copyBtn.disabled = false
      copyBtn.onclick = () => {
        navigator.clipboard.writeText(result).catch(() => {})
        copyBtn.textContent = '已复制 ✓'
        setTimeout(() => (copyBtn.textContent = '复制译文'), 1500)
      }
    })
    .catch(err => {
      if (cardEl !== el) return
      body.textContent = `翻译失败：${err.message}\n\n可点下方「问 Hermes」，把原文发给助手翻译。`
    })

  askBtn.onclick = () => {
    // 把原文交给助手（技能 si-kao-fan-yi 会直接输出译文）
    const composer = document.querySelector('textarea')
    if (composer) {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set
      setter.call(composer, `请翻译这段内容：\n${text}`)
      composer.dispatchEvent(new Event('input', { bubbles: true }))
      composer.focus()
      removeCard()
      host.notify({ kind: 'info', message: '已填入输入框，回车发送即可' })
    } else {
      host.notify({ kind: 'error', message: '未找到输入框' })
    }
  }
}

// ────────────────────────────────────────────────────────────────
// 选中浮动「译」按钮（主入口——聊天区右键是 Electron 原生菜单，
// DOM 层拦不住，所以用选中即浮按钮的方式）
// ────────────────────────────────────────────────────────────────
let btnEl = null

function removeBtn() {
  if (btnEl) {
    btnEl.remove()
    btnEl = null
  }
}

function onMouseUp(e) {
  if (!enabled) return
  // 延迟一点，等选区稳定
  setTimeout(() => {
    if (!enabled) return
    // 点在自己的浮层上：不动
    if (e.target.closest && e.target.closest('[data-sel-translate-btn],[data-sel-translate-menu],[data-sel-translate-card]')) return
    const sel = window.getSelection()
    const text = sel ? sel.toString().trim() : ''
    removeBtn()
    if (!text || text.length < 2) return

    const rect = sel.getRangeAt(0).getBoundingClientRect()
    if (!rect || (rect.width === 0 && rect.height === 0)) return

    const btn = document.createElement('button')
    btn.type = 'button'
    btn.textContent = '译'
    btn.setAttribute('data-sel-translate-btn', '')
    btn.title = '翻译成中文'
    const x = Math.min(Math.max(rect.left + rect.width / 2 - 14, 8), window.innerWidth - 40)
    const y = Math.max(rect.top - 34, 8)
    btn.style.cssText = [
      'position:fixed',
      `left:${x}px`,
      `top:${y}px`,
      'z-index:2147482999',
      'width:28px',
      'height:28px',
      'border-radius:50%',
      'border:1px solid var(--ui-stroke-secondary)',
      'background:var(--ui-accent)',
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
    btn.onmousedown = ev => ev.preventDefault() // 防止按下时丢失选区
    btn.onclick = ev => {
      ev.stopPropagation()
      removeBtn()
      showCard(text, rect.left, rect.bottom + 6)
    }
    document.body.appendChild(btn)
    btnEl = btn
  }, 10)
}

// ────────────────────────────────────────────────────────────────
// 右键拦截（输入框等非原生菜单区域仍可能生效，保留为备用）
// ────────────────────────────────────────────────────────────────
function onContextMenu(e) {
  if (!enabled) return
  const sel = window.getSelection()
  const text = sel ? sel.toString().trim() : ''
  // 无选中文字：不拦截，保持原生菜单
  if (!text || text.length < 2) return
  // 在自己弹出的菜单/卡片上右键：不处理
  if (e.target.closest && e.target.closest('[data-sel-translate-menu],[data-sel-translate-card]')) return

  e.preventDefault()
  e.stopPropagation()
  showMenu(e.clientX, e.clientY, text)
}

let enabled = true
let ctxRef = null

// ────────────────────────────────────────────────────────────────
// 状态栏开关芯片
// ────────────────────────────────────────────────────────────────
function ToggleChip() {
  // 不用 React 状态（应用侧 react 导入曾报 useState is not defined）——
  // 直接操作按钮 DOM 文本
  return jsx('button', {
    type: 'button',
    title: '点击开/关右键翻译',
    className:
      'inline-flex h-full items-center gap-1 px-1.5 text-[0.6875rem] transition-colors ' +
      'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground',
    onClick: e => {
      enabled = !enabled
      e.currentTarget.textContent = enabled ? '右键翻译·开' : '右键翻译·关'
      if (ctxRef) ctxRef.storage.set('enabled', enabled)
      host.notify({ kind: 'info', message: enabled ? '右键翻译：已开启' : '右键翻译：已关闭' })
    },
    children: enabled ? '右键翻译·开' : '右键翻译·关'
  })
}

export default {
  id: ID,
  name: '划译 SelectTranslate',
  register(ctx) {
    ctxRef = ctx

    // 热重载保护
    if (globalThis.__selTranslateCleanup) {
      try {
        globalThis.__selTranslateCleanup()
      } catch {
        /* noop */
      }
    }

    Promise.resolve(ctx.storage.get('enabled'))
      .then(v => {
        enabled = v !== false && v !== 'false'
      })
      .catch(() => {
        enabled = true
      })
      .finally(() => {
        document.addEventListener('contextmenu', onContextMenu, true)
        document.addEventListener('mouseup', onMouseUp, true)
      })

    globalThis.__selTranslateCleanup = () => {
      document.removeEventListener('contextmenu', onContextMenu, true)
      document.removeEventListener('mouseup', onMouseUp, true)
      removeBtn()
      removeMenu()
      removeCard()
    }

    ctx.register({
      id: 'toggle-chip',
      area: 'statusBar.right',
      order: 145,
      render: () => jsx(ToggleChip, {})
    })
  }
}
