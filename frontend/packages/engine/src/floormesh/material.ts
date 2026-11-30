/**
 * The part material (spec §9.3): one TSL material, for WebGPU and WebGL2 alike.
 *
 * Each vertex has a base colour (linear, from the mesh) and a part index. The
 * material reads the instance's palette texel for that part: an override
 * colour (sRGB, converted here) and an effect, animated with the time uniform:
 * `blink` switches the part on and off once per second, `pulse` brightens it
 * and back. Vertices of no part (-1) keep their colour.
 */

import * as THREE from 'three/webgpu'
import {
  attribute,
  float,
  fract,
  instanceIndex,
  instancedBufferAttribute,
  int,
  ivec2,
  max,
  mix,
  positionLocal,
  round,
  select,
  sin,
  sRGBTransferEOTF,
  textureLoad,
  time,
  vec3,
} from 'three/tsl'

import { HAS_COLOR, MAX_PARTS, type Palette } from './palette'

export const BLINK_HZ = 1
export const PULSE_HZ = 1

export function paletteTexture(palette: Palette): THREE.DataTexture {
  const texture = new THREE.DataTexture(
    palette.data,
    MAX_PARTS,
    palette.capacity,
    THREE.RGBAFormat,
    THREE.UnsignedByteType,
  )
  texture.minFilter = THREE.NearestFilter
  texture.magFilter = THREE.NearestFilter
  texture.generateMipmaps = false
  texture.colorSpace = THREE.NoColorSpace
  texture.needsUpdate = true
  return texture
}

export interface PartMaterialOptions {
  /**
   * Lit and depth-tested, for 3D (ADR-0019); flat, unlit and drawn in
   * `renderOrder` otherwise.
   */
  lit?: boolean
  /**
   * Per-instance, per-part translations (bindings, 3D): a `16 × capacity`
   * float texture whose texel `(part, instance)` holds the offset in `xyz`.
   */
  offsets?: THREE.DataTexture
}

/** The float texture of per-part offsets, for `capacity` instances. */
export function offsetTexture(data: Float32Array, capacity: number): THREE.DataTexture {
  const texture = new THREE.DataTexture(
    data,
    MAX_PARTS,
    capacity,
    THREE.RGBAFormat,
    THREE.FloatType,
  )
  texture.minFilter = THREE.NearestFilter
  texture.magFilter = THREE.NearestFilter
  texture.generateMipmaps = false
  texture.needsUpdate = true
  return texture
}

/**
 * A material for the instances of one mesh; `texture` is their palette and
 * `opacity` their per-instance opacity. When the instances outgrow them, the
 * engine builds a new mesh and material.
 */
export function partMaterial(
  texture: THREE.DataTexture,
  opacity: THREE.InstancedBufferAttribute,
  options: PartMaterialOptions = {},
): THREE.MeshBasicNodeMaterial | THREE.MeshStandardNodeMaterial {
  const base = attribute<'vec3'>('color', 'vec3')
  const part = attribute<'float'>('_part', 'float')

  // `_part` reaches the fragment stage interpolated (2.9999…): round it before indexing.
  const slot = int(round(max(part, float(0))))
  const texel = textureLoad(texture, ivec2(slot, int(instanceIndex)))
  const code = round(texel.a.mul(255))
  const hasColor = code.greaterThanEqual(HAS_COLOR)
  const effect = code.sub(select(hasColor, float(HAS_COLOR), float(0)))
  const isPart = part.greaterThanEqual(0)

  // sRGBTransferEOTF is typed loosely; it returns the colour's linear vec3.
  const override = sRGBTransferEOTF(vec3(texel.rgb)) as unknown as THREE.Node<'vec3'>
  const colored = select<'vec3'>(hasColor.and(isPart), override, base)
  const blinkOn = fract(time.mul(BLINK_HZ)).lessThan(0.5)
  const blinked = select<'vec3'>(blinkOn, colored, colored.mul(0.25))
  const wave = sin(time.mul(Math.PI * 2 * PULSE_HZ))
    .mul(0.5)
    .add(0.5)
  const pulsed = vec3(mix(colored, vec3(1, 1, 1), wave.mul(0.55)))

  const material = options.lit
    ? new THREE.MeshStandardNodeMaterial({
        transparent: true,
        roughness: 0.75,
        metalness: 0,
        side: THREE.DoubleSide,
      })
    : new THREE.MeshBasicNodeMaterial({
        transparent: true,
        depthTest: false,
        depthWrite: false,
        side: THREE.DoubleSide,
      })
  const pulsing = select<'vec3'>(isPart.and(effect.equal(2)), pulsed, colored)
  material.colorNode = select<'vec3'>(isPart.and(effect.equal(1)), blinked, pulsing)
  material.opacityNode = instancedBufferAttribute(opacity)
  if (options.offsets) {
    const offset = textureLoad(options.offsets, ivec2(slot, int(instanceIndex)))
    material.positionNode = positionLocal.add(
      select<'vec3'>(isPart, vec3(offset.xyz), vec3(0, 0, 0)),
    )
  }
  return material
}
