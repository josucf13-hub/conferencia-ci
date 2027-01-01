// O celular de mentira dos testes do app instalado: cofre, arquivos, AES e navegador na memória, com o contrato da
// documentação do Expo SDK 58. O AES é o AES-GCM de verdade do Node, feito na hora: o `webcrypto` usa outra thread, e o
// renderRouter troca o relógio, então com a máquina cheia o findBy desistia antes da decifra. `celular` é o que o teste olha
// e prepara.
import type nodeCrypto from 'node:crypto';

export const celular = {
  cofre: new Map<string, string>(),
  arquivos: new Map<string, Uint8Array>(),
  datas: new Map<string, number>(), // de quando é o arquivo; sem data, de agora
  abrirNavegador: jest.fn(async (_url: string, _volta: string): Promise<{ type: string; url?: string }> => ({ type: 'cancel' })),
  compartilhar: jest.fn(async () => {}),
  visualizar: jest.fn(async (_uri: string) => {}),
  cheio: (_uri: string) => false, // sem espaço para gravar este arquivo
  mudouARede: (_estado: { isConnected: boolean }) => {},
};
(globalThis as unknown as { celular: typeof celular }).celular = celular;

jest.mock('expo-secure-store', () => {
  const { cofre } = (globalThis as unknown as { celular: typeof celular }).celular;
  return {
    WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'WHEN_UNLOCKED_THIS_DEVICE_ONLY',
    AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 'AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY',
    getItemAsync: async (nome: string) => cofre.get(nome) ?? null,
    setItemAsync: async (nome: string, valor: string) => void cofre.set(nome, valor),
    deleteItemAsync: async (nome: string) => void cofre.delete(nome),
  };
});

// Ninguém ligou a notificação (#121). Quem liga está em notificacao.test.ts.
jest.mock('expo-notifications', () => ({
  setNotificationHandler: () => {},
  getPermissionsAsync: async () => ({ granted: false }),
  useLastNotificationResponse: () => null,
}));

jest.mock('expo-crypto', () => {
  const { createCipheriv, createDecipheriv, createHash, webcrypto: w } = jest.requireActual('node:crypto') as typeof nodeCrypto;
  const hex = (b: Uint8Array) => Buffer.from(b).toString('hex');
  class AESEncryptionKey {
    b: Uint8Array;
    constructor(b: Uint8Array) {
      this.b = b;
    }
    static generate = async () => new AESEncryptionKey(w.getRandomValues(new Uint8Array(32)));
    static import = async (texto: string) => new AESEncryptionKey(new Uint8Array(Buffer.from(texto, 'hex')));
    encoded = async () => hex(this.b);
  }
  return {
    AESEncryptionKey,
    AESSealedData: { fromCombined: (b: Uint8Array) => ({ b }) },
    aesEncryptAsync: async (claro: Uint8Array<ArrayBuffer>, k: AESEncryptionKey) => {
      const iv = w.getRandomValues(new Uint8Array(12));
      const c = createCipheriv('aes-256-gcm', k.b, iv);
      const cifrado = Buffer.concat([iv, c.update(claro), c.final(), c.getAuthTag()]);
      return { combined: async () => new Uint8Array(cifrado) };
    },
    aesDecryptAsync: async ({ b }: { b: Uint8Array }, k: AESEncryptionKey) => {
      const d = createDecipheriv('aes-256-gcm', k.b, b.slice(0, 12)).setAuthTag(b.slice(-16));
      return new Uint8Array(Buffer.concat([d.update(b.slice(12, -16)), d.final()]));
    },
    CryptoDigestAlgorithm: { SHA256: 'SHA-256' },
    digest: async (algoritmo: string, dados: Uint8Array) => new Uint8Array(createHash(algoritmo).update(dados).digest()).buffer,
    getRandomBytes: (n: number) => w.getRandomValues(new Uint8Array(n)),
    randomUUID: () => w.randomUUID(),
  };
});

