import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { apagarTudo } from '../src/rascunho-guardado';

jest.mock('../src/rascunho-guardado', () => ({ ...jest.requireActual('../src/rascunho-guardado'), apagarTudo: jest.fn(async () => {}) }));

// Excluir a conta em Eu (#72). Respostas no formato de rota.nucleo.conta (rota/emissor/test_conta.py).
type Chamada = { url: string; metodo?: string };
const chamadas: Chamada[] = [];
function servidor(responder: (url: string) => unknown) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { method?: string }) => {
    chamadas.push({ url, metodo: init?.method });
    return { ok: true, json: async () => ({ message: responder(url) }), blob: async () => new Blob(['zip']) };
  }) as unknown as typeof fetch;
}

const antes = (pendencias: string[]) => ({
  apaga: ['O certificado A1 e a chave dele.'],
  fica: ['Os XML dos documentos fiscais até 31/12 do 6º ano.'],
  pendencias,
});

it('mostra o que fica, recusa com MDF-e aberto e, resolvido, baixa o ZIP e exclui', async () => {
  let pendencias = ['Você tem 1 MDF-e aberto. Encerre na tela Notas antes de excluir a conta.'];
  servidor((url) => {
    if (url.endsWith('conta.antes_de_excluir')) return antes(pendencias);
    if (url.endsWith('conta.excluir')) return { excluida: true };
    if (url.endsWith('posso_emitir')) return null;
    return { caminhoneiro: { lembrete_mdfe: 1 } };
  });
  const compartilhados: File[] = [];
  Object.assign(globalThis.navigator, {
    canShare: () => true,
    share: jest.fn(async ({ files }: { files: File[] }) => void compartilhados.push(...files)),
  });
  const assign = jest.fn();
  Object.assign(globalThis, { location: { assign } });
  await renderRouter('./src/app', { initialUrl: '/eu' });

  await fireEvent.press(await screen.findByRole('button', { name: /^Baixar meus dados/ }));
  await waitFor(() => expect(compartilhados.map((f) => f.name)).toEqual(['meus-dados.html']));
  expect(chamadas.some((c) => c.url.endsWith('rota.nucleo.meus_dados.baixar'))).toBe(true);
  compartilhados.length = 0;

  await fireEvent.press(await screen.findByRole('button', { name: 'Quero excluir a conta' }));
  expect(await screen.findByText(/31\/12 do 6º ano/)).toBeTruthy();
  expect(screen.getByText('Fica guardado, e por quanto tempo:')).toBeTruthy(); // parte é prova do outro lado, não lei (#124)
  expect(screen.getByText(/1 MDF-e aberto/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Excluir a conta' })).toBeNull();

  pendencias = [];
  await fireEvent.press(screen.getByRole('button', { name: 'Baixar o ZIP das notas' }));
  await waitFor(() => expect(compartilhados.map((f) => f.name)).toEqual(['minhas-notas.zip']));
  expect(chamadas.some((c) => c.url.endsWith('notas.zip_da_conta'))).toBe(true);

  await fireEvent.press(await screen.findByRole('button', { name: 'Excluir a conta' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Sim, excluir a conta' }));
  await waitFor(() => expect(assign).toHaveBeenCalledWith('/emissor/entrar?excluida=1')); // página nova: nada da conta fica na tela
  expect(chamadas.find((c) => c.url.endsWith('conta.excluir'))!.metodo).toBe('POST');
  expect(apagarTudo).toHaveBeenCalledTimes(1); // rascunhos, chave deles e PDF guardados saem do aparelho (#72)
});

it('na entrada, depois de excluir, diz que a conta acabou e como voltar', async () => {
  servidor(() => null);
  await renderRouter('./src/app', { initialUrl: '/entrar?excluida=1' });
  expect(await screen.findByText('Conta excluída. Para usar o app de novo, entre com o CPF: a conta começa do zero.')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Entrar' })).toBeTruthy();
});
