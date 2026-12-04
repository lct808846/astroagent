// Loopback-published entry point. It has no application secrets or Docker access.
import http from 'node:http'
const site = new URL(process.env.ASTROAGENT_SITE_ORIGIN || 'http://127.0.0.1:5173')
if (site.protocol !== 'https:' && !['127.0.0.1', 'localhost'].includes(site.hostname)) throw new Error('Remote site requires HTTPS')
const frontendAgent = new http.Agent({ keepAlive: true, keepAliveMsecs: 30000, maxSockets: 64 })

const server = http.createServer((request, response) => {
  const host = request.headers.host?.split(':')[0]
  if (!['127.0.0.1', 'localhost', site.hostname].includes(host)) {
    response.writeHead(400); response.end('Invalid local host'); return
  }
  const path = (request.url || '/').split('?')[0]
  if (path === '/health' || path === '/__internal/health') {
    const local = path === '/__internal/health' && ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(request.socket.remoteAddress || '')
    response.writeHead(local ? 200 : 404); response.end(local ? 'ok' : ''); return
  }
  const headers = { ...request.headers, 'x-astroagent-edge-client': request.socket.remoteAddress || '' }
  for (const name of ['x-astroagent-client-address', 'x-astroagent-client-country', 'x-astroagent-client-region', 'x-astroagent-client-city', 'x-astroagent-edge-country', 'x-astroagent-edge-region', 'x-astroagent-edge-city', 'connection', 'keep-alive', 'proxy-connection', 'upgrade']) delete headers[name]
  const upstream = http.request({ hostname: 'frontend', port: 5173, agent: frontendAgent, method: request.method, path: request.url, headers }, reply => {
    response.writeHead(reply.statusCode || 502, reply.headers)
    if (reply.headers['content-type']?.includes('text/event-stream')) response.flushHeaders()
    reply.pipe(response)
  })
  upstream.on('error', () => {
    if (!response.headersSent) {
      response.writeHead(502, { 'Content-Type': 'text/plain' })
      response.end('Frontend unavailable')
    } else if (!response.writableEnded) {
      response.end()
    }
  })
  upstream.setTimeout(360000, () => upstream.destroy())
  request.on('aborted', () => upstream.destroy())
  response.on('close', () => { if (!response.writableEnded) upstream.destroy() })
  request.pipe(upstream)
})
const paperWsPattern = /^\/api\/v1\/papers\/[0-9a-fA-F-]{36}\/ws$/
server.on('upgrade', (request, socket, head) => {
  const host = request.headers.host?.split(':')[0]
  if (!['127.0.0.1', 'localhost', site.hostname].includes(host)) { socket.destroy(); return }
  const pathname = (request.url || '/').split('?')[0]
  if (!paperWsPattern.test(pathname)) { socket.destroy(); return }
  const headers = { ...request.headers, 'x-astroagent-edge-client': request.socket.remoteAddress || '' }
  for (const name of ['x-astroagent-client-address', 'x-astroagent-client-country', 'x-astroagent-client-region', 'x-astroagent-client-city', 'x-astroagent-edge-country', 'x-astroagent-edge-region', 'x-astroagent-edge-city']) delete headers[name]
  const upstream = http.request({ hostname: 'frontend', port: 5173, method: 'GET', path: request.url, headers })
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
server.listen(5173, '0.0.0.0')