jest.mock('expo-file-system', () => {
  const aparelho = (globalThis as unknown as { celular: typeof celular }).celular;
  const { arquivos } = aparelho;
  const juntar = (partes: (string | { uri: string })[]) => partes.map((p) => (typeof p === 'string' ? p : p.uri)).join('/');
  class File {
    uri: string;
    constructor(...partes: (string | { uri: string })[]) {
      this.uri = juntar(partes);
    }
    get name() {
      return this.uri.split('/').pop();
    }
    get exists() {
      return arquivos.has(this.uri);
    }
    create({ overwrite = false } = {}) {
      if (this.exists && !overwrite) throw new Error('já existe');
      arquivos.set(this.uri, new Uint8Array());
    }
    write = async (conteudo: Uint8Array) => this.writeSync(conteudo);
    writeSync(conteudo: Uint8Array) {
      if (aparelho.cheio(this.uri)) throw new Error('No space left on device');
      arquivos.set(this.uri, conteudo);
    }
    get parentDirectory(): Directory {
      return new Directory(this.uri.slice(0, this.uri.lastIndexOf('/')));
    }
    get lastModified() {
      return aparelho.datas.get(this.uri) ?? Date.now();
    }
    preview = (_opcoes?: unknown) => aparelho.visualizar(this.uri);
    bytes = async () => arquivos.get(this.uri)!;
    base64 = async () => Buffer.from(arquivos.get(this.uri)!).toString('base64');
    delete() {
      arquivos.delete(this.uri);
    }
    moveSync(destino: File, { overwrite = false } = {}) {
      if (destino.exists && !overwrite) throw new Error('já existe');
      arquivos.set(destino.uri, arquivos.get(this.uri)!);
      arquivos.delete(this.uri);
      this.uri = destino.uri;
    }
  }
  class Directory extends File {
    get exists() {
      return [...arquivos.keys()].some((uri) => uri.startsWith(`${this.uri}/`));
    }
    create() {}
    private dentro = () => [...arquivos.keys()].filter((uri) => uri.startsWith(`${this.uri}/`));
    list() {
      const filhos = new Set(this.dentro().map((uri) => uri.slice(this.uri.length + 1).split('/')[0]));
      return [...filhos].map((nome) => (arquivos.has(`${this.uri}/${nome}`) ? new File(this, nome) : new Directory(this, nome)));
    }
    delete() {
      this.dentro().forEach((uri) => arquivos.delete(uri));
    }
  }
  return { File, Directory, Paths: { document: new Directory('file:///documentos'), cache: new Directory('file:///cache') } };
});

// O módulo que lê a foto da DANFE (Vision, ML Kit) só existe no celular de verdade: aqui ele não lê, e cada teste que
// precisa dele troca o `requireNativeModule` (danfe-no-aparelho.test.tsx).
jest.mock('expo', () => {
  const real = jest.requireActual('expo');
  return { ...real, requireNativeModule: (nome: string) => (nome === 'LeitorDanfe' ? { lerLinhas: async () => Promise.reject(new Error('sem módulo')) } : real.requireNativeModule(nome)) };
});

jest.mock('expo-web-browser', () => ({
  openAuthSessionAsync: (url: string, volta: string) => (globalThis as unknown as { celular: typeof celular }).celular.abrirNavegador(url, volta),
}));
jest.mock('expo-sharing', () => ({ shareAsync: (globalThis as unknown as { celular: typeof celular }).celular.compartilhar }));
jest.mock('expo-network', () => ({
  addNetworkStateListener: (f: typeof celular.mudouARede) => {
    (globalThis as unknown as { celular: typeof celular }).celular.mudouARede = f;
    return { remove: () => {} };
  },
}));

// O que o servidor recebeu, e as respostas dele por fim de endereço. Chame depois de carregar o módulo: o Expo
// instala o fetch dele ao carregar.
export type Pedido = { url: string; metodo: string; cabecalhos: Record<string, string>; corpo: string };
type Resposta = { status?: number; json?: unknown; bytes?: Uint8Array } | Error;
export function servidor(responder: (pedido: Pedido) => Resposta) {
  const pedidos: Pedido[] = [];
  globalThis.fetch = (async (url: string, init: RequestInit = {}) => {
    const pedido = { url, metodo: init.method ?? 'GET', cabecalhos: init.headers as Record<string, string>, corpo: String(init.body ?? '') };
    pedidos.push(pedido);
    const r = responder(pedido);
    if (r instanceof Error) throw r;
    return new Response((r.bytes as Uint8Array<ArrayBuffer>) ?? JSON.stringify(r.json ?? {}), { status: r.status ?? 200 });
  }) as typeof fetch;
  return pedidos;
}

beforeEach(() => {
  celular.cofre.clear();
  celular.arquivos.clear();
  celular.datas.clear();
  celular.abrirNavegador.mockReset().mockResolvedValue({ type: 'cancel' });
  celular.compartilhar.mockClear();
  celular.visualizar.mockReset().mockResolvedValue(undefined);
  celular.cheio = () => false;
});
