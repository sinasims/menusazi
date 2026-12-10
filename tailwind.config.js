/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './templates/**/*.html',
    './apps/**/templates/**/*.html',
    './static/src/**/*.js',
  ],
  darkMode: 'class', // dark class is toggled by JS for the "auto" theme mode
  theme: {
    extend: {
      fontFamily: {
        sans: ['Vazirmatn', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
      colors: {
        // Warm coffee palette — the platform's brand identity
        coffee: {
          50: '#faf6f1',
          100: '#f3e9df',
          200: '#e6d1bd',
          300: '#d5b193',
          400: '#c18d67',
          500: '#b1744c',
          600: '#a36241',
          700: '#874e37',
          800: '#6d4031',
          900: '#59362a',
          950: '#2f1a15',
        },
        // Ember / amber accent for CTAs and highlights
        gold: {
          300: '#fcd34d',
          400: '#fbbf24',
          500: '#f59e0b',
          600: '#d97706',
          700: '#b45309',
        },
      },
      boxShadow: {
        soft: '0 2px 15px -3px rgba(47, 26, 21, 0.08), 0 4px 6px -4px rgba(47, 26, 21, 0.06)',
        lift: '0 10px 40px -12px rgba(47, 26, 21, 0.25)',
        glass: '0 8px 32px rgba(47, 26, 21, 0.08), inset 0 1px 0 rgba(255,255,255,0.6)',
        panel: '0 20px 60px -15px rgba(47, 26, 21, 0.18), 0 1px 0 rgba(255,255,255,0.7) inset',
      },
      keyframes: {
        'fade-up': {
          '0%': {opacity: '0', transform: 'translateY(16px)'},
          '100%': {opacity: '1', transform: 'translateY(0)'},
        },
        'float-in': {
          '0%': {opacity: '0', transform: 'translateY(10px) scale(0.985)'},
          '100%': {opacity: '1', transform: 'translateY(0) scale(1)'},
        },
      },
      animation: {
        'fade-up': 'fade-up 0.6s ease-out both',
        'float-in': 'float-in 0.45s cubic-bezier(.2,.8,.2,1) both',
      },
    },
  },
  plugins: [],
};
