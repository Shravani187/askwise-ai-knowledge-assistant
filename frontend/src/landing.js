import gsap from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { createApi } from './api.js'
import { mountChat } from './chat.js'
import { createOrb } from './orb.js'
import './styles/landing.scss'

gsap.registerPlugin(ScrollTrigger)
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches

let orb
try {
  orb = createOrb(document.querySelector('.orb'), { reduced })
} catch {
  document.querySelector('.orb').remove() // no WebGL: the hero still reads fine without it
}

if (!reduced) {
  gsap.from('.hero-copy > *', { y: 28, opacity: 0, duration: 0.9, stagger: 0.12, ease: 'power3.out' })
  ScrollTrigger.create({ trigger: '#hero', start: 'top top', end: 'bottom top', scrub: true, onUpdate: (s) => orb?.setProgress(s.progress) })
  gsap.utils.toArray('.reveal').forEach((el) =>
    gsap.from(el, { y: 40, opacity: 0, duration: 0.8, ease: 'power2.out', scrollTrigger: { trigger: el, start: 'top 85%' } }))
  gsap.to('.scroll-hint', { opacity: 0, scrollTrigger: { trigger: '#hero', start: 'top top', end: '20% top', scrub: true } })
}

// ?assistant=<slug> lets each workspace share a public chat link that reuses this page
const slug = new URLSearchParams(location.search).get('assistant') || 'bloom-dental'
mountChat(document.getElementById('demo-chat'), {
  api: createApi(), slug, title: 'Assistant',
  ...(slug !== 'bloom-dental' && { suggestions: ['What do you offer?', 'What are your prices?', 'Book an appointment'] }),
})
