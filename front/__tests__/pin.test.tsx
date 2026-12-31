import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';

import { ProtecaoPin } from '../src/pin';

const CHAVE = 'CHAVE-PUBLICA-DESTE-APARELHO';
jest.mock('../src/aparelho', () => ({ chavePublica: async () => 'CHAVE-PUBLICA-DESTE-APARELHO', assinatura: async (acao: string, referencia: string) => ({ 'X-Teste': `${acao}|${referencia}` }) }));

// Formato de rota.nucleo.aparelho.meu_aparelho e pedir_pin (rota/nucleo/test_aparelho.py).
let meu: { chave_publica: string | null; pin: boolean; pin_travado: boolean };
let recusa = '';
const pedidos: { corpo: unknown; cabecalhos: Record<string, string> }[] = [];
beforeEach(() => {
  recusa = '';
  pedidos.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string; headers?: Record<string, string> }) => {
    if (!url.endsWith('pedir_pin')) return { ok: true, status: 200, json: async () => ({ message: meu }) };
    const corpo = JSON.parse(init!.body!);
    pedidos.push({ corpo, cabecalhos: init!.headers! });
    if (recusa) return { ok: false, status: 401, json: async () => ({ message: { erro: recusa } }) };
    meu = { ...meu, pin: Boolean(corpo.ligado) };
    return { ok: true, status: 200, json: async () => ({ message: meu }) };
  }) as unknown as typeof fetch;
});
const chave = () => screen.findByRole('switch', { name: 'Pedir PIN para emitir em outro celular' });

it('nasce desligada; ligar cria o PIN com a assinatura deste aparelho', async () => {
  meu = { chave_publica: CHAVE, pin: false, pin_travado: false };
  await render(<ProtecaoPin />);
  await fireEvent.press(await chave());
  await fireEvent.changeText(screen.getByLabelText('Crie um PIN de 6 números'), '481729');
  await fireEvent.press(screen.getByRole('button', { name: 'Ligar o PIN' }));
  await waitFor(() => expect(pedidos[0]?.corpo).toEqual({ ligado: 1, pin_secret: '481729' }));
  expect(pedidos[0].cabecalhos).toMatchObject({ 'X-Teste': 'Pedir PIN|conta' });
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Ligar o PIN' })).toBeNull());
});

it('o PIN errado não desliga', async () => {
  meu = { chave_publica: CHAVE, pin: true, pin_travado: false };
  recusa = 'PIN errado.';
  await render(<ProtecaoPin />);
  await fireEvent.press(await chave());
  await fireEvent.changeText(screen.getByLabelText('Seu PIN'), '730418');
  await fireEvent.press(screen.getByRole('button', { name: 'Desligar o PIN' }));
  expect(await screen.findByText('PIN errado.')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Desligar o PIN' })).toBeTruthy();
});

it('em outro aparelho, só mostra o estado', async () => {
  meu = { chave_publica: 'OUTRA', pin: true, pin_travado: false };
  await render(<ProtecaoPin />);
  expect(await screen.findByText('Mude pelo aparelho que emite')).toBeTruthy();
  expect(screen.getByText('Ligado')).toBeTruthy();
  expect(screen.queryByRole('switch')).toBeNull();
});
