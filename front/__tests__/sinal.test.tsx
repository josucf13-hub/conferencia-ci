import { act, renderRouter, screen } from 'expo-router/testing-library';

import { guardar } from '../src/rascunho-guardado';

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
