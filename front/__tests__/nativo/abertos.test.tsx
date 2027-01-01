import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { Paths } from 'expo-file-system';
import { Platform } from 'react-native';

import { compartilhar, verPdf } from '../../src/compartilhar';
import { escolherArquivo, escolherFoto, esquecerEscolhidos } from '../../src/arquivo';
import { Foto } from '../../src/foto';
import { apagarTudo } from '../../src/rascunho-guardado';
import { concluirLogin, esquecerSessao, usePronto } from '../../src/servidor.native';
import { celular, servidor } from './celular';

// O arquivo que o app mostra ou manda fica sem cifra no cache, para o outro app ler. Nada disso sobra para a próxima pessoa.
const mockSolta = (pasta: string, nome: string) => {
  const uri = `file:///cache/${pasta}/${nome}`;
  (globalThis as unknown as { celular: { arquivos: Map<string, Uint8Array> } }).celular.arquivos.set(uri, new Uint8Array([1, 2]));
  return uri;
};
// O seletor do Android copia para o cache. O do iPhone entrega sempre uma cópia do sistema e, só se pedirem, faz outra no cache.
const mockSeletor = { endereco: '', pedidos: [] as { copyToCacheDirectory?: boolean }[] };
jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async (opcoes: { copyToCacheDirectory?: boolean }) => {
    mockSeletor.pedidos.push(opcoes);
    const uri = opcoes.copyToCacheDirectory === false ? mockSeletor.endereco : mockSolta('DocumentPicker', 'x.pfx');
    return { assets: [{ uri, name: 'certificado.pfx' }] };
  },
}));
jest.mock('expo-image-picker', () => ({ launchImageLibraryAsync: async () => ({ assets: [{ uri: mockSolta('ImagePicker', 'x.jpg'), mimeType: 'image/jpeg' }] }) }));
jest.mock('expo-camera', () => {
  const { useEffect, useImperativeHandle } = jest.requireActual('react');
  return {
    useCameraPermissions: () => [{ granted: true }, async () => ({ granted: true })],
    CameraView: ({ ref, onCameraReady }: { ref: unknown; onCameraReady: () => void }) => {
      useImperativeHandle(ref, () => ({
        getAvailablePictureSizesAsync: async () => [],
        takePictureAsync: async () => ({ uri: mockSolta('Camera', 'x.jpg'), base64: 'AQI=' }),
      }));
      useEffect(onCameraReady, []);
      return null;
    },
  };
});

const API = '/api/method/rota.';
const ABRE: [string, () => Promise<unknown>][] = [
  ['os meus dados', () => compartilhar(`${API}nucleo.meus_dados.baixar`, 'meus-dados.html', 'text/html')],
  ['o ZIP das Notas', () => compartilhar(`${API}emissor.notas.zip_da_conta`, 'minhas-notas.zip', 'application/zip')],
  ['o XML', () => compartilhar(`${API}emissor.emissao.baixar?nota=N&tipo=CT-e&formato=xml`, 'CTe-N.xml', 'application/xml')],
  ['o PDF da Nota', () => verPdf(`${API}emissor.emissao.baixar?nota=N&tipo=CT-e`, 'DACTE-N.pdf', 'application/pdf')],
  ['o resumo do mês', () => compartilhar(`${API}frete.resumo.baixar?mes=2026-12`, 'resumo-2026-12.pdf', 'application/pdf', false, false)],
  ['o comprovante', () => compartilhar(`${API}frete.pagamento.comprovante?frete=F`, 'comprovante-F-abc123.pdf', 'application/pdf', false, false)],
  ['o PDF do contador', () => compartilhar(`${API}emissor.contador.baixar?chave=N`, 'DACTE-N.pdf', 'application/pdf', false, false)],
  ['a foto da Viagem', () => compartilhar(`${API}frete.viagem.foto?registro=R`, 'abcde12345.jpg', 'image/jpeg')],
];
const noCache = () => [...celular.arquivos.keys()].filter((uri) => uri.startsWith('file:///cache/'));
const entrou = () => celular.cofre.set('sessao', JSON.stringify({ acesso: 'a', renovacao: 'r', vence: Date.now() + 3_600_000 }));

it.each(ABRE)('%s sai do aparelho no Sair, no login de outra pessoa e no fim da sessão', async (_nome, abrir) => {
  const token = { json: { access_token: 'b', refresh_token: 'rb', expires_in: 3600 } };
  const login = async () => {
    celular.cofre.set('login', JSON.stringify({ verificador: 'v', state: 's' }));
    await concluirLogin('codigo', 's');
  };
  entrou();
  for (const sair of [apagarTudo, esquecerSessao, login]) {
    servidor(({ url }) => (url.includes('get_token') ? token : url.includes('app_nativo.conta') ? { json: { message: { usuario: 'outra' } } } : { bytes: new Uint8Array([1]) }));
    await abrir();
    expect(noCache()).toHaveLength(1);
    await sair();
    expect(noCache()).toEqual([]);
  }
});

it.each(ABRE)('%s que chega depois do Sair não fica nem abre', async (_nome, abrir) => {
  let chegar = () => {};
  servidor(() => ({ bytes: new Uint8Array([1]) }));
  const rede = globalThis.fetch;
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    const resposta = await rede(url, init);
    await new Promise<void>((ok) => (chegar = ok));
    return resposta;
  }) as typeof fetch;
  const abrindo = expect(abrir()).rejects.toThrow('Sua sessão terminou. Entre de novo.');
  await new Promise((ok) => setTimeout(ok, 20));
  await apagarTudo();
  chegar();
  await abrindo;
  expect(noCache()).toEqual([]);
  expect(celular.compartilhar).not.toHaveBeenCalled();
  expect(celular.visualizar).not.toHaveBeenCalled();
});

