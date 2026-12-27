/** Tailwind compilado no build (sem Play no navegador, sem unsafe-eval).
 * Regenerar: npm install && npm run css
 * Varre templates e JS (classes montadas em string tambem entram). */
module.exports = {
  content: [
    './templates/**/*.html',
    './static/js/**/*.js',
  ],
  theme: {
    extend: {
      colors: {
        primary: {50:'#fffbeb',100:'#fef3c7',200:'#fde68a',300:'#fcd34d',400:'#ffd000',500:'#ffd000',600:'#e6bc00',700:'#b45309',800:'#92400e',900:'#78350f'}
      }
    }
  },
  plugins: [],
};
