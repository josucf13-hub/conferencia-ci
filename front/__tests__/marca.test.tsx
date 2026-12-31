import { act, renderRouter, screen } from 'expo-router/testing-library';

import { mudarMarca } from '../src/marca';

// O servidor põe `globalThis.rota` no index.html (rota/web.py); no Simulado, com a marca.
afterEach(() => {
  delete (globalThis as { rota?: unknown }).rota;
});

it('no Simulado toda tela mostra SIMULADO, SEM VALOR FISCAL', async () => {
  (globalThis as { rota?: unknown }).rota = { marca: 'SIMULADO, SEM VALOR FISCAL' };
  await renderRouter('./src/app', { initialUrl: '/entrar' });

  expect(screen.getByText('SIMULADO, SEM VALOR FISCAL')).toBeTruthy();
});

it('fora do Simulado a marca não aparece', async () => {
  (globalThis as { rota?: unknown }).rota = { marca: null };
  await renderRouter('./src/app', { initialUrl: '/entrar' });

  expect(screen.queryByText('SIMULADO, SEM VALOR FISCAL')).toBeNull();
});

it('trocar o certificado fictício pelo de verdade troca a marca sem recarregar a página', async () => {
  (globalThis as { rota?: unknown }).rota = { csrf: 'x', marca: 'SIMULADO, SEM VALOR FISCAL' };
  await renderRouter('./src/app', { initialUrl: '/entrar' });
  await act(async () => mudarMarca('HOMOLOGAÇÃO DA SEFAZ, SEM VALOR FISCAL'));

  expect(screen.getByText('HOMOLOGAÇÃO DA SEFAZ, SEM VALOR FISCAL')).toBeTruthy();
  expect(screen.queryByText('SIMULADO, SEM VALOR FISCAL')).toBeNull();
  expect((globalThis as { rota?: { csrf?: string } }).rota?.csrf).toBe('x');
});