it('ao abrir outro arquivo, o de mais de uma hora sai e o recente fica', async () => {
  servidor(() => ({ bytes: new Uint8Array([1]) }));
  await ABRE[0][1]();
  await ABRE[1][1]();
  celular.datas.set('file:///cache/abertos/meus-dados.html', Date.now() - 3_700_000);
  await ABRE[2][1]();
  expect(noCache()).toEqual(['file:///cache/abertos/minhas-notas.zip', 'file:///cache/abertos/CTe-N.xml']);
});

it('ao abrir o app, sai o que as versões anteriores deixaram, e só isso', async () => {
  const soltos = ['meus-dados.html', 'minhas-notas.zip', 'notas-2026-12.zip', 'documentos-2026-12.xlsx', 'resumo-2026-12.csv', 'CTe-352612.xml', 'procEvento-110111-352612-1.xml',
    'DACTE-352612.pdf', 'comprovante-abc-1a2b3c.jpg', 'abcde12345.jpg'];
  for (const nome of soltos) celular.arquivos.set(`file:///cache/${nome}`, new Uint8Array([1]));
  celular.arquivos.set('file:///documentos/pdf/DACTE-N.pdf', new Uint8Array([1]));
  const deOutros = ['file:///cache/fsCachedData/abc', 'file:///cache/http-cache.db', 'file:///cache/foto-do-expo.jpg'];
  for (const uri of deOutros) celular.arquivos.set(uri, new Uint8Array([1]));
  servidor(() => new Error('fetch failed'));
  const App = () => (usePronto(), null);
  await render(<App />);
  await act(async () => {});
  expect([...celular.arquivos.keys()]).toEqual(deOutros);
});

describe('o arquivo escolhido', () => {
  const APP = '/var/mobile/Containers/Data/Application/A1B2';
  const copia = `file:///private${APP}/tmp/br.com.exemplo-Inbox/Certificado%20Jo%C3%A3o.pfx`; // o /var do iPhone é o /private/var
  const cache = Paths.cache.uri;
  const escolher = (endereco: string, conteudo: Uint8Array | null = new Uint8Array([1, 2])) => {
    mockSeletor.endereco = endereco;
    celular.arquivos.set(endereco, conteudo as Uint8Array);
    return escolherArquivo();
  };
  beforeEach(() => {
    mockSeletor.pedidos = [];
    (Paths.cache as { uri: string }).uri = `file://${APP}/Library/Caches`;
  });
  afterEach(() => {
    (Paths.cache as { uri: string }).uri = cache;
    jest.restoreAllMocks();
  });

  it('no iPhone, a cópia do sistema some depois de lida, e nenhuma outra é feita', async () => {
    expect(await escolher(copia)).toEqual({ nome: 'certificado.pfx', base64: 'AQI=' });
    expect([...celular.arquivos.keys()]).toEqual([]);
  });

  it('no iPhone, some também quando a leitura falha', async () => {
    await expect(escolher(copia, null)).rejects.toThrow();
    expect([...celular.arquivos.keys()]).toEqual([]);
  });

  it.each([
    'file:///private/var/mobile/Containers/Shared/AppGroup/C3/File%20Provider%20Storage/original.pfx',
    'file:///private/var/mobile/Containers/Data/Application/OUTRO/tmp/original.pfx',
    `file://${APP}/tmp-de-outro/original.pfx`,
    `file://${APP}/tmp/../Documents/original.pfx`,
    `file://${APP}/tmp/%2E%2E/Documents/original.pfx`,
    `file://${APP}/tmp/..%2FDocuments/original.pfx`,
    `file://${APP}/Documents/notas/original.pfx`,
  ])('no iPhone, o que está fora da pasta temporária do app não é apagado: %s', async (original) => {
    expect((await escolher(original))?.base64).toBe('AQI=');
    expect([...celular.arquivos.keys()]).toEqual([original]);
  });

  it('no Android, a cópia vai para o cache do app e sai de lá', async () => {
    jest.replaceProperty(Platform, 'OS', 'android');
    expect((await escolher('content://original'))?.base64).toBe('AQI=');
    expect(mockSeletor.pedidos[0].copyToCacheDirectory).not.toBe(false);
    expect([...celular.arquivos.keys()]).toEqual(['content://original']);
  });
});

it('a foto para o celular ler (#99) fica até o app esquecer, e então sai', async () => {
  const foto = await escolherFoto(true);
  expect(foto?.uri).toBe('file:///cache/ImagePicker/x.jpg');
  expect(noCache()).toEqual(['file:///cache/ImagePicker/x.jpg']);
  esquecerEscolhidos();
  expect(noCache()).toEqual([]);
});

it('a foto da galeria e a da câmera saem assim que o app lê', async () => {
  expect((await escolherFoto())?.corpo).toEqual(new Uint8Array([1, 2]));
  expect(noCache()).toEqual([]);

  const aoTirar = jest.fn(async () => {});
  await render(<Foto pedido="Fotografe o canhoto." aoTirar={aoTirar} cancelar={() => {}} />);
  await act(async () => fireEvent.press(screen.getByText('Tirar a foto e registrar')));
  expect(aoTirar).toHaveBeenCalledWith('AQI=');
  expect(noCache()).toEqual([]);
});

it('o que os seletores, a câmera e a folha de compartilhar deixaram com o app fechado no meio sai no Sair', async () => {
  for (const pasta of ['DocumentPicker', 'ImagePicker', 'Camera', 'expo-sharing-tmp/sessao/item']) mockSolta(pasta, 'x.jpg');
  await apagarTudo();
  expect(noCache()).toEqual([]);
});
