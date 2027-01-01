import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { listarNovos } from '../src/rascunho';
import { apagarTudo, listar } from '../src/rascunho-guardado';

// O que se digita numa Nota que já está na conta fica neste aparelho até o Conferir. O armazém é um Map, como em nota-sem-sinal.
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
