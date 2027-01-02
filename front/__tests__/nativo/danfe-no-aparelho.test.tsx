import { act, fireEvent, renderHook, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { Platform } from 'react-native';

import type { Foto } from '../../src/arquivo';
import * as danfe from '../../src/danfe';
import { useFormulario } from '../../src/nota/formulario';
import { useSalvar } from '../../src/nota/salvar';
import { useLeituraGuardada } from '../../src/nota/leitura-guardada';
import * as guardado from '../../src/rascunho-guardado';
import * as fila from '../../src/rascunho';
import { celular, servidor } from './celular';

// A foto da DANFE lida no celular (#99): o Vision ou o ML Kit dão as linhas, o servidor tira os campos. A foto só sai
// do aparelho quando a leitura local falha e a pessoa manda. Sem sinal, as linhas esperam no rascunho cifrado.
const PAGINAS = [{ largura: 1000, altura: 1400, linhas: [{ texto: 'DANFE', confianca: 1, caixa: [[0, 0], [10, 0], [10, 5], [0, 5]] }] }];
const mockLerDoCelular = jest.fn();
jest.mock('expo', () => {
  const real = jest.requireActual('expo');
  return { ...real, requireNativeModule: (nome: string) => (nome === 'LeitorDanfe' ? { lerLinhas: (uri: string) => mockLerDoCelular(uri) } : real.requireNativeModule(nome)) };
});
jest.mock('expo-router', () => {
  const { useEffect } = jest.requireActual('react');
  return { ...jest.requireActual('expo-router'), router: { replace: jest.fn() }, useFocusEffect: (f: () => void) => useEffect(f, [f]) };
});
jest.mock('expo-image-picker', () => ({
  launchImageLibraryAsync: async () => ({ canceled: false, assets: [{ uri: 'file:///cache/foto.jpg', mimeType: 'image/jpeg' }] }),
}));

const CHAVE = '35261211222333000181550010000012341876543218';
const lida = {
  situacao: 'Lida', origem: 'aparelho', chave: CHAVE, remetente: { nome: 'ARMAZEM GRAOS DO SUL LTDA', documento: '11222333000181' },
  destinatario: { nome: 'MERCADO BOM PRECO LTDA' }, transportador: {}, itens: [], produto: 'ARROZ TIPO 3', valor_carga: 3060, peso: 512.5,
  conferencia: { chave: CHAVE, erro: null }, sugestao: { subcontratacao: false, toma: '0', motivo: 'quem paga é o remetente.' },
};
const NAO_LEU = { erro: 'Não achamos a chave da NF-e nesta foto.' };
const URL_DE_ENVIO = 'https://objectstorage.exemplo/p/abc';

const rascunho = { ...guardado, ...fila };
const metodo = (url: string) => url.split('?')[0].split('.').pop();

beforeEach(() => {
  celular.arquivos.set('file:///cache/foto.jpg', new Uint8Array([1, 2, 3]));
  mockLerDoCelular.mockReset().mockResolvedValue(PAGINAS[0]);
});

const cai = jest.fn();
const nunca = async () => false;
const sempre = async () => true;

describe('fotografarELer no app instalado', () => {
  it('no Android avisa o servidor: o que o ML Kit erra mais volta vazio', async () => {
    const troca = jest.replaceProperty(Platform, 'OS', 'android');
    const pedidos = servidor(() => ({ json: { message: lida } }));
    await danfe.fotografarELer('NOTA-1', { envia: nunca });
    expect(JSON.parse(pedidos[0].corpo)).toEqual({ paginas: PAGINAS, nota: 'NOTA-1', android: true });
    troca.restore();
  });

  it('com sinal, manda só as linhas: a foto fica no aparelho, e vem junto para a pessoa mandar se quiser', async () => {
    const pedidos = servidor(() => ({ json: { message: lida } }));
    const lido = await danfe.fotografarELer('NOTA-1', { envia: nunca });
    expect(lido).toMatchObject({ chave: CHAVE, fotoLocal: { uri: 'file:///cache/foto.jpg' } });
    expect(mockLerDoCelular).toHaveBeenCalledWith('file:///cache/foto.jpg');
    expect(pedidos.map((p) => metodo(p.url))).toEqual(['ler_linhas']);
    expect(JSON.parse(pedidos[0].corpo)).toEqual({ paginas: PAGINAS, nota: 'NOTA-1' });
  });

  it('sem chave nas linhas, pergunta antes de mandar a foto; se a pessoa não quer, ela não sai', async () => {
    const pedidos = servidor(() => ({ json: { message: NAO_LEU } }));
    const pergunta = jest.fn(nunca);
    await expect(danfe.fotografarELer(undefined, { envia: pergunta })).rejects.toThrow(/escolheu não enviar a foto/);
    expect(pergunta).toHaveBeenCalledWith(danfe.NAO_LEU_NO_CELULAR);
    expect(danfe.NAO_LEU_NO_CELULAR).toMatch(/sai do celular.*24 horas/);
    expect(pedidos.map((p) => metodo(p.url))).toEqual(['ler_linhas']); // a foto ainda está aqui
  });

  it('se a pessoa deixa, a foto sobe pela URL pré-assinada e o servidor lê', async () => {
    const pedidos = servidor((p) => {
      if (p.url === URL_DE_ENVIO) return {};
      const m = metodo(p.url);
      return { json: { message: m === 'ler_linhas' ? NAO_LEU : m === 'pedir_envio' ? { foto: 'F-1', url: URL_DE_ENVIO, metodo: 'PUT', cabecalhos: {} } : { ...lida, foto: 'F-1', origem: 'ocr' } } };
    });
    const lido = await danfe.fotografarELer(undefined, { envia: sempre });
    expect(lido).toMatchObject({ foto: 'F-1' });
    expect(pedidos.map((p) => (p.url === URL_DE_ENVIO ? 'PUT' : metodo(p.url)))).toEqual(['ler_linhas', 'pedir_envio', 'PUT', 'ler']);
  });

  it('se o celular não consegue ler, vai direto para a pergunta, sem chamar o servidor', async () => {
    mockLerDoCelular.mockRejectedValue(new Error('sem memória'));
    const pedidos = servidor(() => ({ json: { message: lida } }));
    const pergunta = jest.fn(nunca);
    await expect(danfe.fotografarELer(undefined, { envia: pergunta })).rejects.toThrow();
    expect(pergunta).toHaveBeenCalled();
    expect(pedidos).toHaveLength(0);
  });

  it('sem sinal e sem leitura no celular, diz o que fazer', async () => {
    mockLerDoCelular.mockRejectedValue(new Error('sem memória'));
    servidor(() => new Error('fetch failed'));
    await expect(danfe.fotografarELer(undefined, { envia: sempre })).rejects.toThrow(/Sem sinal e sem leitura no celular.*digite a chave/);
  });

  it('sem sinal, as linhas esperam o sinal e a mensagem diz isso', async () => {
    servidor(() => new Error('fetch failed'));
    const guardar = jest.fn(async () => {});
    await expect(danfe.fotografarELer(undefined, { guardar, envia: cai })).rejects.toThrow(/guardamos a leitura da foto neste aparelho/);
    expect(guardar).toHaveBeenCalledWith(PAGINAS);
    expect(cai).not.toHaveBeenCalled();
  });
});

describe('o rascunho sem sinal leva as linhas', () => {
  it('sobe a Nota sem as linhas e deixa as linhas esperando a Nota abrir; o aviso do rascunho não as conta', async () => {
    await rascunho.guardar('id-1', { origem_municipio: 'Goiânia', linhas_danfe: PAGINAS });
    const pedidos = servidor(() => ({ json: { message: { name: 'NOTA-1' } } }));
    expect((await rascunho.subir()).subidas).toEqual([{ name: 'NOTA-1' }]);
    expect(JSON.parse(pedidos[0].corpo)).toEqual({ origem_municipio: 'Goiânia', id_local: 'id-1' }); // a Nota não leva as linhas
    expect(await rascunho.listar()).toMatchObject([{ id: 'danfe-NOTA-1', corpo: { sugerir_para: 'NOTA-1', linhas_danfe: PAGINAS } }]);
    expect(await rascunho.pendentes()).toEqual([]);
  });
});

describe('salvar a Nota sem sinal', () => {
  it('guarda as linhas da foto junto do rascunho cifrado', async () => {
    servidor(() => new Error('fetch failed'));
    const { result } = await renderHook(() => useSalvar(undefined, {}));
    await act(async () => result.current.salvar({ origem_municipio: 'Goiânia' }, undefined, () => {}, PAGINAS));
    expect(await rascunho.listar()).toMatchObject([{ corpo: { origem_municipio: 'Goiânia', linhas_danfe: PAGINAS } }]);
    expect([...celular.arquivos.values()].map((b) => Buffer.from(b).toString('latin1')).join()).not.toContain('DANFE'); // cifrado
  });
});

describe('os campos guardados voltam como sugestão', () => {
  it('com o sinal de volta sugere só onde a pessoa não digitou, e confirmar solta as linhas', async () => {
    await rascunho.guardar('danfe-NOTA-1', { sugerir_para: 'NOTA-1', linhas_danfe: PAGINAS });
    const pedidos = servidor(() => new Error('fetch failed')); // ainda sem sinal
    const { result } = await renderHook(() => {
      const f = useFormulario();
      useLeituraGuardada(f, { name: 'NOTA-1', situacao: 'Rascunho', participantes: [], nfes: [] } as never);
      return f;
    });
    await act(async () => {
      result.current.setCampos({ ...result.current.campos, produto: 'Milho que eu digitei' });
      result.current.setRemetente({ nome: 'EU DIGITEI' });
    });
    await waitFor(() => expect(pedidos.length).toBeGreaterThan(0));
    expect(result.current.campos.valor_carga).toBeUndefined();

    servidor(() => ({ json: { message: lida } }));
    await act(async () => celular.mudouARede({ isConnected: true }));
    await waitFor(() => expect(result.current.campos.valor_carga).toBe('3060'));
    expect(result.current.campos.produto).toBe('Milho que eu digitei'); // nunca por cima do que a pessoa digitou
    expect(result.current.remetente).toEqual({ nome: 'EU DIGITEI', documento: '11222333000181' });
    expect(result.current.destinatario.nome).toBe('MERCADO BOM PRECO LTDA');
    expect(result.current.chaves).toBe(CHAVE);
    expect(result.current.guardada).toBe('danfe-NOTA-1');
    expect(await rascunho.listar()).toHaveLength(1); // até ela confirmar ou descartar

    await act(async () => result.current.soltarLinhas());
    expect(await rascunho.listar()).toEqual([]);
  });
});

describe('a tela Criar nota, com a foto lida sem sinal', () => {
  const abrir = async (daLeitura: () => ReturnType<Parameters<typeof servidor>[0]>) => {
    let comSinal = false;
    servidor(({ url }) => (!comSinal ? new Error('fetch failed') : metodo(url) === 'ler_linhas' ? daLeitura() : { json: { message: [] } }));
    await renderRouter('./src/app', { initialUrl: '/nota' });
    await fireEvent.press(await screen.findByRole('button', { name: 'Tirar foto da DANFE' }));
    expect((await screen.findAllByText(/guardamos a leitura da foto/)).length).toBeGreaterThan(0);
    comSinal = true;
    await act(async () => celular.mudouARede({ isConnected: true }));
  };

  it('o sinal volta e a tela mostra o que achou, sem pedir outra foto', async () => {
    await abrir(() => ({ json: { message: lida } }));
    expect(await screen.findByText('MERCADO BOM PRECO LTDA')).toBeTruthy();
    expect(screen.queryByText(/guardamos a leitura da foto/)).toBeNull();
    expect(screen.queryByText('Não deu para ler a DANFE')).toBeNull();
    expect(screen.getByRole('button', { name: 'Continuar' })).toBeTruthy();
  });

  it('o sinal volta e o servidor não acha a chave: diz isso e pede outra foto', async () => {
    await abrir(() => ({ json: { message: NAO_LEU } }));
    expect((await screen.findAllByText(/Não achamos a chave.*Mande a foto de novo/)).length).toBeGreaterThan(0);
    expect(screen.queryByText(/guardamos a leitura da foto/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Tirar outra foto' })).toBeTruthy();
  });
});
