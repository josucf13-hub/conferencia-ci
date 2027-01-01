import { act, renderRouter, screen } from 'expo-router/testing-library';
import { StyleSheet } from 'react-native';

import { mudarMarca } from '../src/marca';

jest.mock('react-native-safe-area-context', () => ({
  ...jest.requireActual('react-native-safe-area-context'),
  useSafeAreaInsets: () => ({ top: 24, bottom: 48, left: 0, right: 0 }),
}));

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

// O KeyboardAvoidingView troca o paddingBottom do próprio estilo pela altura do teclado: a margem fica fora dele (#99).
it('no celular a tela termina acima dos botões do sistema', async () => {
  (globalThis as { rota?: unknown }).rota = { marca: 'SIMULADO, SEM VALOR FISCAL' };
  await renderRouter('./src/app', { initialUrl: '/entrar' });

  let embaixo = 0;
  for (let no = screen.getByText('SIMULADO, SEM VALOR FISCAL').parent; no; no = no.parent) {
    embaixo = Math.max(embaixo, Number(StyleSheet.flatten(no.props.style)?.paddingBottom ?? 0));
  }
  expect(embaixo).toBe(48);
});

it('trocar o certificado fictício pelo de verdade troca a marca sem recarregar a página', async () => {
  (globalThis as { rota?: unknown }).rota = { csrf: 'x', marca: 'SIMULADO, SEM VALOR FISCAL' };
  await renderRouter('./src/app', { initialUrl: '/entrar' });
  await act(async () => mudarMarca('HOMOLOGAÇÃO DA SEFAZ, SEM VALOR FISCAL'));

  expect(screen.getByText('HOMOLOGAÇÃO DA SEFAZ, SEM VALOR FISCAL')).toBeTruthy();
  expect(screen.queryByText('SIMULADO, SEM VALOR FISCAL')).toBeNull();
  expect((globalThis as { rota?: { csrf?: string } }).rota?.csrf).toBe('x');
});
