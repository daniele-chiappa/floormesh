/**
 * Patterns drawn over a fill, in its colour (ADR-0062): `grass` for a lawn, and bricks on
 * the faces of a wall whose type says so (iteration 19).
 *
 * Worked out from the position in the material (TSL), so that the merged buffers of the
 * plan and of the walls need no texture coordinates and 2D and 3D draw it alike: a lawn's
 * patches, a few metres across, its tufts and its blades, each fading out where its cycles
 * are narrower than two pixels, so that the lawn does not shimmer when seen from afar.
 */

import * as THREE from 'three/webgpu'
import {
  abs,
  attribute,
  float,
  floor,
  fract,
  fwidth,
  hash,
  max,
  mix,
  mod,
  mx_noise_float,
  normalLocal,
  positionLocal,
  positionWorld,
  smoothstep,
  vec3,
} from 'three/tsl'

import type { Style } from '@floormesh/contracts'

/** Cycles a metre: a lawn's patches, its tufts and its blades. */
const PATCHES = 0.35
const TUFTS = 3
const BLADES = 14

/** A brick's length and a course's height with their joint, and the joint, in metres: UNI
 * bricks, 25 × 5.5 cm, laid with 1 cm of mortar. */
const BRICK = 0.26
const COURSE = 0.065
const JOINT = 0.01
/** The mortar's light grey. */
const MORTAR = '#cfccc6'

/** `material` with `style`'s pattern over its colour; as it was without one. */
export function patterned<M extends THREE.NodeMaterial>(material: M, style: Style): M {
  if (style.pattern !== 'grass') return material
  const at = positionWorld.xz
  const pixel = fwidth(at.x) // metres a pixel
  // A detail fades out as its cycles get narrower than two pixels.
  const seen = (cycles: number) => float(1).sub(smoothstep(0.15, 0.5, pixel.mul(cycles)))
  const shade = mx_noise_float(at.mul(PATCHES))
    .mul(0.1)
    .add(mx_noise_float(at.mul(TUFTS)).mul(0.1).mul(seen(TUFTS)))
    .add(mx_noise_float(at.mul(BLADES)).mul(0.12).mul(seen(BLADES)))
  const fill = new THREE.Color(style.fill ?? '#8db86b') // linear, as the material's colour
  material.colorNode = vec3(fill.r, fill.g, fill.b).mul(shade.add(1))
  return material
}

/**
 * `material` with bricks over `style`'s colour on the faces its geometry's `_brick`
 * attribute says (1): laid along each face in courses, every other course shifted by half a
 * brick, each brick a little lighter or darker than the next. The joints fade out where
 * they get narrower than a pixel, then the bricks where a course does, to the plain colour.
 */
export function bricked<M extends THREE.NodeMaterial>(material: M, style: Style): M {
  // Along a vertical face, and up from the floor: the face's normal turned a quarter left.
  const along = positionLocal.x.mul(normalLocal.z.negate()).add(positionLocal.z.mul(normalLocal.x))
  const up = positionLocal.y
  const course = floor(up.div(COURSE))
  const bricks = along.div(BRICK).add(mod(course, 2).mul(0.5))
  const pixel = max(fwidth(along), fwidth(up)) // metres a pixel
  // 1 inside a brick, 0 in its joints: from the middle of the brick, along and up.
  const inside = (offset: Parameters<typeof smoothstep>[2], size: number) => {
    const edge = (size - JOINT) / 2
    return float(1).sub(smoothstep(pixel.mul(-0.5).add(edge), pixel.mul(0.5).add(edge), offset))
  }
  const brick = inside(abs(fract(bricks).sub(0.5)).mul(BRICK), BRICK).mul(
    inside(abs(fract(up.div(COURSE)).sub(0.5)).mul(COURSE), COURSE),
  )
  const joints = float(1).sub(smoothstep(0.3, 1, pixel.div(JOINT)))
  const shades = float(1).sub(smoothstep(0.1, 0.25, pixel.div(COURSE)))
  const shade = hash(floor(bricks).add(course.mul(1031)))
    .sub(0.5)
    .mul(0.16)
    .mul(shades)
    .add(1)
  const fill = new THREE.Color(style.fill ?? '#b5653f') // linear, as the material's colour
  const mortar = new THREE.Color(MORTAR)
  const plain = vec3(fill.r, fill.g, fill.b)
  const laid = mix(vec3(mortar.r, mortar.g, mortar.b), plain.mul(shade), mix(1, brick, joints))
  material.colorNode = mix(plain, laid, attribute('_brick', 'float'))
  return material
}
