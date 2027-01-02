import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { chamar } from '../src/api';
import { CABECALHO, mudarPapel, papelDaTela } from '../src/papel';

// O servidor de verdade é rota/nucleo/papel_ativo.py: guarda o papel ativo, recusa com 409 e diz o papel na resposta.
const papeis = [
  { chave: 'caminhoneiro:C1', papel: 'Caminhoneiro', nome: null, nao_lidos: 0 },
  { chave: 'empresa:E1', papel: 'Gestor', nome: 'LIMA LTDA', nao_lidos: 2 },
];
let ativo: string;
let lista = papeis;
let pedidos: { metodo: string; papel?: string; corpo?: any }[] = [];
beforeEach(() => {
  ativo = 'caminhoneiro:C1';
  lista = papeis;
  pedidos = [];
  globalThis.fetch = jest.fn(async (url: string, init: RequestInit & { headers: Record<string, string>; body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    const papel = init.headers[CABECALHO];
    const corpo = init.body ? JSON.parse(init.body) : undefined;
    pedidos.push({ metodo, papel, corpo });
    const livre = ['meus', 'trocar'].includes(metodo);
    if (!livre && papel && papel !== ativo) {
      const mensagem = JSON.stringify([JSON.stringify({ message: 'Esta tela ficou em outro papel. Agora você está como Gestor: LIMA LTDA.' })]);
      return new Response(JSON.stringify({ _server_messages: mensagem }), { status: 409 });
    }
    if (metodo === 'trocar') ativo = corpo.papel;
    const message = livre ? { ativo, papeis: lista } : url.includes('notas.listar') ? { notas: [], quantas: 0, autorizadas: 0, valor_autorizado: 0, achadas: 0, por_situacao: {} } : metodo === 'listar' ? [] : { name: 'X', falta: [] };
    return new Response(JSON.stringify({ message }), { status: 200, headers: { [CABECALHO]: ativo } });
  }) as unknown as typeof fetch;
});
afterEach(() => act(() => mudarPapel()));

test('a tela aprende o papel na primeira leitura e manda ele em toda ação', async () => {
  await chamar('rota.x.ler');
  await chamar('rota.x.gravar', {});
  expect(pedidos.map((p) => p.papel)).toEqual([undefined, 'caminhoneiro:C1']);
});

test('a aba que ficou em outro papel não muda de papel sozinha: avisa, e atualizar relê o de agora', async () => {
  mudarPapel('caminhoneiro:C1');
  await renderRouter('./src/app', { initialUrl: '/eu' });
  ativo = 'empresa:E1'; // a outra aba trocou
  for (let i = 0; i < 2; i += 1) await act(() => expect(chamar('rota.x.gravar', {})).rejects.toThrow('outro papel'));
  expect(papelDaTela()).toBe('caminhoneiro:C1');
  expect(await screen.findByText('Esta tela ficou em outro papel seu. Nada foi gravado.')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Atualizar'));
  await waitFor(() => expect(papelDaTela()).toBe('empresa:E1'));
  expect(screen.queryByText(/Nada foi gravado/)).toBeNull();
  await waitFor(() => expect(screen).toHavePathname('/inicio'));
});

test('quem tem mais de um papel vê qual é e troca por um botão, que diz ao leitor de tela se abriu', async () => {
  mudarPapel('caminhoneiro:C1');
  await renderRouter('./src/app', { initialUrl: '/notas' });
  expect(await screen.findByText('Você está como Caminhoneiro')).toBeTruthy();
  const abrir = screen.getByRole('button', { name: 'Trocar de papel, há avisos em outro papel', expanded: false });
  await fireEvent.press(abrir);
  expect(screen.getByRole('button', { name: 'Fechar a troca de papel', expanded: true })).toBeTruthy();
  expect(screen.getByText('2 avisos')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Entrar como Gestor: LIMA LTDA' }));
  await waitFor(() => expect(papelDaTela()).toBe('empresa:E1'));
  await waitFor(() => expect(screen).toHavePathname('/inicio'));
  expect(await screen.findByText('Você está como Gestor: LIMA LTDA')).toBeTruthy();
});

test('com um papel só, ou com a chave desligada, não há seletor', async () => {
  lista = papeis.slice(0, 1);
  mudarPapel('caminhoneiro:C1');
  await renderRouter('./src/app', { initialUrl: '/notas' });
  await waitFor(() => expect(pedidos.some((p) => p.metodo === 'meus')).toBe(true));
  expect(screen.queryByLabelText(/Trocar de papel/)).toBeNull();
});
