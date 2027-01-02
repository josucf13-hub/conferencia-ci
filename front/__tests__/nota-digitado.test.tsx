import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { listarNovos } from '../src/rascunho';
import { apagarTudo, guardar, listar } from '../src/rascunho-guardado';

// O que se digita numa Nota que já está na conta fica neste aparelho até o Conferir. O armazém é um Map, como em nota-sem-sinal.
jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'danfe.jpg', uri: 'blob:x', mimeType: 'image/jpeg', file: { type: 'image/jpeg', size: 4 } }] }),
}));
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}), chavePublica: async () => undefined }));
jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>, formulario: Record<string, unknown>) => void lista.set(id, JSON.parse(JSON.stringify({ corpo, formulario }))),
    listar: async () => [...lista].map(([id, r]) => ({ id, ...r })),
    remover: async (id: string) => void lista.delete(id),
    apagarTudo: async () => lista.clear(),
  };
});

const FRETE = 'Valor do frete que você recebe (R$)';
const rascunho = {
  name: 'NOTA-1', modified: '2027-01-01 10:00:00.000000', situacao: 'Rascunho', origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG',
  participantes: [], nfes: [], documentos: [], eventos: [], marca: null, valor_frete: 0,
  pendencias: ['o valor do frete'], campos_com_erro: [{ campo: 'valor_frete', texto: 'o valor do frete' }],
};
const pedidos: { metodo: string; corpo?: Record<string, unknown> }[] = [];
function servidor(respostas: Record<string, unknown>) {
  pedidos.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    pedidos.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    return { json: async () => ({ message: respostas[metodo] ?? [] }) };
  }) as unknown as typeof fetch;
}
const posso_emitir = { pode: true, falta: [], caminho: 'Certificado próprio' };
const abrir = async () => {
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  jest.useRealTimers(); // o renderRouter liga o relógio falso, que gasta a espera antes de o armazém responder
};
const digitar = async () => {
  await abrir();
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher o que falta' }));
  await fireEvent.changeText(screen.getByLabelText(FRETE), '1.250,00');
  await waitFor(async () => expect(await listar()).toHaveLength(1));
  await screen.unmount(); // fechou o app
};

beforeEach(apagarTudo);

it('abrir e sair sem digitar não guarda nada', async () => {
  servidor({ ler: rascunho, posso_emitir });
  await abrir();
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher o que falta' }));
  expect(await listar()).toEqual([]);
});

it('fechou o app antes do Conferir: a Nota reabre na pergunta, com o que foi digitado', async () => {
  servidor({ ler: rascunho, posso_emitir, salvar: { ...rascunho, modified: '2027-01-01 10:05:00.000000', situacao: 'Pronta para emitir', valor_frete: 1250, pendencias: [], campos_com_erro: [] } });
  await digitar();
  expect(await listarNovos()).toEqual([]); // não é rascunho sem sinal: não sobe sozinho nem conta no Início

  await abrir();
  expect(await screen.findByRole('heading', { name: 'Falta só isto' })).toBeTruthy();
  expect(screen.getByLabelText(FRETE)).toHaveProp('value', '1.250,00');
  expect(pedidos.some((p) => p.metodo === 'salvar')).toBe(false);

  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  await waitFor(async () => expect(await listar()).toEqual([]));
  expect(pedidos.find((p) => p.metodo === 'salvar')?.corpo).toMatchObject({ nota: 'NOTA-1', valor_frete: 1250 });
});

it('a Nota mudou em outro aparelho: vale a da conta, e o digitado antigo sai', async () => {
  servidor({ ler: rascunho, posso_emitir });
  await digitar();
  servidor({ ler: { ...rascunho, modified: '2027-01-01 11:00:00.000000', valor_frete: 900 }, posso_emitir });
  await abrir();
  expect(await screen.findByRole('heading', { name: 'Confira a sua Nota' })).toBeTruthy();
  await waitFor(async () => expect(await listar()).toEqual([]));
});

