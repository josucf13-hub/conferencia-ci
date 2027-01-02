import { createHash } from 'node:crypto';

import { celular, servidor, type Pedido } from './celular';

// Login e pedidos do app instalado (#99). As respostas são as do OAuth do Frappe (rota/nucleo/test_app_nativo.py).
const abrir = () => require('../../src/servidor.native') as typeof import('../../src/servidor.native');
const token = (n: number) => ({ json: { access_token: `acesso-${n}`, refresh_token: `renovacao-${n}`, expires_in: 3600 } });
const VENCIDO = { status: 401, json: { exc_type: 'AuthenticationError' } };
const LOGIN = 'rota.nucleo.teste';
const EU = { json: { message: { situacao: 'Verificada', usuario: 'eu' } } };
const doLogin = (n: number) => (p: Pedido) => (doToken(p) ? token(n) : EU);
const doToken = (p: Pedido) => p.url.endsWith('oauth2.get_token');
beforeAll(() => void abrir(), 120_000); // a primeira carga, sem cache, não conta no tempo de um teste
beforeEach(() => jest.resetModules()); // cada teste abre o app de novo
const guardar = (vence: number) =>
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'acesso-1', renovacao: 'renovacao-1', vence }));

// O navegador do celular: a pessoa entra e toca em voltar ao app.
function entraNoNavegador() {
  let pedido = new URLSearchParams();
  celular.abrirNavegador.mockImplementation(async (url, volta) => {
    pedido = new URLSearchParams(new URL(url, 'https://app.exemplo').searchParams.get('app')!);
    return { type: 'success', url: `${volta}?code=codigo-1&state=${pedido.get('state')}` };
  });
  return () => pedido;
}

it('entra com PKCE: o verificador só sai do aparelho na troca pelo token', async () => {
  const app = abrir();
  const pedido = entraNoNavegador();
  const pedidos = servidor(doLogin(1));

  await app.abrirLogin();

  const troca = new URLSearchParams(pedidos[0].corpo);
  expect(Object.fromEntries(troca)).toMatchObject({ grant_type: 'authorization_code', code: 'codigo-1', client_id: 'bom-trecho-app', redirect_uri: 'bomtrecho://entrar' });
  expect(pedido().get('code_challenge_method')).toBe('S256');
  expect(pedido().get('code_challenge')).toBe(createHash('sha256').update(troca.get('code_verifier')!).digest('base64url'));
  expect(pedido().toString()).not.toContain(troca.get('code_verifier')!);
  expect(await app.logado()).toBe(true);
});

it('o Android fechou o app durante o login: a volta conclui com o app reaberto', async () => {
  const pedido = entraNoNavegador();
  celular.abrirNavegador.mockImplementationOnce(async (url) => {
    await celular.abrirNavegador(url, '');
    return { type: 'dismiss' };
  });
  await abrir().abrirLogin();
  jest.resetModules();
  const reaberto = abrir();
  servidor(doLogin(1));

  await reaberto.concluirLogin('codigo-1', pedido().get('state')!);

  expect(await reaberto.logado()).toBe(true);
});

it('entrar de novo encerra a sessão que estava no aparelho, para os avisos dela não chegarem mais aqui', async () => {
  guardar(Date.now() + 3_600_000);
  const app = abrir();
  entraNoNavegador();
  const pedidos = servidor((p) => (p.url.endsWith('revoke_token') ? { status: 500, json: {} } : doLogin(2)(p))); // mesmo que encerrar falhe, o login vale
  await app.abrirLogin();
  const fim = pedidos.at(-1)!;
  expect(fim.url).toMatch(/oauth2\.revoke_token$/);
  expect(Object.fromEntries(new URLSearchParams(fim.corpo))).toEqual({ client_id: 'bom-trecho-app', token: 'renovacao-1', token_type_hint: 'refresh_token' });
  expect(JSON.parse(celular.cofre.get('sessao')!).acesso).toBe('acesso-2');
});

it('volta que este app não pediu não vira login', async () => {
  const app = abrir();
  const pedidos = servidor(() => token(1));
  await app.concluirLogin('codigo-de-outro', 'estado-de-outro');
  expect(pedidos).toEqual([]);
  expect(await app.logado()).toBe(false);
});

it('os pedidos levam o token, sem cookie', async () => {
  guardar(Date.now() + 3_600_000);
  const app = abrir();
  const pedidos = servidor(() => ({ json: { message: 'ok' } }));
  await app.pedir(`/api/method/${LOGIN}`, { method: 'POST', headers: { Accept: 'application/json' }, body: '{}' });
  expect(pedidos[0].cabecalhos).toMatchObject({ Authorization: 'Bearer acesso-1', Accept: 'application/json' });
});

it('token perto de vencer: vários pedidos juntos renovam uma vez', async () => {
  guardar(Date.now());
  const app = abrir();
  const pedidos = servidor((p) => (doToken(p) ? token(2) : { json: { message: 'ok' } }));

  await Promise.all([app.pedir('/a'), app.pedir('/b')]);

  expect(pedidos.filter(doToken)).toHaveLength(1);
  expect(pedidos.filter((p) => !doToken(p)).map((p) => p.cabecalhos.Authorization)).toEqual(['Bearer acesso-2', 'Bearer acesso-2']);
  jest.resetModules();
  expect(await abrir().logado()).toBe(true); // a renovação nova ficou no cofre
});

it('token recusado renova e repete; o "Código errado" da ação não repete, para não contar dois erros', async () => {
  guardar(Date.now() + 3_600_000);
  const app = abrir();
  const errado = { status: 401, json: { message: { erro: 'PIN errado.' } } };
  const pedidos = servidor((p) => {
    if (doToken(p)) return token(2);
    if (p.url === '/pin') return errado;
    return p.cabecalhos.Authorization === 'Bearer acesso-2' ? { json: { message: 'ok' } } : VENCIDO;
  });

  expect((await app.pedir('/pin')).status).toBe(401);
  expect(pedidos).toHaveLength(1);
  expect((await app.pedir('/notas')).status).toBe(200);
});

it('outro aparelho assumiu: a sessão termina e o app pede para entrar de novo', async () => {
  guardar(Date.now() + 3_600_000);
  const app = abrir();
  servidor((p) => (doToken(p) ? { status: 404 } : VENCIDO));
  await expect(app.pedir('/notas')).rejects.toThrow('Sua sessão terminou. Entre de novo.');
  expect(await app.logado()).toBe(false);
  expect(celular.cofre.has('sessao')).toBe(false);
});

it('sem sinal não perde a sessão, e a tela reconhece a falta de sinal', async () => {
  guardar(Date.now());
  const app = abrir();
  servidor(() => new Error('fetch failed: Network request failed')); // o FetchError do Expo não é TypeError
  await expect(app.pedir('/notas')).rejects.toBeInstanceOf(TypeError);
  expect(await app.logado()).toBe(true);
});

// O fetch do Expo no Android recusa cabeçalho com acento, e a tela diria "Sem conexão" em todo pedido.
it('o nome do app vai sem acento no User-Agent', async () => {
  jest.doMock('expo-constants', () => ({ __esModule: true, default: { expoConfig: { name: 'Nota Fácil Caminhoneiro', version: '1.0.0' } } }));
  const app = abrir();
  const pedidos = servidor(() => ({ json: {} }));

  await app.pedir('/notas');

  expect(pedidos[0].cabecalhos['User-Agent']).toMatch(/^Nota Facil Caminhoneiro 1\.0\.0 \([ -~]+\)$/);
});
