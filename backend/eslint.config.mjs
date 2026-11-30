// Contrôle statique du frontend (OWASP ASVS V5.3 : encodage des sorties, DOM XSS) : construction DOM sans HTML,
// toute écriture HTML est une erreur (même règle que l'application principale de Bleuet).
import js from '@eslint/js';
import globals from 'globals';
import nounsanitized from 'eslint-plugin-no-unsanitized';

export default [
  { ignores: ['node_modules/**'] },
  {
    files: ['static/js/**/*.js'],
    languageOptions: { ecmaVersion: 2024, sourceType: 'module', globals: { ...globals.browser } },
    plugins: { 'no-unsanitized': nounsanitized },
    rules: {
      ...js.configs.recommended.rules,
      'no-eval': 'error',
      'no-implied-eval': 'error',
      'no-new-func': 'error',
      'no-script-url': 'error',
      'no-unused-vars': ['error', { args: 'none', caughtErrors: 'none' }],
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unsanitized/method': 'error',
      'no-unsanitized/property': 'error',
      'no-restricted-properties': ['error',
        { property: 'innerHTML', message: 'Construire le DOM avec h()' },
        { property: 'outerHTML', message: 'Construire le DOM avec h()' },
        { property: 'insertAdjacentHTML', message: 'Construire le DOM avec h()' }],
    },
  },
];
