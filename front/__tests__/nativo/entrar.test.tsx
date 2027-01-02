import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import { celular, servidor } from './celular';

// A tela Entrar do app instalado (#99), do toque em Entrar ao menu.
const token = { json: { access_token: 'acesso-1', refresh_token: 'renovacao-1', expires_in: 3600 } };
const respostas = (url: string) => {
  if (url.endsWith('get_token')) return token;
  if (url.endsWith('app_nativo.inicio')) return { json: { message: { marca: 'SIMULADO, SEM VALOR FISCAL', frete: true } } };
  return { json: { message: { situacao: 'Não verificada' } } };
};

it('entra pelo navegador e cai no menu, com a marca do Simulado e a entrada do Frete', async () => {
  celular.abrirNavegador.mockImplementation(async (url, volta) => {
    const pedido = new URLSearchParams(new URL(url, 'https://app.exemplo').searchParams.get('app')!);
    return { type: 'success', url: `${volta}?code=codigo-1&state=${pedido.get('state')}` };
  });
  servidor((p) => respostas(p.url));
  await renderRouter('./src/app', { initialUrl: '/entrar' });

  expect(await screen.findByText('SIMULADO, SEM VALOR FISCAL')).toBeTruthy();
  expect(screen.getByText('Fechou Frete')).toBeTruthy(); // a marca deste app; o navegador mostra Nota Fácil Caminhoneiro
  expect(screen.queryByLabelText('CPF')).toBeNull(); // o CPF e o código são digitados no navegador
  const entrar = await screen.findByRole('button', { name: 'Entrar' });
  await act(async () => fireEvent.press(entrar));

  expect(await screen.findByText('Criar nota')).toBeTruthy();
  expect(screen.getByText('Frete')).toBeTruthy();
  expect(await screen.findByText(/conta não verificada/i)).toBeTruthy();
});
