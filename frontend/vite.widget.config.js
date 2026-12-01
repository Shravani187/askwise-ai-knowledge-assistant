// Builds the embeddable widget as one self-contained script: dist/widget.js
import { defineConfig } from 'vite'
export default defineConfig({
  build: { emptyOutDir: false, lib: { entry: 'src/widget.js', name: 'AskwiseWidget', formats: ['iife'], fileName: () => 'widget.js' } },
})
