import { act, renderRouter, screen } from 'expo-router/testing-library';

import { guardar, remover } from '../src/rascunho-guardado';
import { marcarSinal } from '../src/sinal';

jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>) => void lista.set(id, corpo),
    listar: async () => [...lista].map(([id, corpo]) => ({ id, corpo })),
    remover: async (id: string) => void lista.delete(id),
    assumirAparelho: async () => false,
  };
});

it('com o sinal falhando, uma resposta que passa não faz o app pedir tudo sem parar, e o alerta do rascunho aparece', async () => {
  await guardar('id-1', { origem_municipio: 'Goiânia' });
  let pedidos = 0;
  // O renderRouter usa relógio falso.
  // Sinal ruim: umas respostas chegam e outras não.
  globalThis.fetch = (async (url: string) => {
    pedidos++;
    await new Promise((pronto) => setTimeout(pronto, 5));
    if (/meu_plano|empresa\.minha/.test(url)) return { json: async () => ({ message: {} }) };
    throw new TypeError('Failed to fetch');
  }) as unknown as typeof fetch;

  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await act(async () => void (await jest.advanceTimersByTimeAsync(1000)));

  expect(screen.getByText(/documento ainda não existe.*carga não pode sair sem ele/)).toBeTruthy();
  expect(pedidos).toBeLessThan(40);
});

it('o primeiro pedido depois que o sinal volta falha: o rascunho sobe sozinho na próxima tentativa, uma vez só', async () => {
  await remover('id-1');
  await guardar('id-2', { origem_municipio: 'Goiânia' });
  // O sinal acabou de voltar, seja como for que o teste de antes o deixou.
  marcarSinal(false);
  marcarSinal(true);
  const salvos: string[] = [];
  let falhas = 2;
  globalThis.fetch = (async (url: string, pedido?: { body?: string }) => {
    if (!url.includes('emissao.salvar')) return { json: async () => ({ message: {} }) };
    if (falhas-- > 0) throw new TypeError('Failed to fetch');
    salvos.push(JSON.parse(pedido!.body!).id_local);
    return { json: async () => ({ message: { name: 'NOTA-2' } }) };
  }) as unknown as typeof fetch;

  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await act(async () => void (await jest.advanceTimersByTimeAsync(1000)));
  expect(salvos).toEqual([]);

  // Ninguém toca em nada.
  await act(async () => void (await jest.advanceTimersByTimeAsync(60_000)));
  expect(salvos).toEqual(['id-2']);
  expect(screen.getByText('Sua nota está pronta, confira e toque em Emitir.')).toBeTruthy();
});

it.each([[502, ['id-3']], [429, []]])('com sinal e o servidor respondendo %i, o guardado sobe sozinho só quando o servidor estava fora', async (status, chegaram) => {
  await remover('id-2');
  await guardar('id-3', { origem_municipio: 'Goiânia' });
  const salvos: string[] = [];
  let falhas = 2;
  globalThis.fetch = (async (url: string, pedido?: { body?: string }) => {
    if (!url.includes('emissao.salvar')) return { json: async () => ({ message: {} }) };
    if (falhas-- > 0) return { status, json: async () => JSON.parse('<html>') }; // a página de erro do nginx
    salvos.push(JSON.parse(pedido!.body!).id_local);
    return { json: async () => ({ message: { name: 'NOTA-3' } }) };
  }) as unknown as typeof fetch;

  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await act(async () => void (await jest.advanceTimersByTimeAsync(61_000)));
  expect(salvos).toEqual(chegaram);
  await remover('id-3');
});
