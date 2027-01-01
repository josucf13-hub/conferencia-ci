import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// Formato de rota.emissor.liberacao.estado e de emissao.ler (rota/emissor/test_liberacao.py).
const passo = {
  uf: 'GO', link: 'http://www.sefaz.go.gov.br/', fonte: 'Portal Nacional do CT-e, Credenciamento', fonte_em: '2026-12-24',
  passos: ['Entre no site da SEFAZ do seu estado.', 'Peça o credenciamento para emitir CT-e.'],
};
const recusado = { situacao: 'Recusado (203)', uf: 'GO', passo_a_passo: passo, pede_confirmacao: true, aviso: 'A certeza vem no primeiro CT-e.', de_novo: true };

const chamadas: string[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string) => {
    chamadas.push(url);
    return { json: async () => ({ message: respostas[url.split('.').pop()!.split('?')[0]] }) };
  }) as unknown as typeof fetch;
}

it('203 volta ao passo a passo da UF com o link, a fonte e o botão de confirmar, sem perder a Nota', async () => {
  const nota = { name: 'NOTA-1', situacao: 'Rejeitada', motivo_situacao: '203: A SEFAZ não liberou o CNPJ.', participantes: [], nfes: [], documentos: [], eventos: [], pendencias: [], passo_a_passo_uf: recusado };
  servidor({ ler: nota, confirmar: { ...recusado, situacao: 'Confirmado pela pessoa', liberado: true, passo_a_passo: null, pede_confirmacao: false } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(/A SEFAZ recusou o CT-e em Goiás: o CNPJ/)).toBeTruthy();
  expect(screen.getByText('Entre no site da SEFAZ do seu estado.')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir o site da SEFAZ (Goiás)' })).toBeTruthy();
  expect(screen.getByText(/Fonte: Portal Nacional do CT-e/)).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: 'Já estou liberado' }));
  await waitFor(() => expect(chamadas.some((c) => c.endsWith('liberacao.confirmar'))).toBe(true));
});

// Formato de emissao.ler, `o_que_resolve` (rota/emissor/test_rejeicoes.py).
const recusa = (o_que_resolve: unknown, mais = {}) => ({
  name: 'NOTA-1', situacao: 'Rejeitada', motivo_codigo: 'Recusado', motivo_situacao: 'A SEFAZ recusou.', participantes: [], nfes: [], documentos: [], eventos: [], pendencias: [], o_que_resolve, ...mais,
});

it('203: o botão principal leva ao passo a passo, e Corrigir os dados vem depois', async () => {
  servidor({ ler: recusa({ tipo: 'liberacao' }, { passo_a_passo_uf: recusado }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole('button', { name: 'Ver como liberar' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Corrigir os dados' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Conferir' })).toBeNull();
});

it.each([
  [{ tipo: 'viagem', nota: 'NOTA-9' }, 'link', 'Abrir a viagem aberta'],
  [{ tipo: 'emitir' }, 'button', 'Emitir de novo'],
  [{ tipo: 'emitente' }, 'link', 'Ver os seus documentos'],
  [{ tipo: 'suporte' }, 'link', 'Falar com o suporte'],
])('a recusa que não é de dado oferece o que resolve: %j', async (resolve, papel, nome) => {
  servidor({ ler: recusa(resolve) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole(papel as 'link' | 'button', { name: nome })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Corrigir os dados' })).toBeTruthy();
});

it('a recusa de dado segue com Corrigir os dados e Conferir', async () => {
  servidor({ ler: recusa(null) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole('button', { name: 'Corrigir os dados' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Conferir' })).toBeTruthy();
  expect(screen.queryByText('Emitir de novo')).toBeNull();
});
