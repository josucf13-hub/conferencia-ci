import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { defineConfig, devices } from '@playwright/test';

import { BASE } from './e2e/apoio';

// Contra a demonstração já servida (`dev/wt demo PORTA`), em tamanho de celular. Guia: docs/como-testar.md.
export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/semear.ts',
  workers: 1, // um site só, com os dados do seed: os testes não podem correr juntos
  timeout: 60_000,
  reporter: 'list',
  outputDir: join(tmpdir(), 'rota-e2e'), // fora do app: o bench serve recarrega a cada .zip novo (o trace) dentro dele
  // O fuso de quem usa o app: a máquina do CI está em UTC.
  use: { baseURL: BASE, trace: 'retain-on-failure', timezoneId: 'America/Sao_Paulo' },
  projects: [
    { name: 'chromium', use: { ...devices['Pixel 7'] } },
    { name: 'webkit', use: { ...devices['iPhone 14'] } },
  ],
});
