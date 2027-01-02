/** @jest-environment node */
import { chamar } from '../src/api';
import { subir } from '../src/rascunho';
import { apagarTudo, assumirAparelho, guardar, listar, remover } from '../src/rascunho-guardado';

// O structuredClone do Jest perde o CryptoKey, que o do navegador clona (mesmo remendo de aparelho.test.ts).
const clonar = globalThis.structuredClone;
globalThis.structuredClone = ((v: unknown) => (v instanceof CryptoKey ? v : clonar(v))) as typeof structuredClone;

const corpo = { origem_municipio: 'Goiânia', participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO' }] };
let chamadas: { url: string; corpo: Record<string, unknown> }[] = [];

function servidor(resposta: () => Promise<unknown>) {
  chamadas = [];
  globalThis.fetch = (async (url: string, pedido: { body: string }) => {
    chamadas.push({ url, corpo: JSON.parse(pedido.body) });
    return resposta();
  }) as unknown as typeof fetch;
}
const ok = (nome: string) => async () => ({ json: async () => ({ message: { name: nome, situacao: 'Pronta para emitir' } }) });

beforeEach(apagarTudo);

it('guarda o rascunho cifrado no aparelho e devolve o que foi digitado', async () => {
  await guardar('id-1', corpo);

  expect(await listar()).toEqual([{ id: 'id-1', corpo }]);
  // O que está no IndexedDB não traz o que a pessoa digitou.
  const abrir = indexedDB.open('rota-rascunhos');
  const bruto = await new Promise<unknown[]>((ok_) => {
    abrir.onsuccess = () => {
      const todos = abrir.result.transaction('notas').objectStore('notas').getAll();
      todos.onsuccess = () => ok_(todos.result);
    };
  });
  expect(bruto).toHaveLength(1);
  expect(JSON.stringify(bruto, (_, v) => (v instanceof ArrayBuffer ? Array.from(new Uint8Array(v)) : v))).not.toContain('REMETENTE');
});

it('guardar o mesmo id de novo troca o rascunho, não cria outro', async () => {
  await guardar('id-1', corpo);
  await guardar('id-1', { ...corpo, origem_municipio: 'Anápolis' });

  expect(await listar()).toEqual([{ id: 'id-1', corpo: { ...corpo, origem_municipio: 'Anápolis' } }]);
});

it('ao reconectar sobe com o id do aparelho, apaga o rascunho e só pede para conferir: não emite', async () => {
  servidor(ok('NOTA-1'));
  await guardar('id-1', corpo);

  const { subidas, erro } = await subir();

  expect(subidas.map((n) => n.name)).toEqual(['NOTA-1']);
  expect(erro).toBeUndefined();
  expect(chamadas).toHaveLength(1);
  expect(chamadas[0].url).toBe('/api/method/rota.emissor.emissao.salvar');
  expect(chamadas[0].corpo).toMatchObject({ id_local: 'id-1', origem_municipio: 'Goiânia' });
  expect(await listar()).toEqual([]);
});

it('sem sinal o rascunho fica e nada é perdido', async () => {
  servidor(async () => {
    throw new TypeError('Failed to fetch');
  });
  await guardar('id-1', corpo);

  expect(await subir()).toEqual({ subidas: [], semRede: true });
  expect((await listar()).map((r) => r.id)).toEqual(['id-1']);
});

it('sem internet, o erro que a tela mostra não é o inglês do navegador', async () => {
  servidor(async () => {
    throw new TypeError('Failed to fetch');
  });

  await expect(chamar('rota.emissor.notas.listar', {})).rejects.toThrow(new TypeError('Sem conexão. Confira a internet e tente de novo.'));
});

it('o servidor recusar mantém o rascunho e traz o motivo', async () => {
  servidor(async () => ({ json: async () => ({ message: { erro: 'Sua assinatura venceu.' } }) }));
  await guardar('id-1', corpo);

  const { subidas, erro } = await subir();

  expect(subidas).toEqual([]);
  expect(erro).toBe('Sua assinatura venceu.');
  expect((await listar()).map((r) => r.id)).toEqual(['id-1']);
});

it('remover tira só aquele e apagarTudo (excluir a conta) limpa o resto e os PDF guardados', async () => {
  await guardar('id-1', corpo);
  await guardar('id-2', corpo);
  await remover('id-1');
  expect((await listar()).map((r) => r.id)).toEqual(['id-2']);

  const apagados: string[] = [];
  Object.assign(globalThis, { caches: { delete: async (nome: string) => apagados.push(nome) > 0 } });
  await apagarTudo();
  expect(await listar()).toEqual([]);
  expect(apagados).toEqual(['rota-pdf-v1']); // o cache do public/sw.js (#72)
  delete (globalThis as { caches?: unknown }).caches;
});

it('outra pessoa que entra no aparelho não encontra o rascunho de quem usava antes', async () => {
  const entrou = (usuario: string) => Object.assign(globalThis, { document: { cookie: `sid=x; user_id=${usuario}` } });
  try {
    entrou('a%40rota.localhost');
    expect(await assumirAparelho()).toBe(false);
    await guardar('id-1', corpo);

    // A mesma pessoa entra de novo, com a sessão vencida: o rascunho continua.
    expect(await assumirAparelho()).toBe(false);
    expect(await listar()).toHaveLength(1);

    entrou('b%40rota.localhost');
    expect(await assumirAparelho()).toBe(true);
    expect(await listar()).toEqual([]);
  } finally {
    delete (globalThis as { document?: unknown }).document;
  }
});

it('o rascunho de uma pessoa não sobe na conta de outra que entrou por outro caminho, e espera o dono se a sessão venceu', async () => {
  const entrou = (usuario: string) => Object.assign(globalThis, { document: { cookie: `sid=x; user_id=${usuario}` } });
  servidor(ok('NOTA-1'));
  try {
    entrou('a%40rota.localhost');
    await guardar('id-1', corpo);
    entrou('Guest');
    expect(await listar()).toHaveLength(1);

    entrou('b%40rota.localhost'); // entrou pelo Desk: a tela Entrar não passou por aqui
    await subir();
    expect(chamadas).toEqual([]);
    await guardar('id-2', corpo);
    expect((await listar()).map((r) => r.id)).toEqual(['id-2']);
  } finally {
    delete (globalThis as { document?: unknown }).document;
  }
});

it('o rascunho guardado de novo enquanto o antigo subia não se perde', async () => {
  await guardar('id-1', corpo);
  servidor(async () => {
    await guardar('id-1', { ...corpo, origem_municipio: 'Anápolis' });
    return ok('NOTA-1')();
  });

  await subir();

  expect((await listar())[0].corpo.origem_municipio).toBe('Anápolis');
});

it('Sair apaga a marca de quem só dirige: a próxima pessoa neste aparelho não abre no menu do motorista', async () => {
  const guardado = new Map([['so-dirige', '1'], ['tema', 'escuro']]);
  (globalThis as { localStorage?: unknown }).localStorage = { removeItem: (k: string) => void guardado.delete(k), getItem: (k: string) => guardado.get(k) ?? null };
  await apagarTudo();
  expect([...guardado.keys()]).toEqual(['tema']); // o tema é do aparelho, não da pessoa
  delete (globalThis as { localStorage?: unknown }).localStorage;
});
