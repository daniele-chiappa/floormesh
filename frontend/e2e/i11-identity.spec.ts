/**
 * Iteration 11, part I: the intranet's identity (ADR-0034). Its identity service's access
 * tokens are bearers and turn into sessions, its people sign in with FloorMesh's form, and
 * administrators manage people and teams. The token service of development plays the
 * identity service (scripts/dev-jwt.sh); what a test cannot wait for (a session ending
 * with its token) is in the backend's tests.
 */
import { createHmac } from 'node:crypto'

import { expect, test } from '@playwright/test'

import { accessToken, api, bearer, closeContextsAfterEach, INTRANET, RUN, signIn } from './support'

closeContextsAfterEach()

const part = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url')

test.describe('iteration 11: the intranet’s identity', () => {
  test('criterion 2: a token of a trusted issuer is a bearer whose groups give its teams; forged ones are refused @smoke', async ({
    request,
  }) => {
    const operator = await accessToken(request, 'jwt-operator')
    const nobody = await accessToken(request, 'jwt-nobody')
    const teams = async (token: string) => {
      const me = await request.get('/api/auth/me', bearer(token))
      expect(me.status(), await me.text()).toBe(200)
      return ((await me.json()) as { teams: { name: string }[] }).teams.map((t) => t.name)
    }
    expect(await teams(operator)).toEqual(['Operators'])
    expect(await teams(nobody)).toEqual([])
    const maps = await request.get('/api/maps', bearer(operator))
    expect(maps.status()).toBe(200)
    expect(((await maps.json()) as { slug: string }[]).map((m) => m.slug)).toContain('demo-plant')

    const [header, payload, signature] = operator.split('.') as [string, string, string]
    const jwks = (await (await request.get(`${INTRANET}/.well-known/jwks.json`)).json()) as {
      keys: { x: string }[]
    }
    const hs256 = `${part({ alg: 'HS256', typ: 'JWT' })}.${payload}`
    const forged = {
      tampered: `${header}.${payload}.${signature.startsWith('A') ? 'B' : 'A'}${signature.slice(1)}`,
      none: `${part({ alg: 'none', typ: 'JWT' })}.${payload}.`,
      // The public key as an HMAC secret: an old confusion between algorithms.
      hs256: `${hs256}.${createHmac('sha256', jwks.keys[0]!.x).update(hs256).digest('base64url')}`,
    }
    for (const [name, token] of Object.entries(forged)) {
      const refused = await request.get('/api/maps', bearer(token))
      expect(refused.status(), name).toBe(401)
    }
  })

  test('criterion 3: a token is exchanged once for a session, which a newer one renews', async ({
    playwright,
    request,
    baseURL,
  }) => {
    const browser = await playwright.request.newContext({ baseURL })
    try {
      const token = await accessToken(request, 'jwt-viewer')
      const exchanged = await browser.post('/api/auth/token-exchange', bearer(token))
      expect(exchanged.status(), await exchanged.text()).toBe(200)
      const session = (await exchanged.json()) as { user: { username: string }; renewed: boolean }
      expect([session.user.username, session.renewed]).toEqual(['jwt-viewer', false])
      const me = await browser.get('/api/auth/me') // the cookie, now
      expect(((await me.json()) as { username: string }).username).toBe('jwt-viewer')

      const again = await browser.post('/api/auth/token-exchange', bearer(token))
      expect(again.status()).toBe(401) // each token once

      const newer = await accessToken(request, 'jwt-viewer')
      const renewed = await browser.post('/api/auth/token-exchange', bearer(newer))
      expect(renewed.status()).toBe(200)
      expect(((await renewed.json()) as { renewed: boolean }).renewed).toBe(true)
    } finally {
      await browser.dispose()
    }
  })

  test('criterion 4: the intranet’s people sign in with FloorMesh’s form, their groups giving their teams', async ({
    page,
  }) => {
    await page.goto('/login')
    await expect(page.locator('form')).toContainText('Token service (development)')
    await page.fill('input[name=identifier]', 'jwt-editor')
    await page.fill('input[name=password]', 'not-the-password')
    await page.click('button[type=submit]')
    await expect(page.getByRole('alert')).toBeVisible()
    expect(new URL(page.url()).pathname).toBe('/login')

    await page.fill('input[name=password]', 'floormesh')
    await page.click('button[type=submit]')
    await page.waitForURL((url) => url.pathname !== '/login')
    const me = (await (await page.request.get('/api/auth/me')).json()) as {
      username: string
      teams: { name: string }[]
    }
    expect([me.username, me.teams.map((t) => t.name)]).toEqual(['jwt-editor', ['Editors']])
  })

  test('criterion 5: creating views without creating maps; people and teams in the Users page', async ({
    page,
    browser,
  }) => {
    await signIn(page, 'admin', '/')
    const team = await api(page.request, 'POST', '/api/teams', {
      name: `i11 view makers ${RUN}`,
      access: 'read',
      includes_all: true,
      permissions: ['views:create'],
    })
    expect(team.status(), await team.text()).toBe(201)
    const { id: teamId } = (await team.json()) as { id: string }
    const username = `i11-maker-${RUN}`
    const password = `i11-${RUN}-password`
    const user = await api(page.request, 'POST', '/api/users', { username, password })
    expect(user.status(), await user.text()).toBe(201)
    const { id: userId } = (await user.json()) as { id: string }
    await api(page.request, 'PUT', `/api/teams/${teamId}/members/${userId}`)
    const view = `i11-made-${RUN}`
    try {
      const maker = await (await browser.newContext()).newPage()
      await maker.goto('/login')
      const login = await api(maker.request, 'POST', '/api/auth/login', {
        identifier: username,
        password,
      })
      expect(login.status(), await login.text()).toBe(200)
      const made = await api(maker.request, 'POST', '/api/views', {
        id: view,
        title: 'Made by a view maker',
        maps: ['demo-plant'],
        visibility: 'workspace',
      })
      expect(made.status(), await made.text()).toBe(201)
      const map = await api(maker.request, 'POST', '/api/maps', {
        slug: `i11-map-${RUN}`,
        title: 'Not for view makers',
      })
      expect(map.status()).toBe(403)

      await page.goto('/admin/users')
      const row = page.locator(`tr[data-user="${username}"]`)
      await expect(row).toContainText(`i11 view makers ${RUN}`)
      await expect(page.locator('tr[data-user="jwt-editor"]')).toContainText('Editors')
      // The groups' teams come from the configuration: shown, never changed here.
      const issuer = page.locator('article.source[data-source="dev-jwt"]')
      await expect(issuer).toContainText('floormesh-editors')
      await expect(issuer).toContainText('Editors')
      await expect(issuer.locator('input, select, textarea, button')).toHaveCount(0)
    } finally {
      await api(page.request, 'DELETE', `/api/views/${view}`)
      await api(page.request, 'DELETE', `/api/teams/${teamId}`)
      await api(page.request, 'PATCH', `/api/users/${userId}`, { is_active: false })
    }
  })
})
