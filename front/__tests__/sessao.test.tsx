// A sessão que acaba no meio do uso: outro aparelho passou a emitir. O servidor marca a recusa com X-Rota-Sem-Sessao
// (rota/nucleo/test_entrar.py).
import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { listar } from '../src/rascunho-guardado';
import { marcarSessao } from '../src/sinal';

jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'danfe.jpg', uri: 'blob:x', mimeType: 'image/jpeg', file: { type: 'image/jpeg', size: 4 } }] }),
}));
jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>) => void lista.set(id, corpo),
    listar: async () => [...lista].map(([id, corpo]) => ({ id, corpo })),
    remover: async (id: string) => void lista.delete(id),
    assumirAparelho: async () => false,
  };
});

const SAIU = 'Você saiu deste aparelho.';
let logada: boolean;
let chamadas: string[];

function servidor(outras: Record<string, () => unknown> = {}) {
  chamadas = [];
  globalThis.fetch = (async (url: string, pedido?: { method?: string }) => {
    const metodo = url.split('?')[0].split('/').pop()!;
    chamadas.push(`${pedido?.method ?? 'GET'} ${metodo}`);
    const responde = (status: number, message: unknown, cabecalhos = {}) =>
      ({ ok: status < 300, status, headers: new Headers(cabecalhos), json: async () => (status < 300 ? { message } : { _server_messages: '[]' }) });
    if (metodo.startsWith('rota.nucleo.entrar.')) {
      if (metodo.endsWith('.entrar')) logada = true;
      return responde(200, {});
    }
    if (!logada) return responde(403, null, { 'X-Rota-Sem-Sessao': '1' });
    if (outras[metodo]) return outras[metodo]();
    if (metodo.endsWith('chamado.meus')) return responde(200, { email: 'jose@exemplo.com.br', chamados: [] });
    return responde(200, metodo.includes('listar') ? [] : {});
  }) as unknown as typeof fetch;
}

async function entrarDeNovo() {
  await fireEvent.press(screen.getByRole('button', { name: 'Entrar' }));
  await fireEvent.changeText(await screen.findByLabelText('CPF'), '52998224725');
  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  await fireEvent.changeText(await screen.findByLabelText('Código'), '123456');
}

beforeEach(() => {
  jest.useRealTimers();
  logada = true;
  marcarSessao(true);
});

it('a ação avisa, o texto escrito fica, e depois do código a pessoa volta à mesma tela', async () => {
  servidor();
  await renderRouter('./src/app', { initialUrl: '/chamados' });
  const campo = await screen.findByLabelText('O que aconteceu?');
  await fireEvent.changeText(campo, 'A nota de ontem sumiu.');

  logada = false;
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir chamado' }));
  expect(await screen.findByText(SAIU)).toBeTruthy();
  expect(screen.getByText(/outro aparelho passou a emitir as suas Notas/)).toBeTruthy();
  expect(screen.queryByText('Não deu certo. Tente de novo.')).toBeNull();

  await entrarDeNovo();
  await waitFor(() => expect(screen).toHavePathname('/chamados'));
  expect(screen.queryByText(SAIU)).toBeNull();
  expect(screen.getByDisplayValue('A nota de ontem sumiu.')).toBeTruthy();
});

it('a tela que abriu sem sessão se completa sozinha depois do código', async () => {
  logada = false;
  servidor();
  await renderRouter('./src/app', { initialUrl: '/chamados' });
  expect(await screen.findByText(SAIU)).toBeTruthy();
  expect(screen.queryByText(/jose@exemplo/)).toBeNull();

  await entrarDeNovo();
  expect(await screen.findByText(/jose@exemplo/)).toBeTruthy();
});

it('recusa de quem está logado e falta de sinal não são sessão que acabou', async () => {
  const recusa = { _server_messages: JSON.stringify([JSON.stringify({ message: 'Esta Nota não é sua.' })]) };
  servidor({ 'rota.nucleo.chamado.meus': () => ({ ok: false, status: 403, headers: new Headers(), json: async () => recusa }) });
  await renderRouter('./src/app', { initialUrl: '/chamados' });
  expect(await screen.findByText('Esta Nota não é sua.')).toBeTruthy();
  expect(screen.queryByText(SAIU)).toBeNull();
});

it.each([['/chamados', '/chamados'], ['//site-de-fora.com', '/inicio'], ['https://site-de-fora.com', '/inicio']])(
  'o app fechado no meio do código volta para a tela, e só dentro do app: %s', async (volta, chega) => {
    logada = false;
    servidor();
    await renderRouter('./src/app', { initialUrl: `/entrar?volta=${encodeURIComponent(volta)}` });
    await fireEvent.changeText(await screen.findByLabelText('CPF'), '52998224725');
    await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
    await fireEvent.changeText(await screen.findByLabelText('Código'), '123456');
    await waitFor(() => expect(screen).toHavePathname(chega));
  });

it('a foto da DANFE não vira "Não deu para ler"', async () => {
  servidor();
  await renderRouter('./src/app', { initialUrl: '/nota' });
  const foto = await screen.findByRole('button', { name: 'Tirar foto da DANFE' });
  logada = false;
  await fireEvent.press(foto);
  expect(await screen.findByText(SAIU)).toBeTruthy();
  expect(await screen.findByRole('button', { name: 'Tirar foto da DANFE' })).toBeTruthy();
  expect(screen.queryByText('Não deu para ler a DANFE')).toBeNull();
});

it('o rascunho da Nota fica guardado no aparelho', async () => {
  servidor();
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  const conferir = await screen.findByRole('button', { name: 'Conferir' });
  logada = false;
  await fireEvent.press(conferir);
  await waitFor(async () => expect(await listar()).toHaveLength(1));
  expect(screen.getByText(SAIU)).toBeTruthy();
});
