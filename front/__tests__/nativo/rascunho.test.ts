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
  expect(await app.subir()).toEqual({ subidas: [], erro: undefined });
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
