import { celular, servidor } from './celular';

// Rascunho sem sinal no app instalado (#99): cifrado no aparelho e enviado depois, como na web (#68).
const abrir = () => ({
  ...(require('../../src/rascunho-guardado') as typeof import('../../src/rascunho-guardado')),
  ...(require('../../src/rascunho') as typeof import('../../src/rascunho')),
});
beforeEach(() => jest.resetModules()); // cada teste abre o app de novo
const corpo = { origem_municipio: 'Goiânia', participantes: [{ nome: 'REMETENTE FICTICIO' }] };

it('guarda cifrado, e lê de volta depois de fechar o app', async () => {
  await abrir().guardar('id-1', corpo);
  jest.resetModules();

  expect(await abrir().listar()).toEqual([{ id: 'id-1', corpo }]);
  expect([...celular.arquivos.values()].map((b) => Buffer.from(b).toString('latin1')).join()).not.toContain('REMETENTE');
  expect(celular.cofre.has('rascunhos')).toBe(true); // a chave da cifra fica no cofre, não no arquivo
});

it('dois guardados juntos, no primeiro uso, abrem os dois: a chave é uma só', async () => {
  const app = abrir();
  await Promise.all([app.guardar('id-1', corpo), app.guardar('id-2', corpo)]);
  expect(await app.listar()).toHaveLength(2);
});

it('guardar de novo troca o rascunho', async () => {
  const app = abrir();
  await app.guardar('id-1', corpo);
  await app.guardar('id-1', { origem_municipio: 'Anápolis' });
  expect(await app.listar()).toEqual([{ id: 'id-1', corpo: { origem_municipio: 'Anápolis' } }]);
});

it('com o sinal de volta sobe com o id do aparelho e sai daqui; sem sinal fica', async () => {
  const app = abrir();
  await app.guardar('id-1', corpo);
  servidor(() => new Error('fetch failed'));
  expect(await app.subir()).toEqual({ subidas: [], semRede: true });
  expect(await app.listar()).toHaveLength(1);

  const pedidos = servidor(() => ({ json: { message: { name: 'NOTA-1' } } }));
  expect((await app.subir()).subidas).toEqual([{ name: 'NOTA-1' }]);
  expect(pedidos[0].url).toContain('rota.emissor.emissao.salvar');
  expect(JSON.parse(pedidos[0].corpo)).toEqual({ ...corpo, id_local: 'id-1' });
  expect(await app.listar()).toEqual([]);
});

it('um rascunho que não abre mais não esconde os outros', async () => {
  const app = abrir();
  await app.guardar('id-1', corpo);
  celular.arquivos.set('file:///documentos/rascunhos/estragado', new Uint8Array(40));
  expect((await app.listar()).map((r) => r.id)).toEqual(['id-1']);
});

it('quando a sessão acaba, a cópia do DACTE sai do aparelho e o resto fica', async () => {
  const app = abrir();
  await app.guardar('id-1', corpo);
  await app.guardar('dacte', { copia: true, dacte: 'D1', paginas: ['UDE='] });
  await require('../../src/servidor').esquecerSessao();
  expect((await app.listar()).map((r) => r.id)).toEqual(['id-1']);
});

it('excluir a conta apaga os rascunhos, os PDF e a sessão; a chave do aparelho fica', async () => {
  const app = abrir();
  await app.guardar('id-1', corpo);
  celular.arquivos.set('file:///documentos/pdf/DACTE-NOTA-1.pdf', new Uint8Array(4));
  celular.cofre.set('sessao', '{}').set('aparelho', 'aa');
  await app.apagarTudo();
  expect(celular.arquivos.size).toBe(0);
  expect([...celular.cofre.keys()]).toEqual(['aparelho']);
});

// A sessão acabou sozinha (outro aparelho, um mês sem uso) e ficou no celular o que não subiu. Quem entra é a `usuario`.
async function entrar(usuario: string) {
  const { concluirLogin } = require('../../src/servidor') as { concluirLogin: (c: string, s: string) => Promise<void> };
  celular.cofre.set('login', JSON.stringify({ verificador: 'v', state: 's' }));
  servidor(({ url }) => ({ json: url.endsWith('get_token') ? { access_token: 'a', refresh_token: 'r', expires_in: 3600 } : { message: { situacao: 'Verificada', usuario } } }));
  await concluirLogin('codigo', 's');
}

it('outra pessoa que entra no mesmo aparelho não recebe nem envia o que a anterior guardou', async () => {
  await abrir(); // a primeira carga instala o fetch do Expo
  await entrar('ana');
  await abrir().guardar('id-1', corpo);
  await require('../../src/servidor').esquecerSessao();

  await entrar('ana'); // a mesma pessoa não perde o que ainda não subiu
  expect(await abrir().listar()).toHaveLength(1);

  await require('../../src/servidor').esquecerSessao();
  await entrar('beto');
  expect(await abrir().listar()).toEqual([]);
});

it('sem saber quem entrou, o login não vale e nada se apaga', async () => {
  await abrir().guardar('id-1', corpo);
  const app = require('../../src/servidor') as { concluirLogin: (c: string, s: string) => Promise<void>; logado: () => Promise<boolean> };
  celular.cofre.set('login', JSON.stringify({ verificador: 'v', state: 's' }));
  servidor(({ url }) => (url.endsWith('get_token') ? { json: { access_token: 'a', refresh_token: 'r', expires_in: 3600 } } : { status: 500, json: {} }));
  await expect(app.concluirLogin('codigo', 's')).rejects.toThrow('Tente de novo');
  expect(await app.logado()).toBe(false);
  expect(await abrir().listar()).toHaveLength(1);
});

it.each([502, 401])('o acesso venceu e a renovação volta com %i: com o servidor fora a Viagem e o registro ficam; recusada, a sessão termina', async (status) => {
  await abrir();
  await entrar('ana');
  const daViagem = () => require('../../src/viagem') as typeof import('../../src/viagem');
  const viagem = { name: 'V1', frete: 'F1', dirijo: true, situacao: 'Em trajeto', paradas: [], nota: null } as never;
  await daViagem().receber({ agora: '2027-01-01 10:00:00', viagem }, true);
  await abrir().guardar('id-1', corpo);
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'a', renovacao: 'r', vence: Date.now() }));
  jest.resetModules(); // o app aberto de novo, com o acesso vencido
  await abrir(); // a primeira carga instala o fetch do Expo
  const pedidos = servidor(() => ({ status }));

  if (status === 502) expect((await daViagem().abrirViagem('F1'))?.name).toBe('V1');
  else await expect(daViagem().abrirViagem('F1')).rejects.toThrow('Sua sessão terminou');
  expect(await abrir().subir()).toMatchObject({ subidas: [], ...(status === 502 && { semRede: true }) });

  expect(pedidos.every((p) => p.url.endsWith('get_token') || status === 401)).toBe(true);
  const ficou = (await abrir().listar()).find((r: { id: string }) => r.id === 'id-1');
  expect(ficou).toBeTruthy();
  expect(ficou).not.toHaveProperty('motivo');
  expect(celular.cofre.has('sessao')).toBe(status === 502);
});
