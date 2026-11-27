export default {content: [
  './index.html',
  './src/**/*.{js,ts,jsx,tsx}'
],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        // One typeface everywhere; numbers stay aligned via tabular figures (see index.css).
        mono: ['Inter', 'system-ui', 'sans-serif'],
      },
      colors: {
        canvas: 'rgb(var(--canvas) / <alpha-value>)',
        surface: 'rgb(var(--surface) / <alpha-value>)',
        raised: 'rgb(var(--raised) / <alpha-value>)',
        line: 'rgb(var(--line) / <alpha-value>)',
        ink: 'rgb(var(--ink) / <alpha-value>)',
        muted: 'rgb(var(--muted) / <alpha-value>)',
        up: 'rgb(var(--up) / <alpha-value>)',
        down: 'rgb(var(--down) / <alpha-value>)',
        accent: 'rgb(var(--accent) / <alpha-value>)',
        primary: 'rgb(var(--primary) / <alpha-value>)',
      },
      boxShadow: { panel: '0 2px 12px rgb(20 29 53 / 0.035)' },
      // One corner size everywhere (--radius in design-system.css); rounded-full and rounded-sm stay as they are.
      borderRadius: { DEFAULT: '6px', md: '6px', lg: '6px', xl: '6px', '2xl': '6px', '3xl': '6px' },
    },
  },
}
