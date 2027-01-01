import { act, renderHook } from 'expo-router/testing-library';

import { useFrota } from '../src/nota/frota';

it('trocando de caminhão depressa, vale a resposta do último escolhido', async () => {
  const pedidos: Record<string, (r: unknown) => void> = {};
  globalThis.fetch = jest.fn((url: string) => {
    const veiculo = url.split('veiculo=')[1];
    const resposta = (message: unknown) => ({ ok: true, json: async () => ({ message }) });
    return veiculo ? new Promise((ok) => { pedidos[veiculo] = (r) => ok(resposta(r)); }) : Promise.resolve(resposta({ empresa: {}, veiculos: [] }));
  }) as unknown as typeof fetch;
  const f = { campos: {}, setCampos: () => {} };
  const { result } = await renderHook(() => useFrota(undefined, f as never, (async () => {}) as never));
  await act(async () => result.current.escolherCaminhao('v1'));
  await act(async () => result.current.escolherCaminhao('v2'));
  await act(async () => pedidos.v2([]));
  await act(async () => pedidos.v1([{ name: 'NOTA-DO-V1' }]));
  expect(result.current.abertas).toEqual([]);
});
