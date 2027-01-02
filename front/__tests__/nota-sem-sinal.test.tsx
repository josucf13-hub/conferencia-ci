import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import { apagarTudo, listar } from '../src/rascunho-guardado';

// Rascunho sem sinal (#68): a Nota montada sem rede fica no aparelho e, com o sinal de volta, sobe sozinha e pede
// o toque em Emitir. O servidor é o falso do fetch, como nos outros testes da tela; o aparelho registrado não entra.
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}), chavePublica: async () => undefined }));

// O IndexedDB do aparelho tem teste próprio (rascunho.test.ts, no ambiente node): o Promise do React Native no Jest
// encerra a transação do IndexedDB antes da hora. Aqui o armazém é um Map; o resto (subir, tela, aviso) é o de verdade.
jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>, formulario: Record<string, unknown>) => void lista.set(id, { corpo, formulario }),
    listar: async () => [...lista].map(([id, r]) => ({ id, ...r })),
    remover: async (id: string) => void lista.delete(id),
    apagarTudo: async () => lista.clear(),
  };
});

// O ambiente do Jest não é um navegador: um EventTarget faz o papel do `online` da janela.
const janela = new EventTarget();
Object.assign(globalThis, {
  addEventListener: janela.addEventListener.bind(janela),
  removeEventListener: janela.removeEventListener.bind(janela),
  dispatchEvent: janela.dispatchEvent.bind(janela),
});

const subida = {
  name: 'NOTA-9', doctype: 'Nota', situacao: 'Pronta para emitir', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia',
  participantes: [], nfes: [], documentos: [], eventos: [], pendencias: [], marca: null,
  tributos: [{ grupo: null, cfop: '6353', icms: '180.00', ibs: '1.32', cbs: '11.88' }],
};
let chamadas: { url: string; corpo?: Record<string, unknown> }[] = [];

function comSinal() {
  chamadas = []; // só o que vai depois de o sinal voltar
  globalThis.fetch = (async (url: string, pedido?: { body?: string }) => {
    chamadas.push({ url, corpo: pedido?.body ? JSON.parse(pedido.body) : undefined });
    return { json: async () => ({ message: url.includes('salvar') ? subida : url.includes('posso_emitir') ? { falta: [], caminho: 'Certificado próprio' } : {} }) };
  }) as unknown as typeof fetch;
}
function semSinal() {
  globalThis.fetch = (async (url: string) => {
    chamadas.push({ url });
    throw new TypeError('Failed to fetch');
  }) as unknown as typeof fetch;
}

beforeEach(async () => {
  chamadas = [];
  await apagarTudo();
});

const escolhida = (cidade: string) => screen.findByRole('button', { name: `Cidade de origem: ${cidade} (GO). Trocar` });
const trocarOrigem = async (cidade: string) => {
  await fireEvent.press(screen.getByRole('button', { name: /^Cidade de origem: .* Trocar$/ }));
  await fireEvent.changeText(screen.getByLabelText('Cidade de origem'), cidade);
};

const preencherEConferir = async () => {
  await fireEvent.changeText(screen.getByLabelText('Cidade de origem'), 'Goiânia');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
};

it('sem sinal guarda o rascunho no aparelho e avisa que o documento ainda não existe', async () => {
  semSinal();
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  await preencherEConferir();

  expect(await screen.findByText(/Sem sinal.*rascunho.*aparelho/)).toBeTruthy();
  expect(screen.getByText(/documento ainda não existe.*carga não pode sair sem ele/)).toBeTruthy();
  const [guardado] = await listar();
  expect(guardado.corpo).toMatchObject({ origem_municipio: 'Goiânia' });
  expect(screen.queryByRole('button', { name: 'Emitir' })).toBeNull();
});

it('com o sinal de volta o rascunho sobe sozinho e o app pede para conferir, sem emitir', async () => {
  semSinal();
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE
  await preencherEConferir();
  await screen.findByText(/Sem sinal/);
  const [guardado] = await listar();

  comSinal();
  await act(async () => {
    globalThis.dispatchEvent(new Event('online'));
  });

  expect(await screen.findByText('Sua nota está pronta, confira e toque em Emitir.')).toBeTruthy();
  const salvar = chamadas.find((c) => c.url.endsWith('emissao.salvar'))!;
  expect(salvar.corpo).toMatchObject({ id_local: guardado.id, origem_municipio: 'Goiânia' });
  expect(chamadas.some((c) => c.url.includes('emitir'))).toBe(false);
  expect(await listar()).toEqual([]);
});

it('conferir com sinal já manda o id do aparelho e mostra os tributos previstos', async () => {
  comSinal();
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  await preencherEConferir();

  expect(await screen.findByText(/CFOP 6353.*ICMS R\$ 180.00.*IBS R\$ 1.32.*CBS R\$ 11.88/)).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('emissao.salvar'))!.corpo!.id_local).toEqual(expect.any(String));
  expect(await listar()).toEqual([]);
});

