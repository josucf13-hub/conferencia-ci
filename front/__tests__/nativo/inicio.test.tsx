import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { celular, servidor } from './celular';

// No Fechou Frete, quem está na estrada abre a Viagem da cópia do aparelho: sem sinal ou com o plano parado, a entrada fica.
beforeEach(() => {
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'a', renovacao: 'r-1', vence: Date.now() + 3600_000 }));
  celular.cofre.set('inicio', JSON.stringify({ marca: null, frete: true }));
});

it('sem sinal, o Início mantém a entrada do Frete', async () => {
  servidor(() => new TypeError('Failed to fetch'));
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByText('Sem sinal, dá para')).toBeTruthy();
  expect(screen.getByText('Abrir o Frete')).toBeTruthy();
});

it('com o plano parado, o Início mantém a entrada do Frete', async () => {
  const bloqueio = 'O pagamento do plano está atrasado desde 15/12/2026.';
  servidor(({ url }) => ({
    json: { message: url.endsWith('app_nativo.inicio') ? { marca: null, frete: true } : url.includes('meu_plano') ? { mostrar: true, situacao: 'Assinada', bloqueio } : [] },
  }));
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByText(bloqueio)).toBeTruthy();
  expect(screen.getByText('Abrir o Frete')).toBeTruthy();
});

it('Sair encerra a sessão no servidor, apaga a do cofre e volta para Entrar', async () => {
  const pedidos = servidor(({ url }) => ({ json: { message: url.endsWith('app_nativo.inicio') ? { marca: null, frete: true } : url.endsWith('posso_emitir') ? { pode: false, falta: [] } : [] } }));
  await renderRouter('./src/app', { initialUrl: '/eu' });
  const sair = await screen.findByRole('button', { name: 'Sair' });
  await act(async () => fireEvent.press(sair));
  const sim = await screen.findByRole('button', { name: 'Sim, sair' });
  await act(async () => fireEvent.press(sim));
  await waitFor(() => expect(screen).toHavePathname('/entrar'));
  expect(pedidos.find((p) => p.url.includes('revoke_token'))?.corpo).toContain('r-1');
  expect(celular.cofre.has('sessao')).toBe(false);
});

it('Termos por aceitar cobrem o app, e depois do aceite não voltam sem sinal', async () => {
  const termos = { versao: '1', ja_aceitou: false, vale_desde: null };
  const pedidos = servidor(({ url }) => ({
    json: { message: url.endsWith('app_nativo.inicio') ? { marca: null, frete: true, termos } : url.endsWith('texto_legal.aceitar') ? { falta: null } : [] },
  }));
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await fireEvent.press(await screen.findByRole('checkbox', { name: /Termos de uso/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar e continuar' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Aceitar e continuar' })).toBeNull());
  expect(pedidos.some((p) => p.url.endsWith('texto_legal.aceitar'))).toBe(true);
  // O que o próximo arranque sem sinal lê do cofre.
  expect(JSON.parse(celular.cofre.get('inicio')!)).toEqual({ marca: null, frete: true, termos: null });
});
