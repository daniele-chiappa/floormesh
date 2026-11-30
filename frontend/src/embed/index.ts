/**
 * FloorMesh in other sites' pages (ADR-0035, docs/embedding.md): served as
 * `/embed/v1/floormesh.js`, an ES module without Vue or Three.js. Importing it defines
 * `<floormesh-map>`, `<floormesh-entity>`, `<floormesh-card>`, `<floormesh-alarms>` and
 * `<floormesh-search>`;
 * `FloorMesh.configure` says where FloorMesh is and how to sign in.
 *
 *     import { FloorMesh } from 'https://floormesh.example.com/embed/v1/floormesh.js'
 *     FloorMesh.configure({ token: () => intranet.accessToken() })
 */
import { FloorMeshAlarms } from './alarms'
import { FloorMeshCard } from './card'
import { configure } from './connection'
import { FloorMeshEntity } from './entity'
import { FloorMeshMap } from './map'
import { FloorMeshSearch } from './search'

export type { FloorMeshOptions } from './connection'
export { FloorMeshAlarms, FloorMeshCard, FloorMeshEntity, FloorMeshMap, FloorMeshSearch }

/** The protocol's major version: the `v1` of the script's path. */
export const PROTOCOL = 1

export const FloorMesh = { configure, PROTOCOL }

const ELEMENTS: [string, CustomElementConstructor][] = [
  ['floormesh-map', FloorMeshMap],
  ['floormesh-entity', FloorMeshEntity],
  ['floormesh-card', FloorMeshCard],
  ['floormesh-alarms', FloorMeshAlarms],
  ['floormesh-search', FloorMeshSearch],
]
for (const [name, element] of ELEMENTS) {
  if (!customElements.get(name)) customElements.define(name, element)
}
