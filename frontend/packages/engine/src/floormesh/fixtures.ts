/**
 * Fixtures: objects of the widget library placed on the map (ADR-0016).
 *
 * The map pipeline turns them into `model` primitives referencing
 * `widget:<id>`. They are drawn like entities, with the widget's base icon and
 * part colours, one instanced mesh per (layer, icon, draw order), but they have
 * no live state: states and events never apply to them.
 */

import type { ModelPrimitive, Primitive } from '@floormesh/contracts'
import { InstanceGroup } from './instances'
import { ORDER_STEP } from '../core/order'
import type { WidgetLibrary, WidgetMesh } from './widgets'

export const WIDGET_REF = 'widget:'

export function fixtureWidget(primitive: Primitive): string | null {
  return primitive.type === 'model' && primitive.ref.startsWith(WIDGET_REF)
    ? primitive.ref.slice(WIDGET_REF.length)
    : null
}

interface Batch {
  layer: string
  order: number
  meshId: string
  mesh: WidgetMesh
  parts: string[]
  items: { primitive: ModelPrimitive; widget: string }[]
}

export class FixtureBatches {
  private readonly batches = new Map<string, Batch>()

  constructor(private readonly widgets: WidgetLibrary) {}

  /** Take a primitive if it is a fixture whose widget has an icon; `false` otherwise. */
  add(primitive: Primitive): boolean {
    const widget = fixtureWidget(primitive)
    if (widget === null || primitive.type !== 'model') return false
    const icon = this.widgets.info(widget)?.spec.base.view2d?.icon
    const found = icon ? this.widgets.mesh(widget, icon) : undefined
    if (!found) return false
    const key = `${primitive.layer}\u0000${found.id}\u0000${primitive.draw_order}`
    let batch = this.batches.get(key)
    if (!batch) {
      batch = {
        layer: primitive.layer,
        order: primitive.draw_order * ORDER_STEP,
        meshId: found.id,
        mesh: found.mesh,
        parts: this.widgets.parts(widget),
        items: [],
      }
      this.batches.set(key, batch)
    }
    batch.items.push({ primitive, widget })
    return true
  }

  /** One instance group per batch, placed and coloured. */
  build(): { layer: string; group: InstanceGroup }[] {
    return [...this.batches.values()].map((batch) => {
      const group = new InstanceGroup(
        `fixtures:${batch.layer}:${batch.meshId}`,
        batch.mesh.geometry,
        batch.parts,
        { capacity: batch.items.length, renderOrder: batch.order },
      )
      for (const { primitive, widget } of batch.items) {
        const base = this.widgets.info(widget)?.spec.base
        const [x, y, z] = primitive.transform.translation as [number, number, number]
        const [sx, sy] = primitive.transform.scale as [number, number, number]
        const size = base?.view2d?.size ?? batch.mesh.size
        group.add(primitive.id)
        group.setStyle(primitive.id, base?.parts ?? {}, base?.view2d?.opacity ?? 1)
        group.place(primitive.id, {
          x,
          y,
          z,
          theta: primitive.transform.theta,
          scaleLength: (sx * size[0]!) / (batch.mesh.size[0] || 1),
          scaleWidth: (sy * size[1]!) / (batch.mesh.size[1] || 1),
        })
      }
      group.flush()
      return { layer: batch.layer, group }
    })
  }
}
