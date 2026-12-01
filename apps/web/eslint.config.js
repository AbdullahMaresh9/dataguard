import js from '@eslint/js';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';
import tseslint from 'typescript-eslint';

// Packages whose import is a hard architecture violation (ADR-012, ADR-025, NFR offline).
const forbiddenImports = [
  {
    group: ['ag-grid-enterprise', 'ag-grid-enterprise/*', '@ag-grid-enterprise/*'],
    message: 'AG Grid Enterprise is forbidden (ADR-012): Community modules only.',
  },
  { group: ['axios'], message: 'Use the generated @hey-api client (src/api).' },
  {
    group: ['@fontsource-variable/*', 'https://*', 'http://*'],
    message: 'No remote or unapproved assets (offline).',
  },
];

export default tseslint.config(
  { ignores: ['dist', 'coverage', 'src/api/generated', 'node_modules'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.strictTypeChecked],
    languageOptions: {
      ecmaVersion: 2023,
      globals: globals.browser,
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'no-restricted-imports': ['error', { patterns: forbiddenImports }],
      'no-restricted-globals': [
        'error',
        { name: 'localStorage', message: 'No persistent browser storage of workspace data.' },
      ],
      '@typescript-eslint/restrict-template-expressions': ['error', { allowNumber: true }],
    },
  },
  {
    files: ['*.config.{ts,js}'],
    languageOptions: { globals: globals.node },
  },
);
