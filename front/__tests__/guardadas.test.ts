/** @jest-environment node */
import { prontos } from '../src/compartilhar';
import { guardadas, guardarNota } from '../src/guardadas';
import { urlDaNota, type Nota } from '../src/nota/comum';

// Um cache de mentira, com o que guardadas.ts usa.
const loja = new Map<string, Response>();
const cache = {
  match: async (p: string | { url: string }) => loja.get(typeof p === 'string' ? p : p.url)?.clone(),
  put: async (p: string, r: Response) => void loja.set(p, r),
  keys: async () => [...loja.keys()].map((url) => ({ url })),
};
Object.assign(globalThis, { caches: { open: async () => cache } });
Object.defineProperty(globalThis, 'navigator', { value: { serviceWorker: { controller: {} } }, configurable: true });

const nota = (name: string, creation: string) => ({
  name, creation, valor_frete: 1500, placa: 'DEM1A01', situacao: 'Autorizada', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia',
  participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO' }],
  documentos: [{ tipo: 'CT-e', situacao: 'Autorizado', chave: `CTE-${name}` }],
  eventos: [],
}) as unknown as Nota;

beforeEach(() => {
  loja.clear();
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
  await guardarNota({ ...autorizada, situacao: 'Cancelada', documentos: autorizada.documentos.map((d) => ({ ...d, situacao: 'Cancelado' })) });
  expect([...prontos].filter((u) => u.includes('nota=N1&'))).toEqual([]);
});
