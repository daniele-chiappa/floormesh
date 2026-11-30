/**
 * Engine lab: a development page that mounts the scene engine on a live view,
 * without the Vue application. Served by Vite at `/lab/engine.html`:
 *
 *   /lab/engine.html?share=<token>[&password=…]   a share link
 *   /lab/engine.html?view=<slug>                  a view (signs in first if needed)
 *
 * Options: `floor=<id>`, `mode=3d`, `synthetic=<n>` (n more entities, copies of the
 * view's first one, driving in circles: to measure the frame budget), `webgl=1`
 * (force WebGL2), `labels=0`, `delay=<ms>`,
 * `scale=<px per metre>`, `center=<x>,<y>`, `select=<entity id>`, `follow=<entity id>`.
 */

import { LiveClient } from '@/api/live'
import { Engine, WidgetLibrary } from '@floormesh/engine'
import type {
  FloorScene,
  LayerSelection,
  LiveEntity,
  SharedView,
  ViewInfo,
} from '@floormesh/contracts'

const params = new URLSearchParams(location.search)
const headers = { 'X-FloorMesh-Request': '1', 'content-type': 'application/json' }
const status = document.querySelector<HTMLDivElement>('#status')!
const picked = document.querySelector<HTMLDivElement>('#picked')!
const login = document.querySelector<HTMLFormElement>('#login')!

interface Target {
  title: string
  maps: string[]
  floors: string[]
  layers: LayerSelection | null
  sceneUrl(map: string, floor: string): string
  live: { view: string } | { share: string; password?: string }
}

async function json<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { headers, ...init })
  if (!response.ok)
    throw Object.assign(new Error(`${url}: HTTP ${response.status}`), { status: response.status })
  return (await response.json()) as T
}

async function target(): Promise<Target> {
  const share = params.get('share')
  if (share) {
    const password = params.get('password') ?? undefined
    const view = await json<SharedView>(`/api/share/${share}`, {
      method: 'POST',
      body: JSON.stringify(password ? { password } : {}),
    })
    return {
      title: view.title,
      maps: view.maps,
      floors: view.floors,
      layers: view.layers,
      sceneUrl: (map, floor) => `/api/share/${share}/maps/${map}/floors/${floor}/scene.json`,
      live: { share, password },
    }
  }
  const slug = params.get('view') ?? 'logistics-agv'
  const view = await json<ViewInfo>(`/api/views/${slug}`)
  return {
    title: view.title,
    maps: view.spec.maps,
    floors: view.spec.floors,
    layers: view.spec.layers,
    sceneUrl: (map, floor) => `/api/views/${slug}/maps/${map}/floors/${floor}/scene.json`,
    live: { view: slug },
  }
}

async function signIn(): Promise<void> {
  login.style.display = 'block'
  status.textContent = 'Sign in to open the view'
  await new Promise<void>((resolve) => {
    login.addEventListener('submit', async (event) => {
      event.preventDefault()
      const form = new FormData(login)
      await json('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          identifier: form.get('identifier'),
          password: form.get('password'),
        }),
      })
      login.style.display = 'none'
      resolve()
    })
  })
}

