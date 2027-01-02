import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { Linking } from 'react-native';

// O aceite dos Termos de uso cobre o app até a pessoa aceitar. As regras são do servidor (texto_legal/test_texto_legal.py).
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));

const pagina = globalThis as { rota?: Record<string, unknown> };
let corpos: Record<string, unknown>;
beforeEach(() => {
  corpos = {};
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    corpos[url.split('?')[0].split('.').pop() as string] = init?.body ? JSON.parse(init.body) : null;
    return { ok: true, json: async () => ({ message: { falta: null } }) };
  }) as unknown as typeof fetch;
});
afterEach(() => delete pagina.rota);

it('conta que ainda não aceitou: só passa com a caixa marcada, e pode sair', async () => {
  pagina.rota = { csrf: 'x', termos: { versao: '1.0', ja_aceitou: false, vale_desde: null } };
  await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(screen.getByRole('checkbox', { name: 'Li e aceito os Termos de uso' })).not.toBeChecked();
  expect(screen.getByRole('button', { name: 'Sair' })).toBeOnTheScreen();
  expect(screen.queryByRole('button', { name: 'Agora não' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar e continuar' }));
  expect(await screen.findByText('Marque que você leu e aceita os Termos de uso.')).toBeOnTheScreen();
  expect(corpos).not.toHaveProperty('aceitar');

  const abrir = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  await fireEvent.press(screen.getByRole('link', { name: 'Ler os Termos de uso' }));
  expect(abrir).toHaveBeenCalledWith('/termos');

  await fireEvent.press(screen.getByRole('checkbox', { name: 'Li e aceito os Termos de uso' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar e continuar' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Aceitar e continuar' })).toBeNull());
  expect(corpos.aceitar).toEqual({ versao: '1.0' });
});

it('versão nova: diz desde quando vale e deixa para depois, porque encerrar e cancelar não esperam', async () => {
  pagina.rota = { csrf: 'x', termos: { versao: '2.0', ja_aceitou: true, vale_desde: '2027-02-10' } };
  await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(screen.getByText(/Ela vale a partir de 10\/02\/2027\./)).toBeOnTheScreen();
  await fireEvent.press(screen.getByRole('button', { name: 'Agora não' }));
  expect(screen.queryByRole('button', { name: 'Aceitar e continuar' })).toBeNull();
  expect(corpos).not.toHaveProperty('aceitar');
});
