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
