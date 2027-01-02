import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// Perda ou roubo do celular, em Eu (#126). Resposta no formato de rota.nucleo.aparelho.perdi (rota/nucleo/test_app_nativo.py).
it('só bloqueia depois de confirmar, e diz como voltar a emitir', async () => {
  const chamadas: string[] = [];
  globalThis.fetch = jest.fn(async (url: string) => {
    chamadas.push(url);
    const message = url.endsWith('aparelho.perdi') ? { chave_publica: null, pin: true, pin_travado: false } : { caminhoneiro: null, falta: [] };
    return { ok: true, json: async () => ({ message }) };
  }) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/eu' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Perdi o celular ou fui roubado' }));
  expect(screen.getByText(/Todos os aparelhos param de emitir/)).toBeTruthy();
  expect(chamadas.some((u) => u.endsWith('aparelho.perdi'))).toBe(false);

  await fireEvent.press(screen.getByRole('button', { name: 'Bloquear os aparelhos' }));
  await waitFor(() => expect(chamadas.some((u) => u.endsWith('aparelho.perdi'))).toBe(true));
  expect(await screen.findByText(/Nenhum aparelho emite pela sua conta/)).toBeTruthy();
});
