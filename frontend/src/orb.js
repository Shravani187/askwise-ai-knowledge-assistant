// Hero 3D scene: a "knowledge orb" of connected points with orbiting document cards.
// Reacts to the pointer and to scroll progress; renders one still frame when reduced motion is requested.
import * as THREE from 'three'

export function createOrb(canvas, { reduced = false } = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true })
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100)
  camera.position.set(0, 0, 7.2)
  const world = new THREE.Group() // shifted right on wide screens so the copy stays readable
  scene.add(world)
  const group = new THREE.Group()
  world.add(group)

  // Fibonacci sphere of points
  const N = 420
  const pts = []
  for (let i = 0; i < N; i++) {
    const y = 1 - (i / (N - 1)) * 2
    const r = Math.sqrt(1 - y * y)
    const t = Math.PI * (3 - Math.sqrt(5)) * i
    pts.push(new THREE.Vector3(Math.cos(t) * r, y, Math.sin(t) * r).multiplyScalar(2.2))
  }
  const pointGeo = new THREE.BufferGeometry().setFromPoints(pts)
  const colors = new Float32Array(N * 3)
  const a = new THREE.Color('#5eead4'), b = new THREE.Color('#a78bfa')
  pts.forEach((p, i) => a.clone().lerp(b, (p.y + 2.2) / 4.4).toArray(colors, i * 3))
  pointGeo.setAttribute('color', new THREE.BufferAttribute(colors, 3))
  group.add(new THREE.Points(pointGeo, new THREE.PointsMaterial({ size: 0.045, vertexColors: true, transparent: true, opacity: 0.95 })))

  // Connect near neighbours: the "knowledge graph"
  const seg = []
  for (let i = 0; i < N; i += 2)
    for (let j = i + 1; j < N; j += 3) if (pts[i].distanceTo(pts[j]) < 0.42) seg.push(pts[i], pts[j])
  const lines = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(seg),
    new THREE.LineBasicMaterial({ color: '#7dd3fc', transparent: true, opacity: 0.18 }))
  group.add(lines)

  // Glowing core
  const core = new THREE.Mesh(new THREE.IcosahedronGeometry(0.9, 1), new THREE.MeshBasicMaterial({ color: '#2dd4bf', wireframe: true, transparent: true, opacity: 0.35 }))
  group.add(core)
  const glow = new THREE.Mesh(new THREE.SphereGeometry(1.25, 32, 32), new THREE.MeshBasicMaterial({ color: '#0ea5e9', transparent: true, opacity: 0.08 }))
  group.add(glow)

  // Orbiting document cards (rounded planes with a line pattern)
  const cardTex = (() => {
    const c = document.createElement('canvas')
    c.width = 128, c.height = 160
    const g = c.getContext('2d')
    g.fillStyle = 'rgba(15,23,42,.85)'; g.beginPath(); g.roundRect(4, 4, 120, 152, 14); g.fill()
    g.strokeStyle = 'rgba(94,234,212,.9)'; g.lineWidth = 3; g.stroke()
    g.fillStyle = 'rgba(226,232,240,.75)'
    for (let i = 0; i < 6; i++) g.fillRect(18, 30 + i * 18, i === 0 ? 60 : 92 - (i % 3) * 14, 6)
    return new THREE.CanvasTexture(c)
  })()
  const cards = [...Array(5)].map((_, i) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(0.55, 0.69), new THREE.MeshBasicMaterial({ map: cardTex, transparent: true, side: THREE.DoubleSide }))
    m.userData = { angle: (i / 5) * Math.PI * 2, tilt: (i - 2) * 0.35, radius: 2.7 + (i % 2) * 0.3 }
    world.add(m)
    return m
  })

  const pointer = { x: 0, y: 0 }
  let progress = 0 // 0..1 scroll progress through the hero, set by the page
  const onMove = (e) => { pointer.x = e.clientX / innerWidth - 0.5; pointer.y = e.clientY / innerHeight - 0.5 }
  addEventListener('pointermove', onMove, { passive: true })

  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    camera.position.z = w < 640 ? 9 : 7.2
    world.position.x = w > 900 ? 2.4 : 0
    camera.updateProjectionMatrix()
  }
  const ro = new ResizeObserver(resize)
  ro.observe(canvas)
  resize()

  const clock = new THREE.Clock()
  let raf = 0
  function frame() {
    const t = clock.getElapsedTime()
    group.rotation.y = t * 0.12 + progress * Math.PI * 1.2 + pointer.x * 0.6
    group.rotation.x = pointer.y * 0.4 + progress * 0.5
    group.scale.setScalar(1 - progress * 0.25)
    core.rotation.x = t * 0.4
    glow.material.opacity = 0.07 + Math.sin(t * 2) * 0.025
    cards.forEach((m) => {
      const u = m.userData, ang = u.angle + t * 0.25 + progress * 2
      m.position.set(Math.cos(ang) * u.radius, Math.sin(ang * 1.3) * 0.6 + u.tilt, Math.sin(ang) * u.radius * 0.6)
      m.lookAt(camera.position)
    })
    renderer.render(scene, camera)
    if (!reduced) raf = requestAnimationFrame(frame)
  }
  frame()

  return {
    setProgress(p) { progress = p; if (reduced) frame() },
    destroy() { cancelAnimationFrame(raf); ro.disconnect(); removeEventListener('pointermove', onMove); renderer.dispose() },
  }
}
