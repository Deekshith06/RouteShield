import type { Config } from 'tailwindcss'

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#090D16', panel: '#111827', border: '#263247',
        safe: '#10B981', elevated: '#F59E0B', blocked: '#EF4444',
      },
      fontFamily: { sans: ['Inter', 'sans-serif'], mono: ['JetBrains Mono', 'monospace'] },
    },
  },
} satisfies Config
