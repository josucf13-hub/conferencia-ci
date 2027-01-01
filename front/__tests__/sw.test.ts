/** @jest-environment node */
import { readFileSync } from 'fs';
import { join } from 'path';

// public/sw.js: que pedidos ganham cópia no aparelho para abrir sem sinal (#67, #86).
const ouvintes: Record<string, (evento: unknown) => void> = {};
new Function('self', readFileSync(join(__dirname, '../public/sw.js'), 'utf8'))({
  addEventListener: (tipo: string, f: (evento: unknown) => void) => (ouvintes[tipo] = f),
});

const guarda = (url: string) => {
  let respondeu = false;
  ouvintes.fetch({ request: { method: 'GET', url }, respondWith: () => (respondeu = true), waitUntil: () => {} });
  return respondeu;
};

it('guarda o PDF do documento e o MDF-e da transportadora; o XML e o resto passam direto', () => {
  globalThis.fetch = jest.fn(() => new Promise(() => {})) as unknown as typeof fetch;
  expect(guarda('https://app.test/api/method/rota.emissor.emissao.baixar?nota=N1&tipo=CT-e')).toBe(true);
  expect(guarda('https://app.test/api/method/rota.emissor.subcontratacao.baixar_mdfe?nota=N1')).toBe(true);
  expect(guarda('https://app.test/api/method/rota.emissor.emissao.baixar?nota=N1&tipo=CT-e&formato=xml')).toBe(false);
  expect(guarda('https://app.test/api/method/rota.emissor.notas.listar')).toBe(false);
  expect(guarda('https://app.test/api/method/rota.emissor.emissao.ler?nota=N1')).toBe(true); // o QR sai da leitura
  expect(guarda('https://app.test/api/method/rota.nucleo.cadastro.meu_cadastro')).toBe(false);
  // O motorista da frota vê a viagem e mostra os PDFs sem sinal.
  for (const fim of ['listar', 'ler?nota=N1', 'baixar?nota=N1&tipo=MDF-e']) expect(guarda(`https://app.test/api/method/rota.emissor.viagens.${fim}`)).toBe(true);
});

// Um cache de mentira, com o que o sw.js usa.
const lojas = new Map<string, Map<string, unknown>>();
const endereco = (p: unknown) => (typeof p === 'string' ? new URL(p, 'https://app.test').href : (p as { url: string }).url);
const abrir = (nome: string) => {
  if (!lojas.has(nome)) lojas.set(nome, new Map());
  const loja = lojas.get(nome)!;
  return {
    match: async (p: unknown) => (loja.get(endereco(p)) as Response | undefined)?.clone(),
    put: async (p: unknown, r: Response) => void loja.set(endereco(p), r),
    delete: async (p: unknown) => loja.delete(endereco(p)),
    keys: async () => [...loja.keys()].map((url) => ({ url })),
  };
};
async function pedir(url: string, mais: object = {}) {
  const esperas: Promise<unknown>[] = [];
  let resposta: Promise<Response> | undefined;
  ouvintes.fetch({ request: { method: 'GET', url, ...mais }, respondWith: (r: Promise<Response>) => (resposta = r), waitUntil: (p: Promise<unknown>) => esperas.push(p) });
  const r = await resposta;
  await Promise.all(esperas);
  return r;
}
const LER = 'https://app.test/api/method/rota.emissor.emissao.ler?nota=N1';
const nota = (situacao: string) => new Response(JSON.stringify({ message: { situacao, documentos: situacao === 'Rascunho' ? [] : [{ situacao: 'Autorizado' }] } }));

describe('cópias no aparelho', () => {
  beforeEach(() => {
    lojas.clear();
    Object.assign(globalThis, {
      caches: { open: async (n: string) => abrir(n), delete: async (n: string) => lojas.delete(n), match: async (p: unknown) => {
        for (const n of lojas.keys()) { const r = await abrir(n).match(p); if (r) return r; }
      } },
    });
  });
  afterAll(() => void delete (globalThis as { caches?: unknown }).caches);
  const rede = (f: (url: string) => Promise<Response>) => (globalThis.fetch = jest.fn((p: unknown) => f(endereco(p))) as unknown as typeof fetch);
  const semRede = () => rede(async () => { throw new TypeError('Failed to fetch'); });

  it('a Nota autorizada abre sem rede; o rascunho não fica guardado', async () => {
    rede(async () => nota('Autorizada'));
    await pedir(LER);
    semRede();
    expect((await (await pedir(LER))!.json()).message.situacao).toBe('Autorizada');
    rede(async () => nota('Rascunho'));
    await pedir(LER);
    semRede();
    expect((await pedir(LER))!.type).toBe('error');
  });

  it('a resposta que chega depois do Sair não volta para o aparelho', async () => {
    let chegar!: (r: Response) => void;
    rede(() => new Promise((ok) => (chegar = ok)));
    const pedido = pedir(LER);
    ouvintes.message({ data: 'apagar', waitUntil: () => undefined });
    chegar(nota('Autorizada'));
    await pedido;
    semRede();
    expect((await pedir(LER))!.type).toBe('error');
  });

  it('a página abre sem rede com todas as telas dela, e a versão nova tira os arquivos da velha', async () => {
    const versao = (v: string) => async (url: string) =>
      url.includes('/inicio') || url.includes('/notas')
        ? new Response(`<html>${v}<script src="/emissor/_expo/static/js/web/entry-${v}.js"></script></html>`, { headers: { 'content-type': 'text/html; charset=utf-8' } })
        : new Response(url.includes('entry') ? `{"1":"/emissor/_expo/static/js/web/nota-${v}.js"}` : 'tela');
    rede(versao('a1'));
    await pedir('https://app.test/emissor/notas', { mode: 'navigate' });
    semRede();
    expect(await (await pedir('https://app.test/emissor/nota?nome=N1', { mode: 'navigate' }))!.text()).toContain('entry-a1.js');
    expect(await (await pedir('https://app.test/emissor/_expo/static/js/web/nota-a1.js'))!.text()).toBe('tela');
    rede(versao('b2'));
    expect(await (await pedir('https://app.test/emissor/notas', { mode: 'navigate' }))!.text()).toContain('entry-b2.js');
    expect([...lojas.get('rota-app-v1')!.keys()].filter((u) => u.includes('a1'))).toEqual([]);
  });
});
