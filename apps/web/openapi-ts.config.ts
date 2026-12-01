import { defineConfig } from '@hey-api/openapi-ts';

// Generated from the committed backend contract (scripts/export_openapi.py). Never edit output by hand.
export default defineConfig({
  input: '../../shared/contracts/openapi.json',
  output: { path: './src/api/generated', postProcess: ['prettier'] },
  plugins: ['@hey-api/typescript', '@hey-api/sdk', { name: '@hey-api/client-fetch', baseUrl: false }],
});