async function guardarEVoltarAoInicio() {
  semSinal();
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  await fireEvent.changeText(await screen.findByLabelText('Cidade de destino'), 'Uberlândia');
  await preencherEConferir();
  expect(await screen.findByText(/^Rascunho guardado neste aparelho/)).toBeTruthy();
  const [{ id }] = await listar();
  await act(async () => router.replace('/inicio'));
  await fireEvent.press(await screen.findByRole('link', { name: 'Continuar preenchendo' }));
  expect(await escolhida('Goiânia')).toBeTruthy();
  return id;
}

it('sem sinal, o rascunho reabre com o que foi digitado e salvar grava no mesmo id', async () => {
  const id = await guardarEVoltarAoInicio();

  await trocarOrigem('Anápolis');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(await screen.findByText(/^Rascunho guardado neste aparelho/)).toBeTruthy();

  const guardados = await listar();
  expect(guardados.map((r) => r.id)).toEqual([id]);
  expect(guardados[0].corpo).toMatchObject({ origem_municipio: 'Anápolis', destino_municipio: 'Uberlândia' });
});

it('o sinal volta com o rascunho aberto: a cópia velha não sobe, e o Conferir manda a nova com o mesmo id', async () => {
  const id = await guardarEVoltarAoInicio();
  await trocarOrigem('Anápolis');

  comSinal();
  await act(async () => {
    globalThis.dispatchEvent(new Event('online'));
  });
  expect(chamadas.some((c) => c.url.endsWith('emissao.salvar'))).toBe(false);
  expect(await listar()).toHaveLength(1);

  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(await screen.findByText(/CFOP 6353/)).toBeTruthy();
  const subiu = chamadas.filter((c) => c.url.endsWith('emissao.salvar'));
  expect(subiu).toHaveLength(1);
  expect(subiu[0].corpo).toMatchObject({ id_local: id, origem_municipio: 'Anápolis' });
  expect(await listar()).toEqual([]);
});

it('quem sai do rascunho aberto sem salvar solta a cópia guardada, que sobe', async () => {
  const id = await guardarEVoltarAoInicio();
  comSinal();
  await act(async () => router.replace('/inicio'));

  expect(await screen.findByText('Sua nota está pronta, confira e toque em Emitir.')).toBeTruthy();
  expect(chamadas.filter((c) => c.url.endsWith('emissao.salvar')).map((c) => c.corpo!.id_local)).toEqual([id]);
});

// A tela em que a pessoa salvou primeiro continua montada por baixo, com o que tinha antes.
async function voltarAPrimeiraTela(sinal: () => void) {
  semSinal();
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  await screen.findByLabelText('Cidade de origem');
  await preencherEConferir();
  expect(await screen.findByText(/^Rascunho guardado neste aparelho/)).toBeTruthy();
  const [{ id }] = await listar();
  await act(async () => router.push('/inicio'));
  await fireEvent.press(await screen.findByRole('link', { name: 'Continuar preenchendo' }));
  expect(await escolhida('Goiânia')).toBeTruthy();
  await trocarOrigem('Anápolis');
  sinal();
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  await act(async () => jest.advanceTimersByTimeAsync(100));
  await act(async () => router.back());
  await act(async () => router.back());
  await act(async () => jest.advanceTimersByTimeAsync(100));
  return id;
}

it('sem sinal, a primeira tela volta com o que foi salvo por último, não com o que tinha', async () => {
  const id = await voltarAPrimeiraTela(semSinal);

  expect(await escolhida('Anápolis')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(await screen.findByText(/^Rascunho guardado neste aparelho/)).toBeTruthy();
  expect((await listar()).map((r) => [r.id, r.corpo.origem_municipio])).toEqual([[id, 'Anápolis']]);
});

it('com sinal, a primeira tela não manda a versão antiga da Nota que já subiu', async () => {
  await voltarAPrimeiraTela(comSinal);

  expect(await screen.findByText(/^Este rascunho não está mais neste aparelho/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Conferir' })).toBeNull();
  expect(chamadas.filter((c) => c.url.endsWith('emissao.salvar')).map((c) => c.corpo!.origem_municipio)).toEqual(['Anápolis']);
});

it('ir à Ajuda e voltar não perde o que a pessoa digitou no rascunho aberto', async () => {
  await guardarEVoltarAoInicio();
  await trocarOrigem('Anápolis');
  await act(async () => router.push('/chamados'));
  await act(async () => router.back());
  await act(async () => jest.advanceTimersByTimeAsync(100));

  expect((await screen.findByLabelText('Cidade de origem')).props.value).toBe('Anápolis');
});
