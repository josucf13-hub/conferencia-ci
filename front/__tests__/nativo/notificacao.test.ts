import { renderHook, waitFor } from '@testing-library/react-native';

import { celular, servidor, type Pedido } from './celular';

// A notificação do celular no app instalado (#121), com o contrato do expo-notifications 58. Nada vai para a rede.
const mockAparelho = { deixou: false, pede: jest.fn(), canal: jest.fn(), endereco: jest.fn(), toque: null as unknown, limpar: jest.fn(), jeito: jest.fn() };
jest.mock('expo-notifications', () => ({
  AndroidImportance: { HIGH: 6 },
  setNotificationHandler: (h: unknown) => mockAparelho.jeito(h),
  setNotificationChannelAsync: async (...dados: unknown[]) => void mockAparelho.canal(...dados),
  getPermissionsAsync: async () => ({ granted: mockAparelho.deixou }),
  requestPermissionsAsync: async () => mockAparelho.pede(),
  getDevicePushTokenAsync: async () => mockAparelho.endereco(),
  getExpoPushTokenAsync: () => { throw new Error('o serviço da Expo não entra'); },
  useLastNotificationResponse: () => mockAparelho.toque,
  clearLastNotificationResponse: () => mockAparelho.limpar(),
}));
const mockIr = jest.fn();
jest.mock('expo-router', () => ({ router: { push: (para: string) => mockIr(para), replace: jest.fn() } }));

const abrir = () => require('../../src/notificacao.native') as typeof import('../../src/notificacao.native');
const REGISTRAR = 'rota.nucleo.avisos.registrar_celular';
const registros = (pedidos: Pedido[]) => pedidos.filter((p) => p.url.endsWith(REGISTRAR)).map((p) => JSON.parse(p.corpo));
const logar = () => celular.cofre.set('sessao', JSON.stringify({ acesso: 'acesso-1', renovacao: 'renovacao-1', vence: Date.now() + 3_600_000 }));
let aberto: ReturnType<typeof abrir>; // com o mesmo React do renderHook, de antes do resetModules
beforeAll(() => void (aberto = abrir()), 120_000); // a primeira carga, sem cache, não conta no tempo de um teste
beforeEach(() => {
  jest.resetModules();
  mockAparelho.deixou = false;
  mockAparelho.toque = null;
  mockAparelho.pede.mockReset().mockImplementation(() => ({ granted: (mockAparelho.deixou = true) }));
  mockAparelho.endereco.mockReset().mockResolvedValue({ type: 'android', data: 'token-ficticio' });
  mockAparelho.canal.mockReset();
  mockIr.mockReset();
});
const ok = () => ({ json: { message: { registrado: true } } });

it('abrir o app não pede permissão nem endereço', async () => {
  logar();
  const pedidos = servidor(ok);
  await abrir().registrar();
  expect([mockAparelho.pede.mock.calls.length, mockAparelho.endereco.mock.calls.length, pedidos.length]).toEqual([0, 0, 0]);
});

it('ligar cria o canal, pede ao sistema e registra o endereço do sistema, com a sessão de quem entrou', async () => {
  logar();
  const pedidos = servidor(ok);
  await abrir().ligar();
  expect(mockAparelho.canal.mock.invocationCallOrder[0]).toBeLessThan(mockAparelho.pede.mock.invocationCallOrder[0]);
  expect(registros(pedidos)).toEqual([{ token: 'token-ficticio', sistema: 'android' }]);
  expect(pedidos[0].cabecalhos).toMatchObject({ Authorization: 'Bearer acesso-1' });
});

it('com a permissão já dada, abrir o app registra de novo; sem login, não', async () => {
  mockAparelho.deixou = true;
  const pedidos = servidor(ok);
  await abrir().registrar();
  expect(pedidos).toEqual([]);
  logar();
  jest.resetModules();
  await abrir().registrar();
  expect(registros(pedidos)).toHaveLength(1);
});

it('negada, ou sem a conta do Google e da Apple no build, explica e não registra', async () => {
  logar();
  const pedidos = servidor(ok);
  mockAparelho.pede.mockReturnValue({ granted: false });
  await expect(abrir().ligar()).rejects.toThrow('nos ajustes do aparelho');
  mockAparelho.pede.mockImplementation(() => ({ granted: (mockAparelho.deixou = true) }));
  mockAparelho.endereco.mockRejectedValue(new Error('Default FirebaseApp is not initialized'));
  await expect(abrir().ligar()).rejects.toThrow('Os avisos continuam nesta tela');
  expect(pedidos).toEqual([]);
});

it('o toque abre a tela Avisos, uma vez, e só depois que o app está pronto', async () => {
  logar();
  mockAparelho.toque = { actionIdentifier: 'default' };
  const { rerender } = await renderHook(({ pronto }: { pronto: boolean }) => aberto.useToque(pronto), { initialProps: { pronto: false } });
  expect(mockAparelho.limpar).not.toHaveBeenCalled();
  await rerender({ pronto: true });
  await waitFor(() => expect(mockIr.mock.calls).toEqual([['/frete/avisos']]));
  expect(mockAparelho.limpar).toHaveBeenCalledTimes(1);
});

it('no app da Nota nada liga', async () => {
  process.env.EXPO_PUBLIC_APP = 'nota';
  mockAparelho.jeito.mockReset();
  mockAparelho.deixou = true;
  logar();
  const pedidos = servidor(ok);
  const app = abrir();
  await app.ligar();
  await app.registrar();
  delete process.env.EXPO_PUBLIC_APP;
  expect([app.TEM, pedidos, mockAparelho.jeito.mock.calls.length, mockAparelho.canal.mock.calls.length]).toEqual([false, [], 0, 0]);
});
