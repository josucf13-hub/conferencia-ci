/** @jest-environment node */
import { prontos } from '../src/compartilhar';
import { guardadas, guardarNota } from '../src/guardadas';
import { urlDaNota, type Nota } from '../src/nota/comum';

// Um cache de mentira, com o que guardadas.ts usa. Como no navegador, quem abriu antes de apagar continua gravando no
// que já saiu, e isso não aparece para ninguém.
let loja = new Map<string, Response>();
let disco = (_url: string) => {}; // o teste faz a gravação falhar por aqui
const caches = {
  open: async () => {
    const desta = loja;
    return {
      match: async (p: string | { url: string }) => desta.get(typeof p === 'string' ? p : p.url)?.clone(),
      put: async (p: string, r: Response) => (disco(p), void desta.set(p, r)),
      delete: async (p: string) => desta.delete(p),
      keys: async () => [...desta.keys()].map((url) => ({ url })),
    };
  },
  delete: async () => Boolean((loja = new Map())),
};
Object.assign(globalThis, { caches });
const noComando = (sw: object | null) => Object.defineProperty(globalThis, 'navigator', { value: { serviceWorker: { controller: sw, addEventListener: () => {} } }, configurable: true });

const nota = (name: string, creation: string) => ({
  name, creation, valor_frete: 1500, placa: 'DEM1A01', situacao: 'Autorizada', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia',
  participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO' }],
  documentos: [{ tipo: 'CT-e', situacao: 'Autorizado', chave: `CTE-${name}` }],
  eventos: [],
}) as unknown as Nota;

beforeEach(() => {
  loja = new Map();
  disco = () => {};
  noComando({});
  globalThis.fetch = (async (url: string) => (url.includes('.ler?') ? Response.json({ message: nota('X', '') }) : new Response('%PDF-'))) as unknown as typeof fetch;
});

it('a Nota guardada pela tela dela leva a data e o valor, e a antiga não passa na frente da nova', async () => {
  await guardarNota(nota('NOVA', '2026-12-26 10:00:00'));
  await guardarNota(nota('ANTIGA', '2026-12-01 10:00:00'));

  const lista = await guardadas();

  expect(lista.map((n) => n.name)).toEqual(['NOVA', 'ANTIGA']);
  expect(lista[1]).toMatchObject({ criada: '2026-12-01 10:00:00', valor_frete: 1500, placa: 'DEM1A01', remetente: 'REMETENTE FICTICIO' });
});

it('a ficha gravada antes, sem data nem valor, se completa com a Nota lida que está no aparelho', async () => {
  await guardarNota(nota('NOVA', '2026-12-26 10:00:00'));
  const velha = { name: 'ANTIGA', situacao: 'Encerrada', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia', remetente: null, documentos: [] };
  loja.set('/emissor/guardada/ANTIGA', Response.json({ marca: '', resumo: velha }));
  loja.set(urlDaNota('ANTIGA'), Response.json({ message: nota('ANTIGA', '2026-12-01 10:00:00') }));
  loja.set('/emissor/guardada/SEM-LEITURA', Response.json({ marca: '', resumo: { ...velha, name: 'SEM-LEITURA' } }));

  const lista = await guardadas();

  expect(lista.map((n) => n.name)).toEqual(['NOVA', 'ANTIGA', 'SEM-LEITURA']);
  expect(lista[1]).toMatchObject({ situacao: 'Encerrada', valor_frete: 1500, criada: '2026-12-01 10:00:00' });
});

it('o PDF fica pronto para o toque depois de guardado, e deixa de valer quando a Nota é cancelada', async () => {
  const autorizada = nota('N1', '2026-12-26 10:00:00');
  await guardarNota(autorizada);
  expect([...prontos].filter((u) => u.includes('nota=N1&'))).toEqual(['/api/method/rota.emissor.emissao.baixar?nota=N1&tipo=CT-e']);
  const cancelada = { ...autorizada, situacao: 'Cancelada', documentos: autorizada.documentos.map((d) => ({ ...d, situacao: 'Cancelado' })) } as Nota;
  globalThis.fetch = (async () => Response.json({ message: cancelada })) as unknown as typeof fetch;
  await guardarNota(cancelada);
  expect(loja.has(urlDaNota('N1'))).toBe(false); // o QR dela não abre mais sem internet
  expect([...prontos].filter((u) => u.includes('nota=N1&'))).toEqual([]);
});

it('com o arquivo ainda a caminho, o app não pede o PDF; guarda quando ele chega', async () => {
  const pedidos: string[] = [];
  const semArquivo = { ...nota('N9', '2026-12-26 10:00:00'), documentos: [{ tipo: 'NFS-e', situacao: 'Autorizado', chave: 'NFSE-N9', pdf_pronto: false }] } as unknown as Nota;
  globalThis.fetch = (async (url: string) => (pedidos.push(url), url.includes('.ler?') ? Response.json({ message: semArquivo }) : new Response('%PDF-'))) as unknown as typeof fetch;
  await guardarNota(semArquivo);
  expect(pedidos.filter((u) => u.includes('.baixar?'))).toEqual([]);
  await guardarNota({ ...semArquivo, documentos: semArquivo.documentos.map((d) => ({ ...d, pdf_pronto: true })) });
  expect([...prontos].some((u) => u.includes('nota=N9&'))).toBe(true);
});

const PDF = '/api/method/rota.emissor.emissao.baixar?nota=N1&tipo=CT-e';

it('a gravação que falha no meio não vira Nota guardada: na próxima vez o PDF é pedido de novo', async () => {
  disco = (url) => { if (url === PDF) throw new TypeError('Context is stopped'); };
  await guardarNota(nota('N1', '2026-12-26 10:00:00')).catch(() => undefined);
  expect(await guardadas()).toEqual([]);

  disco = () => {};
  await guardarNota(nota('N1', '2026-12-26 10:00:00'));
  expect((await guardadas()).map((n) => n.name)).toEqual(['N1']);
  expect(await loja.get(PDF)!.text()).toBe('%PDF-');
  expect((await loja.get(urlDaNota('N1'))!.json()).message.situacao).toBe('Autorizada');
});

it('sem o service worker no comando da página, a cópia fica no aparelho do mesmo jeito', async () => {
  noComando(null);
  await guardarNota(nota('N1', '2026-12-26 10:00:00'));
  expect([...loja.keys()].sort()).toEqual([PDF, urlDaNota('N1'), '/emissor/guardada/N1'].sort());
}, 2_000);

it('a cópia que estava a caminho quando a pessoa saiu não volta para o aparelho', async () => {
  let chegar!: (r: Response) => void;
  const servidor = globalThis.fetch;
  globalThis.fetch = ((url: string) => (url === PDF ? new Promise((ok) => (chegar = ok)) : servidor(url))) as typeof fetch;
  const guardando = guardarNota(nota('N1', '2026-12-26 10:00:00'));
  while (!chegar) await new Promise((ok) => setTimeout(ok));
  await caches.delete();
  chegar(new Response('%PDF-'));
  await guardando;
  expect([...loja.keys()]).toEqual([]);
});
