import { renderRouter, screen } from 'expo-router/testing-library';

jest.mock('../src/identidade', () => ({ FRETE: true, MARCA: { nome: 'Fechou Frete', linhas: 'Fechou Frete', simbolo: 1 } }));

it.each([['/eu', /Receber do Fechou Frete, no WhatsApp/], ['/contadores', /para entrar no Fechou Frete/]])('no app do Frete, %s diz o nome dele', async (tela, texto) => {
  const message = { caminhoneiro: { lembrete_mdfe: 1, whatsapp_aceito: 0 }, whatsapp_ligado: 1, contadores: [], convites: [], falta: [] };
  globalThis.fetch = jest.fn(async (url: string) => ({ ok: true, status: 200, json: async () => ({ message: /contador/.test(url) ? [] : message }) })) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: tela });
  expect(await screen.findByText(texto)).toBeTruthy();
});
