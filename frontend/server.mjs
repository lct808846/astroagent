// Production-build local static server and API proxy. No Vite dependency at runtime.
import http from 'node:http'
import { readFile, stat } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { lookup } from 'node:dns/promises'
import { isIP } from 'node:net'
import { gzipSync } from 'node:zlib'

const root = path.resolve(fileURLToPath(new URL('./dist/', import.meta.url)))
const port = Number(process.env.FRONTEND_PORT || 5173)
const backend = new URL(process.env.ASTROAGENT_API_TARGET || 'http://127.0.0.1:8000')
const backendAgent = new http.Agent({ keepAlive: true, keepAliveMsecs: 30000, maxSockets: 64 })
const containerMode = process.env.ASTROAGENT_DEPLOYMENT_MODE === 'container'
if (backend.protocol !== 'http:' || backend.username || backend.password || backend.pathname !== '/' || backend.search || backend.hash || (containerMode ? backend.origin !== 'http://backend:8000' : !['127.0.0.1', 'localhost', '[::1]'].includes(backend.hostname))) throw new Error('Unsupported fixed API origin')
const proxyToken = containerMode ? (await readFile('/run/secrets/proxy_token', 'utf8')).trim() : ''
const site = new URL(process.env.ASTROAGENT_SITE_ORIGIN || 'http://127.0.0.1:5173')
if (site.protocol !== 'https:' && !['127.0.0.1', 'localhost'].includes(site.hostname)) throw new Error('Remote site requires HTTPS')
// Extra browser origins are opt-in, exact HTTPS origins. Never accept a
// cross-entry Origin header simply because both hosts belong to this deployment.
const rawAliases = JSON.parse(process.env.ASTROAGENT_SITE_ADDITIONAL_ORIGINS || '[]')
if (!Array.isArray(rawAliases) || rawAliases.length > 4 || (rawAliases.length && site.protocol !== 'https:')) throw new Error('Invalid additional site origins')
const aliases = rawAliases.map(value => {
  if (typeof value !== 'string' || /[\s*%\\]/.test(value)) throw new Error('Invalid additional site origin')
  const url = new URL(value)
  if (url.protocol !== 'https:' || !url.hostname || url.username || url.password || url.pathname !== '/' || url.search || url.hash) throw new Error('Invalid additional site origin')
  return url
})
const sites = [site, ...aliases]
if (new Set(sites.map(url => url.origin)).size !== sites.length) throw new Error('Duplicate site origins')
function trustedRequest(req) {
  const host = req.headers.host?.toLowerCase() || ''
  const hostname = host.split(':')[0]
  if (!aliases.length) return ['127.0.0.1', 'localhost', site.hostname].includes(hostname)
  const entry = sites.find(url => url.host.toLowerCase() === host)
  if (entry) return req.headers.origin === undefined || req.headers.origin === entry.origin
  // Keep the existing local health probe, but never proxy a browser Origin
  // through an unmatched host when additional public origins are enabled.
  return ['127.0.0.1', 'localhost'].includes(hostname) && req.headers.origin === undefined
}
const publicPages = new Set(['/', '/login', '/register', '/activate', '/resend', '/forgot-password', '/reset-password', '/application-status'])
// Cross-site top-level links may open known SPA routes, but still pass the
// normal signedIn/approval gate below. API, docs, internals and asset paths
// are deliberately excluded. Keep these route families in sync with main.ts.
const linkedPages = [
  /^\/(?:workbench|local-assistant|settings|profile|account|extensions|tables|plotting|rag)\/?$/,
  /^\/(?:library|literature|catalogs|papers|images|knowledge|workflows|compute)(?:\/[A-Za-z0-9_-]+)?\/?$/,
  /^\/conversations\/[A-Za-z0-9_-]+\/?$/,
  /^\/projects(?:\/[A-Za-z0-9_-]+)?\/?$/,
  /^\/projects\/[A-Za-z0-9_-]+\/(?:plotting|overview|rag|tables|papers|(?:knowledge|workflows|compute)(?:\/[A-Za-z0-9_-]+)?)\/?$/,
  /^\/projects\/[A-Za-z0-9_-]+\/resources\/(?:workspace|knowledge|images|tables|plot|compute|snapshots|schedules)\/?$/,
]
let ingressCache = { addresses: new Set(), expiresAt: 0 }
async function ingressAddresses() {
  const now = Date.now()
  if (now < ingressCache.expiresAt && ingressCache.addresses.size > 0) return ingressCache.addresses
  const entries = await lookup('ingress', { all: true })
  const next = new Set(entries.map(item => item.address))
  ingressCache = { addresses: next, expiresAt: now + 10000 }
  return next
}
function cleanEdgeMeta(value, maxLength = 64) {
  if (typeof value !== 'string') return ''
  return value.replace(/\p{Cc}/gu, ' ').replace(/\s+/g, ' ').trim().slice(0, maxLength)
}
async function clientMeta(req) {
  const address = (req.socket.remoteAddress || '').replace(/^::ffff:/, '')
  const meta = { address, country: '', region: '', city: '' }
  if (containerMode) {
    try {
      const trusted = await ingressAddresses()
      if (trusted.has(address)) {
        const claimed = req.headers['x-astroagent-edge-client']
        if (typeof claimed === 'string' && isIP(claimed)) meta.address = claimed.replace(/^::ffff:/, '')
        const country = cleanEdgeMeta(req.headers['x-astroagent-edge-country'], 8).toUpperCase()
        if (/^(?:[A-Z]{2}|T1)$/.test(country) && country !== 'XX') meta.country = country
        meta.region = cleanEdgeMeta(req.headers['x-astroagent-edge-region'], 64)
        meta.city = cleanEdgeMeta(req.headers['x-astroagent-edge-city'], 64)
      }
    } catch { /* Unknown proxies never get to select an authentication source. */ }
  }
  return meta
}
async function signedIn(req, fresh = false) {
  const meta = containerMode ? await clientMeta(req) : { address: '', country: '', region: '', city: '' }
  return new Promise(resolve => {
    const check = http.request(new URL('/api/v1/auth/session', backend), {
      agent: fresh ? false : backendAgent,
      headers: {
        host: '127.0.0.1:8000',
        cookie: req.headers.cookie || '',
        ...(req.headers['user-agent'] ? { 'user-agent': req.headers['user-agent'] } : {}),
        ...(containerMode
          ? {
              'x-astroagent-proxy': proxyToken,
              'x-astroagent-client-address': meta.address,
              ...(meta.country ? { 'x-astroagent-client-country': meta.country } : {}),
              ...(meta.region ? { 'x-astroagent-client-region': meta.region } : {}),
              ...(meta.city ? { 'x-astroagent-client-city': meta.city } : {}),
            }
          : {}),
      },
    }, reply => {
      reply.resume()
      const rawStatus = reply.headers['x-astroagent-approval-status']
      const approvalStatus = typeof rawStatus === 'string' ? rawStatus : 'approved'
      resolve({ status: reply.statusCode || 503, approvalStatus })
    })
    check.setTimeout(5000, () => check.destroy())
    check.on('error', error => {
      // A pooled socket can expire between selection and the session GET.
      if (!fresh && check.reusedSocket && error.code === 'ECONNRESET') {
        resolve(signedIn(req, true))
      } else {
        resolve({ status: 503, approvalStatus: 'approved' })
      }
    })
    check.end()
  })
}
if (containerMode && !/^[0-9a-f]{64}$/.test(proxyToken)) throw new Error('Proxy credential is missing')
const mime = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon', '.json': 'application/json', '.webmanifest': 'application/manifest+json', '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf' }
const compressibleExt = new Set(['.html', '.js', '.mjs', '.css', '.svg', '.json'])
const staticCache = new Map()
async function readOptionalFile(file) {
  try {
    const info = await stat(file)
    if (info.isFile()) return await readFile(file)
  } catch { /* Sidecar not present */ }
  return null
}
async function loadStaticAsset(file) {
  const cached = staticCache.get(file)
  if (cached) return cached
  const info = await stat(file)
  if (!info.isFile()) return null
  const raw = await readFile(file)
  const ext = path.extname(file)
  const compressible = compressibleExt.has(ext)
  const brotli = compressible ? await readOptionalFile(`${file}.br`) : null
  const preGzipped = compressible ? await readOptionalFile(`${file}.gz`) : null
  const gzipped = preGzipped || (compressible && raw.length > 1024 ? gzipSync(raw, { level: 6 }) : null)
  const entry = { raw, brotli, gzipped, compressible, contentType: mime[ext] || 'application/octet-stream' }
  if (staticCache.size < 128) staticCache.set(file, entry)
  return entry
}
const server = http.createServer(async (req, res) => {
  if (!trustedRequest(req)) { res.writeHead(400); return res.end('Invalid trusted host') }
  let url
  try { url = new URL(req.url || '/', 'http://127.0.0.1') } catch { res.writeHead(400); return res.end() }
  // Permit safe top-level browser links to public and authenticated SPA pages.
  // Authentication remains below, and all writes/API/embed requests retain
  // their same-origin and CSRF restrictions.
  const publicBrandAsset = ['GET', 'HEAD'].includes(req.method) && ['/siderfolio-logo.png', '/siderfolio-bimi.svg', '/favicon.svg', '/favicon.ico'].includes(url.pathname)
  const documentNavigation = ['GET', 'HEAD'].includes(req.method)
    && req.headers['sec-fetch-mode'] === 'navigate' && req.headers['sec-fetch-dest'] === 'document'
  if (req.headers['sec-fetch-site'] === 'cross-site') {
    if (!publicBrandAsset && !(documentNavigation && (publicPages.has(url.pathname) || linkedPages.some(pattern => pattern.test(url.pathname))))) {
      res.writeHead(403)
      return res.end('Unsupported request origin')
    }
  }
  if (url.pathname === '/__internal/health') {
    const local = ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress || '')
    res.writeHead(local ? 200 : 404); return res.end(local ? 'ok' : '')
  }
  if (url.pathname === '/health') { res.writeHead(404); return res.end() }
  if (url.pathname.startsWith('/api/') || ['/health', '/docs', '/redoc', '/openapi.json', '/docs/oauth2-redirect'].includes(url.pathname)) {
    const headers = { ...req.headers, host: '127.0.0.1:8000' }
    for (const name of ['x-astroagent-proxy', 'x-astroagent-client-address', 'x-astroagent-client-country', 'x-astroagent-client-region', 'x-astroagent-client-city', 'x-astroagent-edge-client', 'x-astroagent-edge-country', 'x-astroagent-edge-region', 'x-astroagent-edge-city', 'forwarded', 'x-forwarded-host', 'x-forwarded-for', 'x-forwarded-proto', 'proxy-authorization', 'connection', 'upgrade']) delete headers[name]
    if (containerMode) {
      const meta = await clientMeta(req)
      headers['x-astroagent-proxy'] = proxyToken
      headers['x-astroagent-client-address'] = meta.address
      if (meta.country) headers['x-astroagent-client-country'] = meta.country
      if (meta.region) headers['x-astroagent-client-region'] = meta.region
      if (meta.city) headers['x-astroagent-client-city'] = meta.city
    }
    // Event streams are explicitly aborted when a run finishes. Keep their
    // sockets separate from the pool used by the immediate result fetch.
    const streaming = req.headers.accept?.includes('text/event-stream')
    const target = new URL(url.pathname + url.search, backend)
    const safeReplay = ['GET', 'HEAD'].includes(req.method)
      && !headers['transfer-encoding'] && (!headers['content-length'] || headers['content-length'] === '0')
    let upstream
    let upstreamReply
    function forward(fresh = false) {
      const current = http.request(target, {
        agent: fresh || streaming ? false : backendAgent,
        method: req.method,
        headers,
      }, reply => {
        upstreamReply = reply
        res.writeHead(reply.statusCode || 502, reply.headers)
        if (reply.headers['content-type']?.includes('text/event-stream')) res.flushHeaders()
        reply.pipe(res)
      })
      upstream = current
      current.on('error', error => {
        if (res.destroyed || current !== upstream) return
        // An idle backend socket can close just as the agent reuses it.
        // Only replay bodyless reads before any response has been sent.
        if (!fresh && safeReplay && error.code === 'ECONNRESET' && current.reusedSocket && !res.headersSent) {
          forward(true)
          return
        }
        console.warn('API proxy upstream error:', error.code || 'unknown')
        if (!res.headersSent) {
          res.writeHead(502, { 'Content-Type': 'application/json' })
          res.end(JSON.stringify({ error: { code: 'backend_unavailable', message: '后端未连接，请启动本机服务。', retryable: true } }))
        } else if (!res.writableEnded) {
          res.end()
        }
      })
      current.setTimeout(360000, () => current.destroy())
      if (safeReplay) current.end()
      else req.pipe(current)
    }
    req.on('aborted', () => { if (!upstreamReply?.complete) upstream?.destroy() })
    res.on('close', () => { if (!res.writableEnded && !upstreamReply?.complete) upstream?.destroy() })
    forward()
    return
  }
  if (!['GET', 'HEAD'].includes(req.method)) { res.writeHead(405); return res.end() }
  try {
    const pathname = decodeURIComponent(url.pathname)
    let file = path.resolve(root, '.' + pathname)
    if (file !== root && !file.startsWith(root + path.sep)) { res.writeHead(404); return res.end() }
    if (pathname === '/favicon.ico') {
      try { await stat(file) } catch { file = path.join(root, 'favicon.svg') }
    }
    if (!path.extname(pathname)) file = path.join(root, 'index.html')
    const isHtmlEntry = file === path.join(root, 'index.html')
    if (isHtmlEntry && !publicPages.has(pathname)) {
      const authState = await signedIn(req)
      if (authState.status === 401) { res.writeHead(302, { Location: '/login?next=' + encodeURIComponent(url.pathname + url.search), 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer' }); return res.end() }
      if (authState.status === 200 && authState.approvalStatus !== 'approved') { res.writeHead(302, { Location: '/application-status', 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer' }); return res.end() }
      if (authState.status !== 200) { res.writeHead(503, { 'Cache-Control': 'no-store' }); return res.end('Identity service unavailable') }
    }
    const asset = await loadStaticAsset(file)
    if (!asset) { res.writeHead(404); return res.end() }
    const isImmutableBundle = pathname.startsWith('/assets/') && !isHtmlEntry
    const acceptEncoding = String(req.headers['accept-encoding'] || '')
    const acceptsBr = /\bbr\b/i.test(acceptEncoding)
    const acceptsGzip = /\bgzip\b/i.test(acceptEncoding)
    const encoding = asset.brotli && acceptsBr ? 'br' : asset.gzipped && acceptsGzip ? 'gzip' : ''
    const body = encoding === 'br' ? asset.brotli : encoding === 'gzip' ? asset.gzipped : asset.raw
    res.writeHead(200, {
      'Content-Type': asset.contentType,
      'Content-Length': String(body.length),
      ...(encoding ? { 'Content-Encoding': encoding } : {}),
      ...(asset.compressible ? { Vary: 'Accept-Encoding' } : {}),
      'Cache-Control': isImmutableBundle ? 'public, max-age=31536000, immutable' : publicBrandAsset ? 'public, max-age=86400' : 'no-store',
      'Referrer-Policy': 'no-referrer',
      'X-Content-Type-Options': 'nosniff',
      'Content-Security-Policy': "default-src 'self'; img-src 'self' blob: data:; frame-src 'self' blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' ws: wss:; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    })
    res.end(req.method === 'HEAD' ? undefined : body)
  } catch { res.writeHead(404); res.end('Not found') }
})
const paperWsPattern = /^\/api\/v1\/papers\/[0-9a-fA-F-]{36}\/ws$/
server.on('upgrade', async (req, socket, head) => {
  if (!trustedRequest(req)) { socket.destroy(); return }
  if (req.headers['sec-fetch-site'] === 'cross-site') { socket.destroy(); return }
  let url
  try { url = new URL(req.url || '/', 'http://127.0.0.1') } catch { socket.destroy(); return }
  if (!paperWsPattern.test(url.pathname)) { socket.destroy(); return }
  const headers = { ...req.headers, host: '127.0.0.1:8000' }
  for (const name of ['x-astroagent-proxy', 'x-astroagent-client-address', 'x-astroagent-client-country', 'x-astroagent-client-region', 'x-astroagent-client-city', 'x-astroagent-edge-client', 'x-astroagent-edge-country', 'x-astroagent-edge-region', 'x-astroagent-edge-city', 'forwarded', 'x-forwarded-host', 'x-forwarded-for', 'x-forwarded-proto', 'proxy-authorization']) delete headers[name]
  if (containerMode) {
    const meta = await clientMeta(req)
    headers['x-astroagent-proxy'] = proxyToken
    headers['x-astroagent-client-address'] = meta.address
    if (meta.country) headers['x-astroagent-client-country'] = meta.country
    if (meta.region) headers['x-astroagent-client-region'] = meta.region
    if (meta.city) headers['x-astroagent-client-city'] = meta.city
  }
  const upstream = http.request(new URL(url.pathname + url.search, backend), { method: 'GET', headers })
  upstream.on('upgrade', (upstreamRes, upstreamSocket, upstreamHead) => {
    const rawHeaders = [`HTTP/1.1 ${upstreamRes.statusCode || 101} ${upstreamRes.statusMessage || 'Switching Protocols'}`]
    for (let i = 0; i < upstreamRes.rawHeaders.length; i += 2) {
      rawHeaders.push(`${upstreamRes.rawHeaders[i]}: ${upstreamRes.rawHeaders[i + 1]}`)
    }
    rawHeaders.push('', '')
    socket.write(rawHeaders.join('\r\n'))
    if (upstreamHead?.length) socket.write(upstreamHead)
    if (head?.length) upstreamSocket.write(head)
    upstreamSocket.pipe(socket)
    socket.pipe(upstreamSocket)
    upstreamSocket.on('error', () => socket.destroy())
    socket.on('error', () => upstreamSocket.destroy())
  })
  upstream.on('response', upstreamRes => {
    socket.write(`HTTP/1.1 ${upstreamRes.statusCode || 403} ${upstreamRes.statusMessage || 'Forbidden'}\r\nConnection: close\r\n\r\n`)
    socket.destroy()
  })
  upstream.on('error', () => socket.destroy())
  upstream.end()
})
server.listen(port, containerMode ? '0.0.0.0' : '127.0.0.1', () => console.log(`AstroAgent frontend port ${port}`))