it('fechou o app no meio de uma Nota nova à mão: ela volta com um toque, e sai do aparelho ao ir para a conta', async () => {
  servidor({ posso_emitir, salvar: rascunho });
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  jest.useRealTimers();
  await fireEvent.changeText(await screen.findByLabelText('Produto'), 'Milho em grão');
  await waitFor(async () => expect(await listar()).toHaveLength(1));
  expect(await listarNovos()).toEqual([]); // não sobe sozinha nem conta no Início
  await screen.unmount(); // fechou o app

  await renderRouter('./src/app', { initialUrl: '/nota' });
  jest.useRealTimers();
  await fireEvent.press(await screen.findByRole('button', { name: 'Continuar de onde parei' }));
  expect(await screen.findByLabelText('Produto')).toHaveProp('value', 'Milho em grão');
  expect(screen.queryByRole('button', { name: 'Continuar de onde parei' })).toBeNull();

  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  await waitFor(async () => expect(await listar()).toEqual([]));
  expect(pedidos.find((p) => p.metodo === 'salvar')?.corpo).toMatchObject({ produto: 'Milho em grão' });
});

it('abrir uma Nota da conta não apaga a Nota nova que ficou no meio', async () => {
  servidor({ ler: rascunho, posso_emitir });
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  jest.useRealTimers();
  await fireEvent.changeText(await screen.findByLabelText('Produto'), 'Milho em grão');
  await waitFor(async () => expect(await listar()).toHaveLength(1));
  await screen.unmount();

  await abrir();
  await screen.findByRole('button', { name: 'Preencher o que falta' });
  await new Promise((pronto) => setTimeout(pronto, 50)); // o efeito que apagava roda depois de a Nota preencher a tela
  expect(await listar()).toHaveLength(1);
});

it('a Nota criada antes, ainda aberta por baixo, não apaga a outra Nota nova que ficou no meio', async () => {
  servidor({ posso_emitir, salvar: rascunho });
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  jest.useRealTimers();
  await fireEvent.changeText(await screen.findByLabelText('Produto'), 'Milho em grão');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  await waitFor(async () => expect(await listar()).toEqual([]));
  await guardar('nova', { nota: 'nova' }, { campos: { produto: 'Soja' } });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher o que falta' }));
  await fireEvent.changeText(screen.getByLabelText(FRETE), '1.250,00');
  await new Promise((pronto) => setTimeout(pronto, 50));
  expect((await listar()).map((r) => r.id)).toContain('nova');
});

it('abrir a Nota nova e sair sem digitar não guarda nem oferece nada', async () => {
  servidor({ posso_emitir });
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  jest.useRealTimers();
  await screen.findByLabelText('Produto');
  expect(await listar()).toEqual([]);
});

it('foi ao cadastro com a DANFE escolhida e voltou sem fazer: a Nota parada continua à mão', async () => {
  await guardar('nova', { nota: 'nova' }, { campos: { produto: 'Soja' } });
  servidor({ posso_emitir: { pode: false, falta: ['rntrc', 'caminhao'], caminho: null, da_empresa: false }, meu_cadastro: { caminhoneiro: null, veiculos: [], cnta_ativa: false }, meus_parceiros: { aguardando: null, parceiros: [] }, meu_aparelho: {}, meu_certificado: { emitente: null, certificado: null, certificadora: null } });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  jest.useRealTimers();
  expect(await screen.findByRole('button', { name: 'Continuar de onde parei' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar foto da DANFE' }));
  expect(await screen.findByText(/^Falta isto do seu cadastro/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('link', { name: 'Nota' }));
  expect(await screen.findByRole('button', { name: 'Continuar de onde parei' })).toBeTruthy();
});

it('com a DANFE escolhida, não dá para continuar a Nota parada por cima da leitura', async () => {
  await guardar('nova', { nota: 'nova' }, { campos: { produto: 'Soja' } });
  servidor({ posso_emitir });
  const responde = globalThis.fetch;
  globalThis.fetch = jest.fn((url: string, init?: RequestInit) => (url.includes('pedir_envio') ? new Promise(() => undefined) : responde(url, init))) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota' });
  jest.useRealTimers();
  expect(await screen.findByRole('button', { name: 'Continuar de onde parei' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar foto da DANFE' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Continuar de onde parei' })).toBeNull());
});