async function main(): Promise<void> {
  let view: Target
  try {
    view = await target()
  } catch (error) {
    if ((error as { status?: number }).status !== 401) throw error
    await signIn()
    view = await target()
  }
  const [map] = view.maps
  const floor = params.get('floor') ?? view.floors[0] ?? 'A1'
  const [widgets, scene] = await Promise.all([
    WidgetLibrary.load(),
    json<FloorScene>(view.sceneUrl(map!, floor)),
  ])
  const engine = await Engine.create(document.querySelector('#stage')!, {
    widgets,
    forceWebGL: params.get('webgl') === '1',
    mode: params.get('mode') === '3d' ? '3d' : '2d',
    labels: params.get('labels') === '0' ? false : (entity) => entity.id,
    interpolationDelay: Number(params.get('delay') ?? 250),
  })
  engine.loadScene(scene)
  engine.setLayers(view.layers)
  const center = params.get('center')?.split(',').map(Number)
  if (center?.length === 2) engine.view.center = { x: center[0]!, y: center[1]! }
  if (params.get('scale')) engine.view.scale = Number(params.get('scale'))
  if (params.get('select')) engine.select(params.get('select'))

  const follow = params.get('follow')
  if (follow) {
    engine.select(follow)
    engine.on('frame', () => {
      const pose = engine.model.entities.get(follow)?.motion.latest
      if (pose) engine.view.center = { x: pose.x, y: pose.y }
    })
  }

  let frames = 0
  let fps = 0
  let last = performance.now()
  let counts = ''
  let connection = 'connecting'
  engine.on('frame', () => {
    frames++
    const now = performance.now()
    if (now - last >= 1000) {
      fps = Math.round((frames * 1000) / (now - last))
      frames = 0
      last = now
      status.textContent = `${view.title} · ${floor} · ${engine.backend === 'webgpu' ? 'WebGPU' : 'WebGL2'} · ${fps} fps · ${engine.model.entities.size} entities${counts} · ${connection}`
    }
  })
  engine.on('pick', ({ entityId }) => {
    engine.select(entityId)
    const entity = entityId ? engine.entity(entityId) : undefined
    picked.style.display = entity ? 'block' : 'none'
    if (entity) {
      picked.textContent = [
        `${entity.id} (${entity.kind})`,
        `status: ${entity.status ?? '—'}`,
        `states: ${entity.widget.states.join(', ') || '—'}`,
        `events: ${entity.widget.events.join(', ') || '—'}`,
        `attributes: ${JSON.stringify(entity.attributes)}`,
      ].join('\n')
    }
  })

  const synthetic = Number(params.get('synthetic') ?? 0)
  let synthesized = false
  function synthesize(template: LiveEntity): void {
    synthesized = true
    const [min, max] = [scene.bounds.min, scene.bounds.max]
    const copies = Array.from({ length: synthetic }, (_, i) => ({
      i,
      cx: min[0] + ((i * 7.31) % 1) * (max[0] - min[0]),
      cy: min[1] + ((i * 3.77) % 1) * (max[1] - min[1]),
      r: 1 + (i % 5),
    }))
    const at = (t: number): LiveEntity[] =>
      copies.map(({ i, cx, cy, r }) => {
        const angle = t / 2000 + i
        const now = new Date().toISOString()
        return {
          ...template,
          id: `synthetic-${i}`,
          position: {
            ...template.position,
            x: cx + Math.cos(angle) * r,
            y: cy + Math.sin(angle) * r,
            theta: angle + Math.PI / 2,
            ts_source: now,
            ts_received: now,
          },
        }
      })
    engine.applySnapshot({
      entities: [...engine.model.entities.values()]
        .map((t) => t.entity)
        .concat(at(performance.now())),
    })
    setInterval(() => engine.applyDelta({ entities: at(performance.now()) }), 200)
  }

  const live = new LiveClient(view.live, {
    message(message) {
      engine.apply(message)
      if (synthetic && !synthesized && message.type === 'snapshot' && message.entities.length) {
        synthesize(message.entities[0]!)
      }
      if ((message.type === 'snapshot' || message.type === 'delta') && message.persons) {
        const people = message.persons.find((c) => c.zone === null)?.count ?? 0
        counts = ` · ${people} people`
      }
      if (message.type === 'error') connection = `error: ${message.code}`
      else connection = 'live'
    },
    closed({ error, retry }) {
      connection = retry ? `reconnecting (${error ?? 'network'})` : `closed (${error ?? 'network'})`
    },
  })
  live.start()
  Object.assign(window, { engine, live })
}

main().catch((error: unknown) => {
  status.textContent = `Error: ${error instanceof Error ? error.message : String(error)}`
  console.error(error)
})
